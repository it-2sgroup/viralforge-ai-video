"""Render workers: project scenes (images/videos) and the quick playground."""
from __future__ import annotations

import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import as_completed
from pathlib import Path
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from vforge.config import defaults
from vforge.flow.common import _attach_reference_image_if_present
from vforge.flow.common import _count_rendering_cards_on_page
from vforge.flow.common import _extract_all_video_urls_on_page
from vforge.flow.common import parse_cookies_any_format
from vforge.core import database as core_db
from vforge.core import livesync
from vforge.core import paths
from vforge.flow import accounts as flow_accounts
from vforge.flow import chrome as flow_chrome
from vforge.flow import image_models
from vforge.flow import imaging
from vforge.flow import lock as flow_lock
from vforge.flow import matching as flow_matching
from vforge.flow import tracker as flow_tracker
from vforge.flow import campaign_project as flow_campaign_project
from vforge.flow import ui as flow_ui
from vforge.flow import video_models
from vforge.flow import waits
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
    """Resolve 1..`max_ref_images` (default 5) reference image paths from `|`-separated paths in `ref_image_relpath`."""
    max_refs = max(1, int(defaults.get("max_ref_images")))
    parts = [p.strip() for p in (ref_rel or "").split("|") if p.strip()]
    resolved: List[Path] = []
    for part in parts:
        cand = _under_root(part)
        if cand.exists() and cand not in resolved:
            resolved.append(cand)
        if len(resolved) >= max_refs:
            break
    if not resolved and default_ref_path and default_ref_path.exists():
        resolved.append(default_ref_path)
    return resolved


def _has_ai_first_frame(sc: dict) -> bool:
    """True when `first_frame_relpath` points to a real AI-generated scene image (from Step 1 Images), rather than a
    0.2s thumbnail extracted after direct video generation."""
    ff_rel = (sc.get("first_frame_relpath") or "").strip()
    if not ff_rel or not _under_root(ff_rel).exists():
        return False
    if (sc.get("image_model_used") or "").strip():
        return True
    if (sc.get("status") or "").strip() == "image_ready":
        return True
    # Scene already has a first_frame image before any video clip was generated -> created by Step 1 Images
    if not (sc.get("video_clip_relpath") or "").strip():
        return True
    return False


def _resolve_video_ingredient_images(
    sc: dict,
    ref_imgs: List[Path],
    use_first_frame: bool,
    default_ref_path: Optional[Path],
) -> Tuple[List[Path], str]:
    """Choose which image(s) feed Google Flow Video generation in `Thành phần` (`Ingredients`) mode.

    Priority when `use_first_frame=True`:
      1. The AI-generated scene image (`first_frame_relpath`) if Step 1 Images created one -> animates that exact scene!
      2. Raw product reference image(s) (`ref_image_relpath`, 1..5 images) when Step 1 Images was skipped.
      3. Project default reference asset (if any)."""
    ff_rel = (sc.get("first_frame_relpath") or "").strip()
    if use_first_frame and _has_ai_first_frame(sc):
        return [_under_root(ff_rel)], "ai_first_frame"
    if ref_imgs:
        return list(ref_imgs), "raw_ref_images"
    if use_first_frame and ff_rel and _under_root(ff_rel).exists():
        return [_under_root(ff_rel)], "first_frame_fallback"
    if default_ref_path and default_ref_path.exists():
        return [default_ref_path], "project_default_ref"
    return [], "none"


def _resolve_frames_pair(
    sc: dict,
    ref_imgs: List[Path],
    use_first_frame: bool,
    default_ref_path: Optional[Path],
) -> Tuple[Optional[Path], Optional[Path]]:
    """Resolve `(start_frame, end_frame)` for a scene running in Google Flow `Khung hình` (Start -> End) mode."""
    start_img: Optional[Path] = None
    end_img: Optional[Path] = None

    sf_rel = (sc.get("start_frame_relpath") or "").strip()
    ff_rel = (sc.get("first_frame_relpath") or "").strip()
    ef_rel = (sc.get("end_frame_relpath") or "").strip()

    if sf_rel and _under_root(sf_rel).exists():
        start_img = _under_root(sf_rel)
    elif use_first_frame and _has_ai_first_frame(sc):
        start_img = _under_root(ff_rel)
    elif ff_rel and _under_root(ff_rel).exists() and (use_first_frame and not ref_imgs):
        start_img = _under_root(ff_rel)
    elif ref_imgs:
        start_img = ref_imgs[0]
    elif ff_rel and _under_root(ff_rel).exists():
        start_img = _under_root(ff_rel)
    elif default_ref_path and default_ref_path.exists():
        start_img = default_ref_path

    if ef_rel and _under_root(ef_rel).exists():
        end_img = _under_root(ef_rel)
    elif len(ref_imgs) >= 2 and start_img != ref_imgs[1] and not _has_ai_first_frame(sc):
        end_img = ref_imgs[1]

    return start_img, end_img


def _pid_from_dir(proj_dir: Path) -> int:
    try:
        return int(proj_dir.name.split("_", 1)[1])
    except (IndexError, ValueError):
        return 0


def _announce_asset(tracker: flow_tracker.UserJobTracker, project_id: int, scene_id: int, scene_order: int, kind: str) -> None:
    """The moment a picture / clip is saved: mirror it to `projects/<slug>/03_assets/` and tell every watcher (the Studio
    refreshes on `media_seq`; its 1-second poll of `media-state` catches runs started from the CLI too)."""
    try:
        livesync.mirror_scene_asset(project_id, scene_id, kind)
    except Exception as exc:  # the file is saved and in the DB: a mirroring problem must not fail the render
        tracker.log(f"⚠️ [Cảnh #{scene_order:02d}] Chưa chép ngay được {kind} sang thư mục dự án ({exc}); `vf sync <slug>` sẽ chép lại.")
    tracker.asset_ready(scene_order, kind)


def _save_completed_scene_video(
    context,
    proj_dir: Path,
    sc: dict,
    video_url: str,
    force_regenerate: bool,
    total_scenes_in_run: int,
    tracker: flow_tracker.UserJobTracker,
) -> bool:
    """Download a completed Veo video stream URL and publish it AT ONCE (DB, project folder, Studio); the 0.2s thumbnail
    (only when no AI image exists) and the silent backup come after, so nothing waits on ffmpeg."""
    sc_id = int(sc["id"])
    sc_order = int(sc["scene_order"])
    pid = _pid_from_dir(proj_dir)
    try:
        dl = context.request.get(video_url, timeout=60000)
        if not dl.ok or len(dl.body()) <= 10000:
            return False
        body = dl.body()
        if b"ftyp" not in body[:64]:  # an error page or a playlist, not an MP4
            tracker.log(f"⚠️ [Cảnh #{sc_order:02d}] Dữ liệu tải về không phải MP4, bỏ qua.")
            return False
        out_mp4 = proj_dir / f"scene_{sc_id}_clip.mp4"
        part = out_mp4.with_name(out_mp4.name + ".part")
        part.write_bytes(body)
        os.replace(part, out_mp4)  # never a half-written clip under its final name
        rel_mp4 = out_mp4.relative_to(core_db.PROJECT_ROOT).as_posix()

        ff_save_rel = sc.get("first_frame_relpath") or ""
        had_ai_img = _has_ai_first_frame(sc)

        silent_bak = proj_dir / "elevenlabs_voices" / f"scene_{sc_id}_raw_silent.mp4"
        if silent_bak.exists():
            try:
                import shutil
                shutil.copy2(out_mp4, silent_bak)
            except Exception:
                pass

        c3 = core_db.get_db()
        if had_ai_img and not (sc.get("image_model_used") or "").strip():
            c3.execute(
                "UPDATE scenes SET first_frame_relpath = ?, image_model_used = 'Nano Banana', video_clip_relpath = ?, status = 'completed', updated_at = ? WHERE id = ?",
                (ff_save_rel, rel_mp4, time.time(), sc_id),
            )
        else:
            c3.execute(
                "UPDATE scenes SET first_frame_relpath = ?, video_clip_relpath = ?, status = 'completed', updated_at = ? WHERE id = ?",
                (ff_save_rel, rel_mp4, time.time(), sc_id),
            )
        c3.commit()
        c3.close()
        mb = len(body) / (1024 * 1024)
        tracker.log(f"🎉 [Cảnh #{sc_order:02d}] Đã tải xong video `{out_mp4.name}` ({mb:.2f} MB) và đưa lên giao diện ngay!")
        _announce_asset(tracker, pid, sc_id, sc_order, "video")

        # NEVER overwrite a real AI-generated scene image (`scene_<id>_first_frame.jpg`) with a 0.2s video screenshot!
        # Only extract a 0.2s thumbnail when Step 1 Images was skipped (or regenerate thumbnail when no AI image exists).
        if not had_ai_img and (force_regenerate or total_scenes_in_run == 1 or not ff_save_rel or not (_under_root(ff_save_rel)).exists()):
            out_ff = proj_dir / f"scene_{sc_id}_first_frame.jpg"
            try:
                subprocess.run(
                    ["ffmpeg", "-y", "-ss", "0.2", "-i", str(out_mp4), "-frames:v", "1", "-q:v", "2", str(out_ff)],
                    capture_output=True,
                    check=True,
                    timeout=15,
                )
                if out_ff.exists():
                    c4 = core_db.get_db()
                    c4.execute("UPDATE scenes SET first_frame_relpath = ?, updated_at = ? WHERE id = ?", (out_ff.relative_to(core_db.PROJECT_ROOT).as_posix(), time.time(), sc_id))
                    c4.commit()
                    c4.close()
                    _announce_asset(tracker, pid, sc_id, sc_order, "image")
            except Exception:
                pass
        return True
    except Exception as exc:
        tracker.log(f"⚠️ [Cảnh #{sc_order:02d}] Lỗi khi tải video: {exc}")
        return False


def _record_image_model_used(scene_id: int, model_text: str) -> None:
    try:
        c = core_db.get_db()
        c.execute("UPDATE scenes SET image_model_used = ? WHERE id = ?", (str(model_text or "")[:80], int(scene_id)))
        c.commit()
        c.close()
    except Exception:
        pass


def _generate_end_frame_for_scene(
    page,
    context,
    proj_dir: Path,
    sc: dict,
    start_img_path: Optional[Path],
    sniffer: flow_matching.FlowNetworkSniffer,
    tracker: flow_tracker.UserJobTracker,
    png_cache_dir: Path,
    aspect_ratio: str = "9:16",
) -> Optional[Path]:
    """Generate the matching End Frame (`scene_<id>_end_frame.jpg`) from `end_image_prompt`, attaching `start_img_path`
    as reference so camera perspective and environment stay locked between Start and End frames."""
    end_prompt = (sc.get("end_image_prompt") or "").strip()
    if not end_prompt:
        return None
    sc_id, sc_order = int(sc["id"]), int(sc["scene_order"])
    known_imgs = set(flow_ui._extract_all_image_urls(page))
    attach_refs = [start_img_path] if (start_img_path and start_img_path.exists()) else []
    tracker.log(f"🖼️ [Cảnh #{sc_order:02d}] Đang tạo thêm Ảnh Khung Cuối (End Frame) khóa góc máy từ Ảnh Đầu...")
    flow_ui._submit_scene_to_flow_composer(
        page,
        sc,
        "image",
        attach_refs,
        sniffer,
        tracker,
        png_cache_dir=png_cache_dir,
        prompt_override=end_prompt,
    )
    deadline = waits.image_deadline(1)
    while True:
        page.wait_for_timeout(4000)
        rendering_now = _count_rendering_cards_on_page(page)
        if deadline.expired(rendering_now):
            break
        cur_imgs = flow_ui._extract_all_image_urls(page)
        new_imgs = [u for u in cur_imgs if u not in known_imgs]
        if new_imgs and rendering_now == 0:
            out_end = proj_dir / f"scene_{sc_id}_end_frame.jpg"
            end_res = _download_scene_image(context, new_imgs[0], out_end, aspect_ratio, tracker, sc_order, "ảnh khung cuối")
            if end_res.ok:
                rel_end = out_end.relative_to(core_db.PROJECT_ROOT).as_posix()
                c_end = core_db.get_db()
                c_end.execute(
                    "UPDATE scenes SET end_frame_relpath = ?, updated_at = ? WHERE id = ?",
                    (rel_end, time.time(), sc_id),
                )
                c_end.commit()
                c_end.close()
                _announce_asset(tracker, int(sc.get("project_id") or 0), sc_id, sc_order, "image")
                tracker.log(f"   🎉 [Cảnh #{sc_order:02d}] Đã lưu Ảnh Khung Cuối `{out_end.name}` ({out_end.stat().st_size // 1024} KB, {end_res.width}x{end_res.height})!")
                return out_end
            tracker.log(f"⚠️ [Cảnh #{sc_order:02d}] Ảnh Khung Cuối không đạt: {end_res.summary()}")
            return None
    tracker.log(f"⚠️ [Cảnh #{sc_order:02d}] Hết thời gian chờ tạo Ảnh Khung Cuối.")
    return None


def _download_scene_image(context, img_url: str, dest: Path, aspect_ratio: str, tracker: flow_tracker.UserJobTracker, sc_order: int, what: str = "ảnh") -> imaging.ImageResult:
    """Fetch `img_url` at full resolution and save it as a REAL JPEG of the right ratio at `dest`.

    The page only shows a thumbnail (286x512 was seen), so the full-size URL is tried first and the URL as found last.
    Whatever is saved passes `imaging.process_scene_image` (genuine format, no 3-copies sheet, ratio, minimum size); a
    picture that fails is NOT saved, so the scene is reported missing instead of carrying a bad frame."""
    min_short = int(defaults.get("min_image_short_side"))
    last = imaging.ImageResult(ok=False, issues=["không tải được ảnh từ Google Flow"])
    for cand in imaging.full_res_candidates(img_url):
        try:
            resp = context.request.get(cand, timeout=45000)
            if not resp.ok:
                continue
            res = imaging.process_scene_image(resp.body(), dest, aspect_ratio, min_short)
        except Exception as exc:
            last = imaging.ImageResult(ok=False, issues=[f"lỗi tải ảnh: {exc}"])
            continue
        if res.ok:
            if res.actions:
                tracker.log(f"   🛠️ [Cảnh #{sc_order:02d}] Chuẩn hoá {what}: " + "; ".join(res.actions) + f" → {res.width}x{res.height}")
            return res
        last = res
    return last


class _FrameDistance:
    """Perceptual distance between a scene's first-frame image and the first frame of a video card on Flow (cached)."""

    def __init__(self, context, work_dir: Path, max_downloads: int = 12) -> None:
        self.context, self.work_dir, self.max_downloads = context, work_dir, max_downloads
        self._card_hash: Dict[str, Optional[int]] = {}
        self._downloads = 0

    def _hash_card(self, url: str) -> Optional[int]:
        if url in self._card_hash:
            return self._card_hash[url]
        value: Optional[int] = None
        if self._downloads < self.max_downloads:
            self._downloads += 1
            try:
                dl = self.context.request.get(url, timeout=60000)
                if dl.ok and len(dl.body()) > 10000:
                    self.work_dir.mkdir(parents=True, exist_ok=True)
                    tmp = self.work_dir / f".collect_probe_{self._downloads}.mp4"
                    tmp.write_bytes(dl.body())
                    value = imaging.average_hash(tmp, is_video=True)
                    tmp.unlink(missing_ok=True)
            except Exception:
                value = None
        self._card_hash[url] = value
        return value

    def __call__(self, sc: dict, card: dict) -> Optional[int]:
        ff = (sc.get("first_frame_relpath") or "").strip()
        ref = _under_root(ff) if ff else None
        if ref is None or not ref.exists():
            return None
        a = imaging.average_hash(ref)
        b = self._hash_card(card.get("src") or "")
        return imaging.hamming(a, b) if a is not None and b is not None else None


def collect_rendered_videos(
    page,
    context,
    proj_dir: Path,
    scenes: List[dict],
    tracker: flow_tracker.UserJobTracker,
    model_text: str = "",
    exclude_urls: Optional[set] = None,
    max_cards: int = 40,
) -> List[int]:
    """Download clips that are ALREADY on the Flow page for scenes that have none, matched by prompt and (when the prompt
    is ambiguous) by first frame. Used when a wait timed out but Flow went on to finish the render. Returns the scene
    ids that were collected. A card that cannot be tied to exactly one scene is left alone."""
    if not scenes:
        return []
    proj_dir.mkdir(parents=True, exist_ok=True)
    cards = [c for c in _extract_all_video_urls_on_page(page, max_cards=max_cards) if c.get("src") and flow_matching.url_key(c["src"]) not in {flow_matching.url_key(u) for u in (exclude_urls or set())}]
    if not cards:
        tracker.log("🔎 Không thấy clip nào trên trang Flow để thu lại.")
        return []
    matched = flow_matching.match_cards_for_collect(scenes, cards, frame_distance=_FrameDistance(context, proj_dir / ".collect"))
    by_id = {int(sc["id"]): sc for sc in scenes}
    got: List[int] = []
    for sid, url in matched.items():
        sc = by_id.get(sid)
        if sc and _save_completed_scene_video(context, proj_dir, sc, url, True, 1, tracker):
            if model_text:
                _record_model_used(sid, model_text)
            tracker.log(f"📥 [Cảnh #{int(sc['scene_order']):02d}] Đã thu lại clip Flow render xong sau khi hết thời gian chờ (không tốn thêm credit).")
            got.append(sid)
    left = [int(by_id[i]["scene_order"]) for i in by_id if i not in got]
    if left:
        tracker.log(f"🔎 Chưa ghép chắc chắn được clip nào cho cảnh {', '.join('#%02d' % o for o in left)}; giữ nguyên để tránh gán nhầm.")
    return got


def _group_video_batches(scenes: List[dict], proj_speed: float) -> List[Tuple[str, bool, int, List[dict]]]:
    """Group scenes by `(video_model_key, use_frames_mode, flow_duration_sec)`, keeping cheap models first and
    preserving scene order inside each group."""
    buckets: Dict[Tuple[str, bool, int], List[dict]] = {}
    for model_key, model_scenes in video_models.group_scenes(scenes):
        for sc in model_scenes:
            is_frames = video_models.uses_frames_mode(sc)
            # Note: Veo 3.1 Quality blocks image chips in Ingredients mode on Flow; if a scene uses veo3-quality and
            # did not explicitly force `ingredients`, switch to Frames mode (`Bắt đầu` / `Kết thúc`) automatically so
            # reference / first-frame images attach cleanly without disabled chips.
            if model_key == video_models.PREMIUM_MODEL and video_models.normalize_input_mode(sc.get("video_input_mode")) == video_models.AUTO:
                has_any_img = any(
                    bool(str(sc.get(k) or "").strip())
                    for k in ("start_frame_relpath", "end_frame_relpath", "first_frame_relpath", "ref_image_relpath")
                )
                if has_any_img:
                    is_frames = True
            dur_sec = defaults.flow_video_seconds(sc.get("duration_sec"), proj_speed)
            # Discrete Veo toggles only offer 4s / 6s (capped <= 6s), so bucket 5s -> 6s on Veo to avoid extra settings clicks
            if model_key == video_models.PREMIUM_MODEL and dur_sec == 5:
                dur_sec = min(6, int(defaults.get("flow_video_duration_sec")))
            buckets.setdefault((model_key, is_frames, dur_sec), []).append(sc)
    return [(mk, fm, ds, grp) for (mk, fm, ds), grp in buckets.items()]


def run_project_scenes_worker(
    user_id: int,
    project_id: int,
    scene_ids: List[int],
    gen_mode: str = "video",  # 'image' | 'video' | 'both'
    use_first_frame: bool = True,
    force_regenerate: bool = False,
    account_id: Optional[int] = None,
    parallel_window: Optional[int] = None,
    parallel_accounts: bool = True,
    _shared_tracker: Optional[flow_tracker.UserJobTracker] = None,
    force_images: bool = False,
) -> None:
    """Background worker to generate First-Frame (+ optional End-Frame) images and/or AI Videos for project scenes.

    `force_images`: regenerate the AI images even when one is already recorded (without forcing the videos too).
    `parallel_window`: scenes sent to Flow together for VIDEOS (default 1 = one at a time). Images are always made one
    at a time: Flow gives no per-image identifier, so with several in flight the result of one scene was saved under another."""
    from playwright.sync_api import sync_playwright

    parallel_window = max(1, min(8, int(parallel_window or defaults.get("parallel_window"))))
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
                                **({"force_images": True} if force_images else {}),
                            )
                            for aid, sub_sids in shards.items()
                        ]
                        for f in as_completed(futs):
                            try:
                                f.result()
                            except Exception as exc:
                                shard_failures += 1
                                tracker.log(f"⚠️ Lỗi nhánh tài khoản song song: {exc}")
                    livesync.assembler_for(project_id, media_assemble.assemble_project_video).wait()
                    media_assemble.assemble_project_video(project_id, tracker=tracker)
                    if shard_failures or tracker.error_count:
                        tracker.finish(False, "❌ Có nhánh tài khoản Google Flow bị lỗi (xem log phía trên); các cảnh đã tạo được vẫn được giữ lại.")
                    else:
                        tracker.finish(True, "✅ Hoàn tất render song song đa tài khoản trên Google Flow ULTRA!")
                    return

    acc = flow_accounts.get_active_flow_account_for_user(user_id, account_id)
    if account_id and not acc:
        if _shared_tracker is None:
            tracker.finish(False, f"❌ Không tìm thấy tài khoản Google Flow #{account_id}, hoặc tài khoản đã bị tắt (`vf flow-accounts enable {account_id}`).")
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

    proj_dict = dict(proj)
    aspect_ratio = proj_dict.get("aspect_ratio") or "9:16"
    proj_speed = defaults.speed(proj_dict.get("speed_multiplier"))
    proj_ref_assets = _load_reference_assets(proj)
    default_ref_path = (_under_root(proj_ref_assets[0])) if proj_ref_assets and (_under_root(proj_ref_assets[0])).exists() else None

    proj_dir = core_db.MEDIA_STORAGE_DIR / f"proj_{project_id}"
    proj_dir.mkdir(parents=True, exist_ok=True)
    png_cache_dir = proj_dir / ".png_cache"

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

                flow_chrome.persist_rotated_cookies(context, acc["id"])
                tracker.log(f"✅ Đã mở Google Flow ULTRA: {page.title()}")

                # STEP 1: PARALLEL IMAGE GENERATION (Nano Banana 2.1 / Nano Banana Pro / Nano Banana 2 Lite)
                if gen_mode in ("image", "both"):
                    todo_img_scenes: List[dict] = []
                    for sc in scenes:
                        has_ff = bool(sc.get("first_frame_relpath") and (_under_root(sc["first_frame_relpath"])).exists())
                        needs_ef = (
                            video_models.uses_frames_mode(sc)
                            and bool((sc.get("end_image_prompt") or "").strip())
                            and not (sc.get("end_frame_relpath") and (_under_root(sc["end_frame_relpath"])).exists())
                        )
                        if len(scenes) > 1 and not force_regenerate and not force_images and has_ff and not needs_ef:
                            tracker.log(f"⏭️ [Cảnh #{sc['scene_order']:02d}] Đã có sẵn ảnh First-Frame, bỏ qua.")
                            tracker.completed_steps += 1
                        else:
                            todo_img_scenes.append(sc)

                    for img_model_key, img_group in image_models.group_scenes(todo_img_scenes):
                        locked_img_model = flow_ui._configure_flow_settings_dynamic(
                            page,
                            media_type="image",
                            aspect_ratio=aspect_ratio,
                            fixed_model_name=image_models.label(img_model_key),
                            model_pattern=image_models.option_pattern(img_model_key),
                        ) or image_models.label(img_model_key)
                        tracker.log(
                            f"🔒 [MODEL ẢNH]: {locked_img_model} cho cảnh {', '.join('#%02d' % s['scene_order'] for s in img_group)} · Song Song {parallel_window} cảnh/lô · {aspect_ratio} · x1"
                        )
                        if not image_models.text_matches(img_model_key, locked_img_model):
                            tracker.log(
                                f"⚠️ Không chọn được model ảnh «{image_models.label(img_model_key)}» trên Google Flow (đang là «{locked_img_model}»); dùng model đang chọn."
                            )

                        known_imgs = set(flow_ui._extract_all_image_urls(page))
                        if parallel_window > 1:
                            tracker.log("ℹ️ Ảnh luôn được tạo từng cảnh một (Flow không cho biết ảnh nào thuộc cảnh nào khi chạy chồng nhau); video vẫn theo `--parallel-window`.")
                        img_window = 1
                        sniffer.begin_wave(1)
                        total_img_waves = len(img_group)
                        for w_idx in range(0, len(img_group), img_window):
                            wave = img_group[w_idx : w_idx + img_window]
                            wave_num = (w_idx // img_window) + 1
                            wave_lbl = ", ".join(f"#{s['scene_order']:02d}" for s in wave)
                            tracker.log(f"🖼️ [Ảnh {wave_num}/{total_img_waves}] Đang tạo ảnh cảnh {wave_lbl}...")

                            for sc in wave:
                                ref_rel = sc.get("ref_image_relpath") or ""
                                ref_files = _resolve_scene_ref_images(ref_rel, default_ref_path)
                                flow_ui._submit_scene_to_flow_composer(
                                    page, sc, "image", ref_files, sniffer, tracker, png_cache_dir=png_cache_dir
                                )

                            pending_imgs = list(wave)
                            saved_start_paths: Dict[int, Path] = {}
                            img_deadline = waits.image_deadline(len(wave))
                            rendering_cnt = 1
                            while pending_imgs:
                                page.wait_for_timeout(int(defaults.get("flow_poll_image_ms")))
                                rendering_cnt = _count_rendering_cards_on_page(page)
                                cur_imgs = flow_ui._extract_all_image_urls(page)
                                new_imgs = [u for u in cur_imgs if u not in known_imgs]
                                if not new_imgs:
                                    if img_deadline.expired(rendering_cnt):
                                        break
                                    continue
                                if rendering_cnt > 0 and not img_deadline.expired(rendering_cnt) and len(new_imgs) < len(pending_imgs):
                                    continue
                                sc = pending_imgs[0]
                                img_url = new_imgs[0]
                                known_imgs.add(img_url)
                                sc_id, sc_order = int(sc["id"]), int(sc["scene_order"])
                                out_img = proj_dir / f"scene_{sc_id}_first_frame.jpg"
                                img_res = _download_scene_image(context, img_url, out_img, aspect_ratio, tracker, sc_order)
                                if not img_res.ok:
                                    tracker.log(f"⚠️ [Cảnh #{sc_order:02d}] Ảnh nhận được không đạt, không lưu: {img_res.summary()}")
                                    if img_deadline.expired(rendering_cnt):
                                        break
                                    continue
                                saved_start_paths[sc_id] = out_img
                                rel_out = out_img.relative_to(core_db.PROJECT_ROOT).as_posix()
                                c2 = core_db.get_db()
                                c2.execute(
                                    "UPDATE scenes SET first_frame_relpath = ?, status = CASE WHEN video_clip_relpath != '' THEN 'completed' ELSE 'image_ready' END, updated_at = ? WHERE id = ?",
                                    (rel_out, time.time(), sc_id),
                                )
                                c2.commit()
                                c2.close()
                                _record_image_model_used(sc_id, locked_img_model)
                                tracker.log(f"🎉 [Cảnh #{sc_order:02d}] Đã lưu ảnh First-Frame {img_res.width}x{img_res.height} ({out_img.stat().st_size // 1024} KB) và đưa lên giao diện ngay!")
                                _announce_asset(tracker, project_id, sc_id, sc_order, "image")
                                pending_imgs.remove(sc)
                                tracker.completed_steps += 1

                            for sc in pending_imgs:
                                tracker.log(f"⚠️ [Cảnh #{sc['scene_order']:02d}] Hết thời gian chờ tạo ảnh (hoặc ảnh không đạt chuẩn). Chạy lại bằng `vf gen <slug> --step images --force-images --scenes {sc['scene_order']}`.")
                                tracker.completed_steps += 1

                            # For scenes in `frames` (Start -> End) mode that also specify `end_image_prompt`, generate End Frame locked to Start Frame
                            for sc in wave:
                                sc_id = int(sc["id"])
                                if not video_models.uses_frames_mode(sc):
                                    continue
                                if not (sc.get("end_image_prompt") or "").strip():
                                    continue
                                existing_ef = sc.get("end_frame_relpath") or ""
                                if not force_regenerate and existing_ef and (_under_root(existing_ef)).exists():
                                    continue
                                start_p = saved_start_paths.get(sc_id)
                                if start_p is None and sc.get("first_frame_relpath") and (_under_root(sc["first_frame_relpath"])).exists():
                                    start_p = _under_root(sc["first_frame_relpath"])
                                _generate_end_frame_for_scene(page, context, proj_dir, sc, start_p, sniffer, tracker, png_cache_dir, aspect_ratio)
                                known_imgs.update(flow_ui._extract_all_image_urls(page))

                            flow_chrome.persist_rotated_cookies(context, acc["id"])

                # STEP 2: PARALLEL VIDEO GENERATION (<= 6s clip cap · Ingredients up to 5 refs OR Start->End Frames mode)
                if gen_mode in ("video", "both"):
                    observed_render_secs: List[float] = []
                    live_master = livesync.assembler_for(project_id, media_assemble.assemble_project_video)
                    existing_vids = _extract_all_video_urls_on_page(page, max_cards=max(15, parallel_window * 3))
                    known_vids = {flow_matching.url_key(v["src"]) for v in existing_vids if v.get("src")}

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

                    batches = _group_video_batches(todo_vid_scenes, proj_speed)
                    if batches:
                        tracker.log(
                            "🎬 Lô render video: "
                            + " · ".join(
                                f"{video_models.label(mk)} ({'Khung Đầu→Cuối' if fm else 'Thành phần'} · {ds}s) → "
                                + ", ".join(f"#{s['scene_order']:02d}" for s in g)
                                for mk, fm, ds, g in batches
                            )
                        )

                    for model_key, is_frames, flow_dur_sec, group_scenes in batches:
                        locked_vid_model = flow_ui._configure_flow_settings_dynamic(
                            page,
                            media_type="video",
                            aspect_ratio=aspect_ratio,
                            use_frames_mode=is_frames,
                            fixed_model_name=video_models.label(model_key),
                            model_pattern=video_models.option_pattern(model_key),
                            video_duration_sec=flow_dur_sec,
                        ) or video_models.label(model_key)
                        mode_lbl = "Khung hình Đầu → Cuối" if is_frames else f"Thành phần (tối đa {defaults.get('max_ref_images')} ảnh)"
                        tracker.log(
                            f"🔒 [MODEL VIDEO]: {locked_vid_model} · {mode_lbl} · {flow_dur_sec}s · {aspect_ratio} · 720p · cảnh {', '.join('#%02d' % s['scene_order'] for s in group_scenes)}"
                        )
                        if not video_models.text_matches(model_key, locked_vid_model):
                            tracker.log(
                                f"⚠️ Không chọn được model «{video_models.label(model_key)}» trong Google Flow (đang là «{locked_vid_model}»); các cảnh này sẽ render bằng model đang chọn."
                            )

                        known_vids |= {flow_matching.url_key(v["src"]) for v in _extract_all_video_urls_on_page(page, max_cards=max(15, parallel_window * 3)) if v.get("src")}
                        total_waves = (len(group_scenes) + parallel_window - 1) // parallel_window
                        for w_idx in range(0, len(group_scenes), parallel_window):
                            wave = group_scenes[w_idx : w_idx + parallel_window]
                            wave_num = (w_idx // parallel_window) + 1
                            wave_lbl = ", ".join(f"#{s['scene_order']:02d}" for s in wave)
                            tracker.log(
                                f"⚡ [Lô Video Song Song {wave_num}/{total_waves}] Đang bắn liên hoàn {len(wave)} cảnh ({wave_lbl}) lên cụm GPU Google Flow..."
                            )

                            # PHASE 1: Rapid-Fire Submit all scenes in the parallel wave
                            sniffer.begin_wave(len(wave))
                            for sc in wave:
                                ff_rel = sc.get("first_frame_relpath") or ""
                                ref_rel = sc.get("ref_image_relpath") or ""
                                ref_imgs = _resolve_scene_ref_images(ref_rel, None)

                                if is_frames:
                                    start_img, end_img = _resolve_frames_pair(sc, ref_imgs, use_first_frame, default_ref_path)
                                    flow_ui._submit_scene_to_flow_composer(
                                        page,
                                        sc,
                                        "video",
                                        None,
                                        sniffer,
                                        tracker,
                                        use_frames_mode=True,
                                        start_frame=start_img,
                                        end_frame=end_img,
                                        png_cache_dir=png_cache_dir,
                                    )
                                else:
                                    attach_imgs, img_src_kind = _resolve_video_ingredient_images(
                                        sc, ref_imgs, use_first_frame, default_ref_path
                                    )
                                    if img_src_kind == "ai_first_frame":
                                        tracker.log(
                                            f"🖼️ [Cảnh #{sc['scene_order']:02d}] Dùng Ảnh AI đã tạo (`{attach_imgs[0].name}`) để tạo Video!"
                                        )
                                    flow_ui._submit_scene_to_flow_composer(
                                        page,
                                        sc,
                                        "video",
                                        attach_imgs,
                                        sniffer,
                                        tracker,
                                        use_frames_mode=False,
                                        png_cache_dir=png_cache_dir,
                                    )

                            # PHASE 2: Concurrent Poll & Collect all scenes in the wave as they render in parallel
                            pending_map: Dict[int, dict] = {int(sc["id"]): sc for sc in wave}
                            t0 = time.time()
                            tick, prev_rendering = 0, 99
                            vid_deadline = waits.video_deadline(len(wave), observed_render_secs)
                            idle_render_streaks = 0
                            rendering_cnt = 1

                            while pending_map:
                                page.wait_for_timeout(int(defaults.get("flow_poll_video_ms")))
                                tick += 1
                                if page.is_closed():
                                    raise RuntimeError("Trình duyệt Google Flow đã bị đóng giữa chừng khi đang render song song.")
                                if "/about" in page.url or "accounts.google.com" in page.url:
                                    raise RuntimeError("Phiên Google Flow bị đăng xuất khi đang render song song.")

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

                                # The card scan clicks every card (slow). Skip it while the network sniffer already holds a finished
                                # URL for a waiting scene (exact, no scan needed), and otherwise scan when a card has just finished
                                # rendering, when nothing renders any more, or every third poll.
                                sniffer_has_result = any(sid in sniffer.completed_video_urls for sid in pending_map)
                                scan_now = not sniffer_has_result and (rendering_cnt < prev_rendering or rendering_cnt == 0 or tick % 3 == 0)
                                prev_rendering = rendering_cnt
                                cur_cards = _extract_all_video_urls_on_page(page, max_cards=max(len(wave) + 2, 6)) if scan_now else []
                                unclaimed_cards = [
                                    c for c in cur_cards
                                    if c.get("src") and flow_matching.url_key(c["src"]) not in known_vids and int(c.get("card_index", 0)) < len(wave) + 2
                                ]

                                all_settled = (
                                    (rendering_cnt == 0 and (len(unclaimed_cards) >= len(pending_map) or idle_render_streaks >= 2))
                                    or (vid_deadline.elapsed() >= vid_deadline.limit() - 15)
                                )

                                pending_list = [sc for sc in wave if int(sc["id"]) in pending_map]
                                matched_urls = flow_matching.match_completed_cards_to_scenes(
                                    pending_scenes=pending_list,
                                    unclaimed_cards=unclaimed_cards,
                                    sniffer=sniffer,
                                    all_wave_settled=all_settled,
                                    exclude_urls=known_vids,
                                    all_scenes=scenes,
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
                                    if _save_completed_scene_video(context, proj_dir, sc_obj, v_url, force_regenerate, len(scenes), tracker):
                                        known_vids.add(flow_matching.url_key(v_url))  # only a clip that was really saved is "used up"; a failed download is retried
                                        _record_model_used(sid, locked_vid_model)
                                        pending_map.pop(sid, None)
                                        tracker.completed_steps += 1
                                        saved_any_in_tick = True
                                        vid_deadline.note_completed()
                                        observed_render_secs.append(vid_deadline.elapsed())

                                if saved_any_in_tick:
                                    live_master.request()  # in the background: rendering the next scene never waits on ffmpeg
                                if pending_map and vid_deadline.expired(rendering_cnt):
                                    break

                            if pending_map:
                                # The wait ended but Flow may still have finished the clips: pick them up before giving up.
                                tracker.log(f"⏱️ Hết thời gian chờ sau {int(vid_deadline.elapsed())}s; thử thu lại clip đã render xong trên Flow...")
                                got = collect_rendered_videos(
                                    page, context, proj_dir, [pending_map[i] for i in pending_map], tracker,
                                    model_text=locked_vid_model, exclude_urls=known_vids,
                                )
                                for sid in got:
                                    pending_map.pop(sid, None)
                                    tracker.completed_steps += 1
                                if got:
                                    live_master.request()

                            for sid, leftover_sc in list(pending_map.items()):
                                tracker.log(f"⚠️ [Cảnh #{leftover_sc['scene_order']:02d}] Hết thời gian chờ render video. Nếu Flow vẫn đang render, chạy `vf flow-collect <slug> --scenes {leftover_sc['scene_order']}` sau ít phút để thu lại (không tốn thêm credit).")
                                tracker.completed_steps += 1

                            flow_chrome.persist_rotated_cookies(context, acc["id"])

                flow_chrome.persist_rotated_cookies(context, acc["id"])
                context.close()

            if _shared_tracker is None:
                livesync.assembler_for(project_id, media_assemble.assemble_project_video).wait()
                media_assemble.assemble_project_video(project_id, tracker=tracker)
                tracker.finish(True, "✅ Hoàn tất toàn bộ tác vụ song song trên Google Flow ULTRA!")
        except Exception as e:
            if _shared_tracker is None:
                tracker.finish(False, f"❌ Lỗi thực thi Google Flow: {e}")
            else:
                tracker.log(f"❌ Lỗi trên tài khoản #{acc.get('id')}: {e}")


def run_collect_worker(
    user_id: int,
    project_id: int,
    scene_ids: List[int],
    account_id: Optional[int] = None,
    only_missing: bool = True,
) -> List[int]:
    """Open the campaign's Flow project and download the clips that are ALREADY rendered there for scenes that have none
    (a wait timed out, the browser closed, the run was interrupted). Nothing is submitted, so no credit is spent.

    Returns the ids of the scenes that got a clip. Cards are tied to scenes by prompt, then by first frame; a card that
    cannot be tied to exactly one scene is left alone (`vf gen`/`retry` can render that scene)."""
    from playwright.sync_api import sync_playwright

    tracker = flow_tracker.get_user_tracker(flow_tracker.tracker_key(user_id, account_id))
    acc = flow_accounts.get_active_flow_account_for_user(user_id, account_id)
    if not acc:
        tracker.finish(False, "❌ Không có tài khoản Google Flow dùng được (chưa có cookie, hoặc đã bị tắt).")
        return []
    _, pw_cookies = parse_cookies_any_format(acc["cookies_raw"] or "")
    if not pw_cookies and not account_id:
        tracker.finish(False, "❌ Cookie trong tài khoản Google Flow không hợp lệ hoặc bị trống.")
        return []

    conn = core_db.get_db()
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    placeholders = ",".join("?" for _ in scene_ids)
    rows = [dict(r) for r in conn.execute(
        f"SELECT * FROM scenes WHERE project_id = ? AND id IN ({placeholders}) ORDER BY scene_order ASC", [project_id, *scene_ids]
    ).fetchall()] if scene_ids else []
    conn.close()
    if not proj:
        tracker.finish(False, f"❌ Không tìm thấy dự án #{project_id}")
        return []
    todo = [r for r in rows if not (only_missing and (r.get("video_clip_relpath") or "").strip() and _under_root(r["video_clip_relpath"]).exists())]
    if not todo:
        tracker.start("Thu lại clip đã render trên Flow", 1)
        tracker.finish(True, "✅ Mọi cảnh được chọn đã có clip; không cần thu lại.")
        return []

    proj_dir = core_db.MEDIA_STORAGE_DIR / f"proj_{project_id}"
    proj_dir.mkdir(parents=True, exist_ok=True)
    tracker.start(f"Dự án [{proj['title'][:28]}] · Thu lại clip đã render trên Flow ({len(todo)} cảnh)", len(todo))
    browser_lock = flow_lock._acquire_browser_or_finish(tracker, f"collect-project-{project_id}", key=flow_accounts.account_key(acc))
    if browser_lock is None:
        return []
    got: List[int] = []
    with browser_lock:
        try:
            with sync_playwright() as p:
                context, page = flow_chrome.open_persistent_flow_context(
                    p,
                    headless=bool(acc.get("headless", 1)),
                    pw_cookies=pw_cookies,
                    cookies_updated_at=float(acc.get("updated_at") or 0.0),
                    profile_dir=flow_accounts.profile_dir_for(acc),
                )
                try:
                    flow_campaign_project.open_campaign_project(page, acc, int(proj["campaign_id"]), tracker.log)
                except flow_campaign_project.FlowProjectError as exc:
                    context.close()
                    tracker.finish(False, f"❌ Không mở được dự án Google Flow của chiến dịch: {exc}")
                    return []
                flow_chrome.persist_rotated_cookies(context, acc["id"])
                tracker.log(f"✅ Đã mở Google Flow: {page.title()}")
                got = collect_rendered_videos(page, context, proj_dir, todo, tracker)
                tracker.completed_steps = len(got)
                flow_chrome.persist_rotated_cookies(context, acc["id"])
                context.close()
            if got:
                media_assemble.assemble_project_video(project_id, tracker=tracker)
            tracker.finish(True, f"✅ Đã thu lại {len(got)}/{len(todo)} clip." if got else "ℹ️ Không thu lại được clip nào (Flow chưa render xong, hoặc không ghép chắc chắn được).")
        except Exception as exc:
            tracker.finish(False, f"❌ Lỗi khi thu lại clip: {exc}")
    return got


def _record_model_used(scene_id: int, model_text: str) -> None:
    """Remember which model Flow actually rendered a scene's clip with (shown in the Web Studio)."""
    try:
        c = core_db.get_db()
        c.execute("UPDATE scenes SET video_model_used = ? WHERE id = ?", (str(model_text or "")[:80], int(scene_id)))
        c.commit()
        c.close()
    except Exception:
        pass


def run_quick_playground_worker(user_id: int, creation_id: int, image_model_choice: str = "") -> None:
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

                if mtype == "image":
                    img_key = image_models.resolve({"image_model": image_model_choice})
                    flow_ui._configure_flow_settings_dynamic(
                        page,
                        media_type="image",
                        aspect_ratio=ar,
                        fixed_model_name=image_models.label(img_key),
                        model_pattern=image_models.option_pattern(img_key),
                    )
                    known = set(flow_ui._extract_all_image_urls(page))
                else:
                    flow_ui._configure_flow_settings_dynamic(
                        page,
                        media_type="video",
                        aspect_ratio=ar,
                        use_frames_mode=bool(ref_path),
                        video_duration_sec=int(defaults.get("flow_video_duration_sec")),
                    )
                    known = {v["src"] for v in _extract_all_video_urls_on_page(page) if v.get("src")}

                if ref_path:
                    tracker.log(f"📎 Đính kèm ảnh tham chiếu `{ref_path.name}`...")
                    if mtype == "video":
                        flow_ui._attach_frame_slot(page, "start_frame_slot", ref_path, cache_dir=quick_dir / ".png_cache")
                    else:
                        _attach_reference_image_if_present(page, ref_path)

                pbox = page.locator('div[contenteditable="true"]').first
                pbox.click()
                page.keyboard.press("ControlOrMeta+A")
                page.keyboard.press("Backspace")
                pbox.fill(prompt.split("--ar")[0].strip())
                page.wait_for_timeout(500)

                sbtn = flow_ui.create_button(page)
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
            tracker.finish(False, f"❌ Lỗi tạo nhanh: {e}")
