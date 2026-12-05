"""`gen` and the lower-level `generate`."""
from __future__ import annotations

import argparse
import sys

from vforge.config import defaults
from vforge.cli import common as C
from vforge.core import autonomy, scene_media


def _scene_ids_for(pid: int, orders: list) -> list:
    conn = C.get_db()
    try:
        rows = conn.execute("SELECT id, scene_order FROM scenes WHERE project_id = ?", (pid,)).fetchall()
    finally:
        conn.close()
    wanted = {int(o) for o in orders}
    return [int(r["id"]) for r in rows if int(r["scene_order"]) in wanted]


def _try_collect(pid: int, orders: list, account) -> None:
    """Before rendering a missing clip again (credits!), pick up what Flow already rendered for it. Never raises."""
    try:
        C.run_collect_worker(user_id=1, project_id=pid, scene_ids=_scene_ids_for(pid, orders), account_id=account)
    except Exception as exc:  # a browser problem here must not hide the real result of the run
        print(f"⚠️ Không thu lại được clip có sẵn trên Flow: {exc}")


def cmd_gen(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug = args.slug.strip().lower()
    pid = C._ensure_synced_db_project(slug)
    if pid <= 0:
        C.emit_output({"ok": False, "command": "gen", "summary": f"Chưa có `plan.json` hợp lệ cho dự án `{slug}`."}, as_json=args.json)
        return 1

    step_map = {"images": "image", "image": "image", "videos": "video", "video": "video", "voice": "voice", "both": "both", "all": "all"}
    step = step_map.get(args.step.lower(), "all")
    force_images = bool(getattr(args, "force_images", False))
    collect_only = bool(getattr(args, "collect", False))
    max_retries = int(autonomy.get("max_retries"))
    if collect_only and step != "video":
        raise C.InputError("`--collect` chỉ dùng với `--step videos` (thu lại clip đã render sẵn trên Flow, không tạo mới).")
    if force_images and step not in ("image", "both", "all"):
        raise C.InputError("`--force-images` chỉ dùng với `--step images|both|all`.")

    worker_errors: list[str] = []
    parallel_window = max(1, int(getattr(args, "parallel_window", 0) or defaults.get("parallel_window")))

    def _run(scene_orders: list[int] | None, pw: int = parallel_window) -> bool:
        """Run one worker pass. False when the worker itself failed (expired login, busy/unknown account, dead
        browser...) -- a pass that skips already-existing scenes must not be reported as a success then."""
        tracker = C.get_user_tracker(C.tracker_key(1, None if step == "voice" else getattr(args, "account", None)))
        tracker.status = "idle"
        cmd_generate(
            argparse.Namespace(
                project_id=pid,
                step=step,
                scenes=",".join(str(n) for n in scene_orders) if scene_orders else args.scenes,
                with_first_frame_images=(step in ("both", "all")),
                account_id=getattr(args, "account", None),
                parallel_window=pw,
                parallel_accounts=not getattr(args, "no_parallel_accounts", False),
                force_images=force_images,
            )
        )
        if tracker.status == "error":
            worker_errors.append(next((ln for ln in reversed(tracker.logs) if "❌" in ln or "⚠️" in ln), "Worker Google Flow báo lỗi."))
            return False
        return True

    missing: list[int] = []
    batch_size = max(0, int(getattr(args, "batch_size", 0) or 0))
    usable_accounts = C.list_flow_account_ids() if (step in ("image", "video") and getattr(args, "account", None) is None) else []
    multi_account_sharding = len(usable_accounts) > 1 and not getattr(args, "no_parallel_accounts", False)

    if collect_only:
        orders = C._selected_scene_orders(pid, args.scenes)
        todo = C._missing_scene_orders(pid, orders, "video")
        if todo:
            _try_collect(pid, todo, getattr(args, "account", None))
            C._sync_storage_to_project_folder(slug, pid)
        missing = C._missing_scene_orders(pid, orders, "video")
    elif step in ("image", "video") and batch_size > 0 and not multi_account_sharding:
        # Short browser sessions: each batch runs up to `parallel_window` scenes concurrently in one fresh Chrome session.
        effective_batch = max(batch_size, parallel_window)
        orders = C._selected_scene_orders(pid, args.scenes)
        healthy = True
        for i in range(0, len(orders), effective_batch):
            healthy = _run(orders[i:i + effective_batch], pw=parallel_window)
            C._sync_storage_to_project_folder(slug, pid)
            if not healthy:
                break  # expired login / busy account: the remaining batches would fail the same way
        # Flow sometimes silently drops a render: retry any remaining missing scenes (at most `max_retries` rounds).
        for _round in range(max_retries if healthy else 0):
            still_missing = C._missing_scene_orders(pid, orders, step)
            if not still_missing:
                break
            if step == "video":
                _try_collect(pid, still_missing, getattr(args, "account", None))
                still_missing = C._missing_scene_orders(pid, orders, step)
                if not still_missing:
                    break
            healthy = _run(still_missing, pw=min(parallel_window, len(still_missing)))
            if not healthy:
                break
        C._sync_storage_to_project_folder(slug, pid)
        missing = C._missing_scene_orders(pid, orders, step)
    elif step in ("image", "video") and multi_account_sharding:
        # Multi-account sharding: split all target scenes across all idle Flow accounts concurrently!
        orders = C._selected_scene_orders(pid, args.scenes)
        healthy = _run(orders, pw=parallel_window)
        C._sync_storage_to_project_folder(slug, pid)
        for _round in range(max_retries if healthy else 0):
            still_missing = C._missing_scene_orders(pid, orders, step)
            if not still_missing:
                break
            if step == "video":
                _try_collect(pid, still_missing, None)
                still_missing = C._missing_scene_orders(pid, orders, step)
                if not still_missing:
                    break
            healthy = _run(still_missing, pw=min(parallel_window, len(still_missing)))
            C._sync_storage_to_project_folder(slug, pid)
            if not healthy:
                break
        missing = C._missing_scene_orders(pid, orders, step)
    else:
        _run(None, pw=parallel_window)
        C._sync_storage_to_project_folder(slug, pid)

    media_issues: list = []
    if step != "voice":
        try:
            kinds = {"image": ("image",), "video": ("video",)}.get(step, ("image", "video"))
            media_issues = scene_media.audit_project(pid, C._selected_scene_orders(pid, args.scenes), kinds)
        except Exception as exc:  # the audit is a safety net, never a reason to crash a finished run
            media_issues = [{"scene": 0, "code": "audit_failed", "severity": "warning", "detail": str(exc), "kind": ""}]
    bad_scenes = sorted({int(i["scene"]) for i in media_issues if i.get("severity") == "error" and int(i["scene"]) > 0})

    ok = not missing and not worker_errors and not bad_scenes
    C.emit_output(
        {
            "ok": ok,
            "command": "gen",
            "summary": (
                f"Đã thực thi xong bước `{args.step}` cho dự án `projects/{slug}/`"
                if ok
                else (
                    f"Worker Google Flow dừng vì lỗi: {worker_errors[-1]}"
                    if worker_errors
                    else (
                        f"Kiểm tra tự động phát hiện cảnh {bad_scenes} có ảnh/clip hỏng hoặc bị gán nhầm (xem `media_issues`). "
                        f"Xoá rồi tạo lại: `vf images-clear {slug} --scenes {','.join(map(str, bad_scenes))}` và `vf gen {slug} --step images --force-images --scenes ...`, hoặc `vf retry`."
                        if bad_scenes and not missing
                        else f"Chưa tạo được cảnh {missing} sau khi đã tự thử lại. Nếu vẫn lỗi, hãy đơn giản hoá "
                         f"`video_prompt` của cảnh đó (Flow có thể âm thầm lọc prompt) rồi chạy "
                         f"`python vf.py retry {slug} --scenes {','.join(map(str, missing))} --video-prompt \"...\"`."
                    )
                )
            ),
            "missing_scenes": missing,
            "media_issues": media_issues,
            "suspect_scenes": bad_scenes,
            "worker_errors": worker_errors,
            "state_json": str(C.get_project_dir(slug) / "03_assets" / "state.json"),
        },
        as_json=args.json,
    )
    return 0 if ok else 2


def cmd_generate(args: argparse.Namespace) -> None:
    C.load_dotenv_file()
    C.init_db()

    conn = C.get_db()
    if args.project_id > 0:
        proj = conn.execute("SELECT * FROM projects WHERE id = ?", (args.project_id,)).fetchone()
    else:
        proj = conn.execute("SELECT * FROM projects ORDER BY id DESC LIMIT 1").fetchone()

    if not proj:
        conn.close()
        print("❌ Không tìm thấy dự án nào trong flow_studio.db")
        sys.exit(1)

    pid = proj["id"]
    scenes = conn.execute("SELECT id, scene_order FROM scenes WHERE project_id = ? ORDER BY scene_order ASC", (pid,)).fetchall()
    conn.close()

    if args.scenes:
        wanted_orders = {int(x.strip()) for x in args.scenes.split(",") if x.strip().isdigit()}
        scene_ids = [s["id"] for s in scenes if s["scene_order"] in wanted_orders]
    else:
        scene_ids = [s["id"] for s in scenes]

    account_id = getattr(args, "account_id", None)
    parallel_window = int(getattr(args, "parallel_window", 0) or defaults.get("parallel_window"))
    parallel_accounts = bool(getattr(args, "parallel_accounts", True))
    force_images = bool(getattr(args, "force_images", False))
    step = (args.step or "all").lower()
    print(
        f"🚀 [STAGE 3] Bắt đầu tạo Media cho Dự án #{pid}: {proj['title']} "
        f"(Chế độ: {step.upper()}, {len(scene_ids)} cảnh, Song song: {parallel_window} cảnh/đợt)"
    )

    if step == "image":
        C.run_project_scenes_worker(
            user_id=1, project_id=pid, scene_ids=scene_ids, gen_mode="image",
            use_first_frame=True, account_id=account_id,
            parallel_window=parallel_window, parallel_accounts=parallel_accounts,
            force_images=force_images,
        )
    elif step == "video":
        C.run_project_scenes_worker(
            user_id=1, project_id=pid, scene_ids=scene_ids, gen_mode="video",
            use_first_frame=True, account_id=account_id,
            parallel_window=parallel_window, parallel_accounts=parallel_accounts,
            force_images=force_images,
        )
    elif step in ("image-and-video", "both"):
        C.run_project_scenes_worker(
            user_id=1, project_id=pid, scene_ids=scene_ids, gen_mode="both",
            use_first_frame=True, account_id=account_id,
            parallel_window=parallel_window, parallel_accounts=parallel_accounts,
            force_images=force_images,
        )
    elif step == "voice":
        C.run_elevenlabs_voice_worker(user_id=1, project_id=pid)
    elif step == "all":
        # Sequential pipeline: 1. Image / Video on Google Flow -> 2. Expressive Voiceover on ElevenLabs v3
        gen_m = "both" if args.with_first_frame_images else "video"
        C.run_project_scenes_worker(
            user_id=1, project_id=pid, scene_ids=scene_ids, gen_mode=gen_m,
            use_first_frame=True, account_id=account_id,
            parallel_window=parallel_window, parallel_accounts=parallel_accounts,
            force_images=force_images,
        )
        C.run_elevenlabs_voice_worker(user_id=1, project_id=pid)
