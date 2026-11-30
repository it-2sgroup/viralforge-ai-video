"""Render workers: project scenes (images/videos) and the quick playground."""
from __future__ import annotations

import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import as_completed
from pathlib import Path
from typing import Dict
from typing import List
from typing import Optional

from vforge.config import defaults
from vforge.flow.common import _attach_reference_image_if_present
from vforge.flow.common import _count_rendering_cards_on_page
from vforge.flow.common import _extract_all_video_urls_on_page
from vforge.flow.common import parse_cookies_any_format
from vforge.core import database as core_db
from vforge.core import paths
from vforge.flow import accounts as flow_accounts
from vforge.flow import chrome as flow_chrome
from vforge.flow import lock as flow_lock
from vforge.flow import matching as flow_matching
from vforge.flow import tracker as flow_tracker
from vforge.flow import campaign_project as flow_campaign_project
from vforge.flow import ui as flow_ui
from vforge.flow import video_models
from vforge.media import assemble as media_assemble


def _load_reference_assets(proj) -> list:
    """Reference image paths of a project; a corrupt/missing JSON value simply means "no reference images"."""
    try:
        data = json.loads(proj["reference_assets_json"] or "[]")
    except (ValueError, TypeError, KeyError):
        return []
    return [str(item) for item in data] if isinstance(data, list) else []


def _under_root(rel) -> Path:
    """`<data root> / rel` for a path stored in the database. A path that tries to leave the data root (absolute,
    `..`) becomes a path that does not exist, so it is treated like a missing file instead of being read."""
    target = paths.safe_join(core_db.PROJECT_ROOT, rel)
    root = core_db.PROJECT_ROOT
    return target if target is not None else root / "__invalid_relpath__"


def _resolve_scene_ref_images(ref_rel: str, default_ref_path: Optional[Path]) -> List[Path]:
    """Resolve 1..3 reference image paths from a single path or `|`-separated paths in `ref_image_relpath`."""
    parts = [p.strip() for p in (ref_rel or "").split("|") if p.strip()]
    resolved: List[Path] = []
    for part in parts:
        cand = _under_root(part)
        if cand.exists() and cand not in resolved:
            resolved.append(cand)
        if len(resolved) >= 3:
            break
    if not resolved and default_ref_path and default_ref_path.exists():
        resolved.append(default_ref_path)
    return resolved


def _save_completed_scene_video(
    context,
    proj_dir: Path,
    sc: dict,
    video_url: str,
    force_regenerate: bool,
    total_scenes_in_run: int,
    tracker: flow_tracker.UserJobTracker,
) -> bool:
    """Download a completed Veo video stream URL, extract its 0.2s first-frame, update SQLite DB & silent backup."""
    sc_id = int(sc["id"])
    sc_order = int(sc["scene_order"])
    try:
        dl = context.request.get(video_url, timeout=60000)
        if not dl.ok or len(dl.body()) <= 10000:
            return False
        body = dl.body()
        out_mp4 = proj_dir / f"scene_{sc_id}_clip.mp4"
        out_mp4.write_bytes(body)
        rel_mp4 = out_mp4.relative_to(core_db.PROJECT_ROOT).as_posix()

        ff_save_rel = sc.get("first_frame_relpath") or ""
        if force_regenerate or total_scenes_in_run == 1 or not ff_save_rel or not (_under_root(ff_save_rel)).exists():
            out_ff = proj_dir / f"scene_{sc_id}_first_frame.jpg"
            try:
                subprocess.run(
                    ["ffmpeg", "-y", "-ss", "0.2", "-i", str(out_mp4), "-frames:v", "1", "-q:v", "2", str(out_ff)],
                    capture_output=True,
                    check=True,
                    timeout=15,
                )
                if out_ff.exists():
                    ff_save_rel = out_ff.relative_to(core_db.PROJECT_ROOT).as_posix()
            except Exception:
                pass

        silent_bak = proj_dir / "elevenlabs_voices" / f"scene_{sc_id}_raw_silent.mp4"
        if silent_bak.exists():
            try:
                import shutil
                shutil.copy2(out_mp4, silent_bak)
            except Exception:
                pass

        c3 = core_db.get_db()
        c3.execute(
            "UPDATE scenes SET first_frame_relpath = ?, video_clip_relpath = ?, status = 'completed', updated_at = ? WHERE id = ?",
            (ff_save_rel, rel_mp4, time.time(), sc_id),
        )
        c3.commit()
        c3.close()
        mb = len(body) / (1024 * 1024)
        tracker.log(f"🎉 [Cảnh #{sc_order:02d}] Đã tải xong video song song `{out_mp4.name}` ({mb:.2f} MB)!")
        return True
    except Exception as exc:
        tracker.log(f"⚠️ [Cảnh #{sc_order:02d}] Lỗi khi tải video: {exc}")
        return False


def run_project_scenes_worker(
    user_id: int,
    project_id: int,
    scene_ids: List[int],
    gen_mode: str = "video",  # 'image' | 'video' | 'both'
    use_first_frame: bool = True,
    force_regenerate: bool = False,
    account_id: Optional[int] = None,
    parallel_window: int = flow_matching.DEFAULT_PARALLEL_WINDOW,
    parallel_accounts: bool = True,
    _shared_tracker: Optional[flow_tracker.UserJobTracker] = None,
) -> None:
    """Background worker to generate First-Frame images and/or AI Videos for dynamic project scenes.
    - Uses Parallel 'Fire-and-Collect' Queueing (`parallel_window` scenes submitted concurrently per wave, default 5)
      so Google Flow's GPU cluster renders 4-5 scenes simultaneously instead of waiting sequentially.
    - If `account_id is None`, `parallel_accounts=True`, and multiple usable Google Flow accounts are idle,
      automatically shards the project's scenes across all available accounts in parallel threads."""
    from playwright.sync_api import sync_playwright

    parallel_window = max(1, min(8, int(parallel_window or flow_matching.DEFAULT_PARALLEL_WINDOW)))
    tracker = _shared_tracker or flow_tracker.get_user_tracker(flow_tracker.tracker_key(user_id, account_id))

    # Multi-Account Scene Sharding: if multiple usable Flow accounts are configured and idle, split scenes across them
    if account_id is None and parallel_accounts and _shared_tracker is None and len(scene_ids) > 1:
        usable_accs = [aid for aid in flow_accounts.list_flow_account_ids(only_usable=True) if not flow_lock.flow_browser_busy(str(aid))]
        if len(usable_accs) > 1:
            shards = flow_matching.shard_scenes_across_accounts(scene_ids, usable_accs)
            if len(shards) > 1:
                conn = core_db.get_db()
                proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
                conn.close()
                if proj:
                    ar = proj["aspect_ratio"] or "9:16"
                    total_steps = len(scene_ids) * (2 if gen_mode == "both" else 1)
                    tracker.start(
                        f"Dự án [{proj['title'][:28]}] · Song Song {len(shards)} Tài Khoản × Lô {parallel_window} Cảnh ({len(scene_ids)} cảnh · {ar})",
                        total_steps,
                    )
                    tracker.log(
                        f"⚡ [ĐA LUỒNG ĐA TÀI KHOẢN] Chia {len(scene_ids)} cảnh cho {len(shards)} tài khoản Google Flow chạy đồng thời: "
                        + ", ".join(f"TK #{aid} ({len(sids)} cảnh)" for aid, sids in shards.items())
                    )
                    shard_failures = 0
                    with ThreadPoolExecutor(max_workers=len(shards)) as pool:
                        futs = [
                            pool.submit(
                                run_project_scenes_worker,
                                user_id,
                                project_id,
                                sub_sids,
                                gen_mode,
                                use_first_frame,
                                force_regenerate,
                                aid,
                                parallel_window,
                                False,
                                tracker,
                            )
                            for aid, sub_sids in shards.items()
                        ]
                        for f in as_completed(futs):
                            try:
                                f.result()
                            except Exception as exc:
                                shard_failures += 1
                                tracker.log(f"⚠️ Lỗi nhánh tài khoản song song: {exc}")
                    media_assemble.assemble_project_video(project_id, tracker=tracker)
                    if shard_failures or tracker.error_count:
                        tracker.finish(False, "❌ Có nhánh tài khoản Google Flow bị lỗi (xem log phía trên); các cảnh đã tạo được vẫn được giữ lại.")
                    else:
                        tracker.finish(True, "✅ Hoàn tất render song song đa tài khoản trên Google Flow ULTRA!")
                    return

    acc = flow_accounts.get_active_flow_account_for_user(user_id, account_id)
    if account_id and not acc:
        if _shared_tracker is None:
            tracker.finish(False, f"❌ Không tìm thấy tài khoản Google Flow #{account_id}.")
        return
    if not acc:
        if _shared_tracker is None:
            tracker.finish(False, "❌ Chưa có tài khoản Google Flow ULTRA nào được nạp Cookie!")
        return

    _, pw_cookies = parse_cookies_any_format(acc["cookies_raw"])
    if not pw_cookies:
        if _shared_tracker is None:
            tracker.finish(False, "❌ Cookie trong tài khoản Google Flow không hợp lệ hoặc bị trống.")
        return

    conn = core_db.get_db()
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not proj:
        conn.close()
        if _shared_tracker is None:
            tracker.finish(False, f"❌ Không tìm thấy dự án #{project_id}")
        return

    placeholders = ",".join("?" for _ in scene_ids)
    scenes = [
        dict(r)
        for r in conn.execute(
            f"SELECT * FROM scenes WHERE project_id = ? AND id IN ({placeholders}) ORDER BY scene_order ASC",
            [project_id, *scene_ids],
        ).fetchall()
    ]
    conn.close()

    if not scenes:
        if _shared_tracker is None:
            tracker.finish(False, "⚠️ Không có cảnh nào được chọn.")
        return

    aspect_ratio = proj["aspect_ratio"] or "9:16"
    proj_ref_assets = _load_reference_assets(proj)
    default_ref_path = (_under_root(proj_ref_assets[0])) if proj_ref_assets and (_under_root(proj_ref_assets[0])).exists() else None

    proj_dir = core_db.MEDIA_STORAGE_DIR / f"proj_{project_id}"
    proj_dir.mkdir(parents=True, exist_ok=True)

    if _shared_tracker is None:
        total_steps = len(scenes) * (2 if gen_mode == "both" else 1)
        tracker.start(
            f"Dự án [{proj['title'][:28]}] · Tạo {gen_mode.upper()} Song Song (Lô {parallel_window} cảnh · {len(scenes)} cảnh · {aspect_ratio})",
            total_steps,
        )

    browser_lock = flow_lock._acquire_browser_or_finish(tracker, f"render-project-{project_id}", key=flow_accounts.account_key(acc))
    if browser_lock is None:
        return

    with browser_lock:
        try:
            with sync_playwright() as p:
                headless = bool(acc.get("headless", 1))
                context, page = flow_chrome.open_persistent_flow_context(
                    p,
                    headless=headless,
                    pw_cookies=pw_cookies,
                    cookies_updated_at=float(acc.get("updated_at") or 0.0),
                    profile_dir=flow_accounts.profile_dir_for(acc),
                )

                sniffer = flow_matching.FlowNetworkSniffer()
                page.on("response", sniffer.on_response)

                tracker.log(f"🌐 Đang kết nối tài khoản [{acc['label']}] (Persistent Chrome Profile)...")
                try:
                    # every campaign renders in its OWN Flow project: products never share uploads (see campaign_project.py)
                    flow_campaign_project.open_campaign_project(page, acc, int(proj["campaign_id"]), tracker.log)
                except flow_campaign_project.FlowProjectError as exc:
                    context.close()
                    if exc.code == "login":
                        tracker.log("⚠️ Phiên Cookie Google Flow chưa đăng nhập hoặc đã hết hạn. Vui lòng chạy `python vf.py flow-login` hoặc mở Tab [🔑 3. Tài Khoản Google Flow] để đăng nhập/dán Cookie mới!")
                        msg = "❌ Cookie hết hạn — Hãy chạy `python vf.py flow-login` hoặc dán Cookie mới."
                    else:
                        msg = f"❌ Không mở được dự án Google Flow riêng của chiến dịch: {exc}"
                    if _shared_tracker is None:
                        tracker.finish(False, msg)
                    else:
                        tracker.log(msg)
                    return

                # Auto-persist rotated cookies back to DB and flow_cookies.txt so session stays alive
                flow_chrome.persist_rotated_cookies(context, acc["id"])
                tracker.log(f"✅ Đã mở Google Flow ULTRA: {page.title()}")

                # STEP 1: PARALLEL IMAGE GENERATION (Nano Banana 2.1 - 0 credits) WITH REFERENCE IMAGE
                if gen_mode in ("image", "both"):
                    locked_img_model = flow_ui._configure_flow_settings_dynamic(
                        page, media_type="image", aspect_ratio=aspect_ratio, fixed_model_name=defaults.DEFAULTS["image_model"]
                    ) or defaults.DEFAULTS["image_model"]
                    tracker.log(f"🔒 [KHÓA MODEL HÌNH ẢNH CỐ ĐỊNH]: {locked_img_model} · Chế độ Bắn Song Song {parallel_window} cảnh/lô · {aspect_ratio} · x1")
                    known_imgs = set(flow_ui._extract_all_image_urls(page))

                    todo_img_scenes: List[dict] = []
                    for sc in scenes:
                        if len(scenes) > 1 and not force_regenerate and sc.get("first_frame_relpath") and (_under_root(sc["first_frame_relpath"])).exists():
                            tracker.log(f"⏭️ [Cảnh #{sc['scene_order']:02d}] Đã có sẵn ảnh First-Frame, bỏ qua.")
                            tracker.completed_steps += 1
                        else:
                            todo_img_scenes.append(sc)

                    total_img_waves = (len(todo_img_scenes) + parallel_window - 1) // parallel_window
                    for w_idx in range(0, len(todo_img_scenes), parallel_window):
                        wave = todo_img_scenes[w_idx : w_idx + parallel_window]
                        wave_num = (w_idx // parallel_window) + 1
                        wave_lbl = ", ".join(f"#{s['scene_order']:02d}" for s in wave)
                        tracker.log(f"⚡ [Lô Ảnh Song Song {wave_num}/{total_img_waves}] Đang bắn liên hoàn {len(wave)} cảnh ({wave_lbl})...")

                        for sc in wave:
                            ref_rel = sc.get("ref_image_relpath") or ""
                            ref_files = _resolve_scene_ref_images(ref_rel, default_ref_path)
                            flow_ui._submit_scene_to_flow_composer(page, sc, "image", ref_files, sniffer, tracker)

                        pending_imgs = list(wave)
                        t0 = time.time()
                        timeout_img = 120 + 15 * len(wave)
                        while pending_imgs and time.time() - t0 < timeout_img:
                            page.wait_for_timeout(4500)
                            cur_imgs = flow_ui._extract_all_image_urls(page)
                            new_imgs = [u for u in cur_imgs if u not in known_imgs]
                            if not new_imgs:
                                continue
                            # Wait until all images in wave finish or no active spinners remain so top-to-bottom order is stable
                            rendering_cnt = _count_rendering_cards_on_page(page)
                            if len(new_imgs) < len(pending_imgs) and rendering_cnt > 0 and time.time() - t0 < timeout_img - 15:
                                continue
                            n_take = min(len(pending_imgs), len(new_imgs))
                            # Newest images are at the top of the gallery (index 0), so reverse top `n_take` to match submission order
                            ordered_urls = list(reversed(new_imgs[:n_take]))
                            for sc, img_url in zip(list(pending_imgs[:n_take]), ordered_urls):
                                known_imgs.add(img_url)
                                sc_id, sc_order = int(sc["id"]), int(sc["scene_order"])
                                resp = context.request.get(img_url, timeout=45000)
                                if resp.ok and len(resp.body()) > 4000:
                                    out_img = proj_dir / f"scene_{sc_id}_first_frame.jpg"
                                    out_img.write_bytes(resp.body())
                                    rel_out = out_img.relative_to(core_db.PROJECT_ROOT).as_posix()
                                    c2 = core_db.get_db()
                                    c2.execute(
                                        "UPDATE scenes SET first_frame_relpath = ?, status = CASE WHEN video_clip_relpath != '' THEN 'completed' ELSE 'image_ready' END, updated_at = ? WHERE id = ?",
                                        (rel_out, time.time(), sc_id),
                                    )
                                    c2.commit()
                                    c2.close()
                                    tracker.log(f"🎉 [Cảnh #{sc_order:02d}] Đã lưu ảnh First-Frame song song ({len(resp.body()) // 1024} KB)!")
                                    pending_imgs.remove(sc)
                                    tracker.completed_steps += 1
                        for sc in pending_imgs:
                            tracker.log(f"⚠️ [Cảnh #{sc['scene_order']:02d}] Hết thời gian chờ tạo ảnh.")
                            tracker.completed_steps += 1
                        flow_chrome.persist_rotated_cookies(context, acc["id"])

                # STEP 2: PARALLEL VIDEO GENERATION (Veo 720p - Fire-and-Collect) WITH REFERENCE IMAGE
                if gen_mode in ("video", "both"):
                    existing_vids = _extract_all_video_urls_on_page(page, max_cards=max(15, parallel_window * 3))
                    known_vids = {v["src"] for v in existing_vids if v.get("src")}

                    todo_vid_scenes: List[dict] = []
                    for sc in scenes:
                        sc_id = int(sc["id"])
                        sc_order = int(sc["scene_order"])
                        c_sc = core_db.get_db()
                        fresh_row = c_sc.execute("SELECT * FROM scenes WHERE id = ?", (sc_id,)).fetchone()
                        c_sc.close()
                        fresh_sc = dict(fresh_row) if fresh_row else dict(sc)

                        if len(scenes) > 1 and not force_regenerate and fresh_sc.get("video_clip_relpath") and (_under_root(fresh_sc["video_clip_relpath"])).exists():
                            tracker.log(f"⏭️ [Cảnh #{sc_order:02d}] Đã có sẵn video `{fresh_sc['video_clip_relpath']}`, bỏ qua.")
                            tracker.completed_steps += 1
                        else:
                            todo_vid_scenes.append(fresh_sc)

                    groups = video_models.group_scenes(todo_vid_scenes)
                    if groups:
                        tracker.log("🎬 Model video theo cảnh: " + " · ".join(
                            f"{video_models.label(k)} → " + ", ".join(f"#{s['scene_order']:02d}" for s in g) for k, g in groups
                        ))
                    for model_key, group_scenes in groups:
                        locked_vid_model = flow_ui._configure_flow_settings_dynamic(
                            page, media_type="video", aspect_ratio=aspect_ratio, use_frames_mode=False,
                            fixed_model_name=video_models.label(model_key), model_pattern=video_models.option_pattern(model_key),
                        ) or video_models.label(model_key)
                        tracker.log(
                            f"🔒 [MODEL VIDEO]: {locked_vid_model} cho cảnh {', '.join('#%02d' % s['scene_order'] for s in group_scenes)} · Bắn Song Song {parallel_window} cảnh/lô · Thành phần Tham Chiếu · {aspect_ratio} · 720p · x1"
                        )
                        if not video_models.text_matches(model_key, locked_vid_model):
                            tracker.log(f"⚠️ Không chọn được model «{video_models.label(model_key)}» trong Google Flow (đang là «{locked_vid_model}»); các cảnh này sẽ render bằng model đang chọn.")
                        known_vids |= {v["src"] for v in _extract_all_video_urls_on_page(page, max_cards=max(15, parallel_window * 3)) if v.get("src")}
                        total_waves = (len(group_scenes) + parallel_window - 1) // parallel_window
                        for w_idx in range(0, len(group_scenes), parallel_window):
                            wave = group_scenes[w_idx : w_idx + parallel_window]
                            wave_num = (w_idx // parallel_window) + 1
                            wave_lbl = ", ".join(f"#{s['scene_order']:02d}" for s in wave)
                            tracker.log(
                                f"⚡ [Lô Video Song Song {wave_num}/{total_waves}] Đang bắn liên hoàn {len(wave)} cảnh ({wave_lbl}) lên cụm GPU Google Flow Veo..."
                            )

                            # PHASE 1: Rapid-Fire Submit all scenes in the parallel wave (~3-4s per scene)
                            for sc in wave:
                                ff_rel = sc.get("first_frame_relpath") or ""
                                ref_rel = sc.get("ref_image_relpath") or ""
                                attach_imgs = _resolve_scene_ref_images(ref_rel, None)
                                if not attach_imgs and use_first_frame and ff_rel and (_under_root(ff_rel)).exists():
                                    attach_imgs = [_under_root(ff_rel)]
                                elif not attach_imgs and default_ref_path and default_ref_path.exists():
                                    attach_imgs = [default_ref_path]

                                flow_ui._submit_scene_to_flow_composer(page, sc, "video", attach_imgs, sniffer, tracker)

                            # PHASE 2: Concurrent Poll & Collect all scenes in the wave as they render in parallel
                            pending_map: Dict[int, dict] = {int(sc["id"]): sc for sc in wave}
                            t0 = time.time()
                            wave_timeout = 240 + 25 * max(0, len(wave) - 1)
                            idle_render_streaks = 0

                            while pending_map and time.time() - t0 < wave_timeout:
                                page.wait_for_timeout(6000)
                                if page.is_closed():
                                    raise RuntimeError("Trình duyệt Google Flow đã bị đóng giữa chừng khi đang render song song.")
                                if "/about" in page.url or "accounts.google.com" in page.url:
                                    raise RuntimeError("Phiên Google Flow bị đăng xuất khi đang render song song.")

                                # Remove any scene that Google Flow explicitly reported as FAILED/FILTERED in network RPC
                                for fail_sid, fail_reason in list(sniffer.failed_scenes.items()):
                                    if fail_sid in pending_map:
                                        f_sc = pending_map.pop(fail_sid)
                                        tracker.log(f"⚠️ [Cảnh #{f_sc['scene_order']:02d}] Google Flow báo lỗi render ({fail_reason}).")
                                        tracker.completed_steps += 1

                                if not pending_map:
                                    break

                                rendering_cnt = _count_rendering_cards_on_page(page)
                                if rendering_cnt == 0 and time.time() - t0 > 18:
                                    idle_render_streaks += 1
                                else:
                                    idle_render_streaks = 0

                                cur_cards = _extract_all_video_urls_on_page(page, max_cards=max(len(wave) + 2, 6))
                                unclaimed_cards = [
                                    c for c in cur_cards
                                    if c.get("src") and c["src"] not in known_vids and int(c.get("card_index", 0)) < len(wave) + 2
                                ]

                                all_settled = (
                                    (rendering_cnt == 0 and (len(unclaimed_cards) >= len(pending_map) or idle_render_streaks >= 2))
                                    or (time.time() - t0 >= wave_timeout - 15)
                                )

                                pending_list = [sc for sc in wave if int(sc["id"]) in pending_map]
                                matched_urls = flow_matching.match_completed_cards_to_scenes(
                                    pending_scenes=pending_list,
                                    unclaimed_cards=unclaimed_cards,
                                    sniffer=sniffer,
                                    all_wave_settled=all_settled,
                                )

                                elapsed = int(time.time() - t0)
                                rem_lbl = ", ".join(f"#{s['scene_order']:02d}" for s in pending_list)
                                tracker.log(
                                    f"   ⏳ [Lô {wave_num}/{total_waves}] Đang render song song {len(pending_map)} cảnh ({rem_lbl})... "
                                    f"({elapsed}s · Đang xoay: {rendering_cnt} thẻ · Mới xong: {len(unclaimed_cards)} clip)"
                                )

                                saved_any_in_tick = False
                                for sid, v_url in matched_urls.items():
                                    sc_obj = pending_map.get(sid)
                                    if not sc_obj:
                                        continue
                                    known_vids.add(v_url)
                                    if _save_completed_scene_video(context, proj_dir, sc_obj, v_url, force_regenerate, len(scenes), tracker):
                                        _record_model_used(sid, locked_vid_model)
                                        pending_map.pop(sid, None)
                                        tracker.completed_steps += 1
                                        saved_any_in_tick = True

                                if saved_any_in_tick:
                                    media_assemble.assemble_project_video(project_id)

                            for sid, leftover_sc in list(pending_map.items()):
                                tracker.log(f"⚠️ [Cảnh #{leftover_sc['scene_order']:02d}] Hết thời gian chờ render video trong lô song song.")
                                tracker.completed_steps += 1

                            flow_chrome.persist_rotated_cookies(context, acc["id"])

                flow_chrome.persist_rotated_cookies(context, acc["id"])
                context.close()

            if _shared_tracker is None:
                media_assemble.assemble_project_video(project_id, tracker=tracker)
                tracker.finish(True, "✅ Hoàn tất toàn bộ tác vụ song song trên Google Flow ULTRA!")
        except Exception as e:
            if _shared_tracker is None:
                tracker.finish(False, f"❌ Lỗi thực thi Google Flow: {e}")
            else:
                tracker.log(f"❌ Lỗi trên tài khoản #{acc.get('id')}: {e}")


def _record_model_used(scene_id: int, model_text: str) -> None:
    """Remember which model Flow actually rendered a scene's clip with (shown in the Web Studio)."""
    try:
        c = core_db.get_db()
        c.execute("UPDATE scenes SET video_model_used = ? WHERE id = ?", (str(model_text or "")[:80], int(scene_id)))
        c.commit()
        c.close()
    except Exception:
        pass


def run_quick_playground_worker(user_id: int, creation_id: int) -> None:
    """Generate a standalone single Image or Video in the Quick Playground."""
    from playwright.sync_api import sync_playwright

    tracker = flow_tracker.get_user_tracker(user_id)
    acc = flow_accounts.get_active_flow_account_for_user(user_id)
    if not acc:
        tracker.finish(False, "❌ Chưa cấu hình tài khoản Google Flow ULTRA.")
        return

    _, pw_cookies = parse_cookies_any_format(acc["cookies_raw"])
    conn = core_db.get_db()
    item = conn.execute("SELECT * FROM quick_creations WHERE id = ?", (creation_id,)).fetchone()
    conn.close()
    if not item:
        return

    mtype = item["media_type"]  # 'image' | 'video'
    ar = item["aspect_ratio"] or "9:16"
    prompt = item["prompt"]
    ref_rel = item["ref_image_relpath"]
    ref_path = (_under_root(ref_rel)) if ref_rel and (_under_root(ref_rel)).exists() else None

    quick_dir = core_db.MEDIA_STORAGE_DIR / "quick_playground"
    quick_dir.mkdir(parents=True, exist_ok=True)

    tracker.start(f"Tạo nhanh {mtype.upper()} ({ar}): {prompt[:40]}...", total_steps=1)

    browser_lock = flow_lock._acquire_browser_or_finish(tracker, "quick-playground", key=flow_accounts.account_key(acc))
    if browser_lock is None:
        return

    with browser_lock:
        try:
            with sync_playwright() as p:
                headless = bool(acc.get("headless", 1))
                context, page = flow_chrome.open_persistent_flow_context(
                    p,
                    headless=headless,
                    pw_cookies=pw_cookies,
                    cookies_updated_at=float(acc.get("updated_at") or 0.0),
                    profile_dir=flow_accounts.profile_dir_for(acc),
                )

                page.goto(flow_accounts.flow_url_for(acc), wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(6500)
                flow_chrome.persist_rotated_cookies(context, acc["id"])

                flow_ui._configure_flow_settings_dynamic(page, media_type=mtype, aspect_ratio=ar, use_frames_mode=bool(ref_path))
                if mtype == "image":
                    known = set(flow_ui._extract_all_image_urls(page))
                else:
                    known = {v["src"] for v in _extract_all_video_urls_on_page(page) if v.get("src")}

                if ref_path:
                    tracker.log(f"📎 Đính kèm ảnh tham chiếu `{ref_path.name}`...")
                    _attach_reference_image_if_present(page, ref_path)

                pbox = page.locator('div[contenteditable="true"]').first
                pbox.click()
                page.keyboard.press("ControlOrMeta+A")
                page.keyboard.press("Backspace")
                pbox.fill(prompt.split("--ar")[0].strip())
                page.wait_for_timeout(500)

                sbtn = page.locator('button[aria-label="Bắt đầu tạo"]').first
                if sbtn.count() > 0:
                    sbtn.click()
                else:
                    page.keyboard.press("Enter")

                t0 = time.time()
                timeout_s = 120 if mtype == "image" else 240
                saved_rel = ""
                while time.time() - t0 < timeout_s:
                    page.wait_for_timeout(6000)
                    if mtype == "image":
                        cur = flow_ui._extract_all_image_urls(page)
                        new_urls = [u for u in cur if u not in known]
                    else:
                        cur = _extract_all_video_urls_on_page(page)
                        new_urls = [v["src"] for v in cur if v.get("src") and v["src"] not in known]

                    if new_urls:
                        dl = context.request.get(new_urls[0], timeout=60000)
                        if dl.ok and len(dl.body()) > 4000:
                            ext = "jpg" if mtype == "image" else "mp4"
                            out_f = quick_dir / f"quick_{creation_id}.{ext}"
                            out_f.write_bytes(dl.body())
                            saved_rel = out_f.relative_to(core_db.PROJECT_ROOT).as_posix()
                            break

                flow_chrome.persist_rotated_cookies(context, acc["id"])
                context.close()

            c2 = core_db.get_db()
            if saved_rel:
                c2.execute("UPDATE quick_creations SET output_relpath = ?, status = 'completed' WHERE id = ?", (saved_rel, creation_id))
                tracker.completed_steps = 1
                tracker.finish(True, f"🎉 Đã tạo xong {mtype.upper()} tại `{saved_rel}`!")
            else:
                c2.execute("UPDATE quick_creations SET status = 'error' WHERE id = ?", (creation_id,))
                tracker.finish(False, "⚠️ Hết thời gian chờ tạo media.")
            c2.commit()
            c2.close()
        except Exception as e:
            tracker.finish(False, f"❌ Lỗi Quick Playground: {e}")
