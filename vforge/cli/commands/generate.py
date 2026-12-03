"""`gen` and the lower-level `generate`."""
from __future__ import annotations

import argparse
import sys

from vforge.config import defaults
from vforge.cli import common as C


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

    if step in ("image", "video") and batch_size > 0 and not multi_account_sharding:
        # Short browser sessions: each batch runs up to `parallel_window` scenes concurrently in one fresh Chrome session.
        effective_batch = max(batch_size, parallel_window)
        orders = C._selected_scene_orders(pid, args.scenes)
        healthy = True
        for i in range(0, len(orders), effective_batch):
            healthy = _run(orders[i:i + effective_batch], pw=parallel_window)
            C._sync_storage_to_project_folder(slug, pid)
            if not healthy:
                break  # expired login / busy account: the remaining batches would fail the same way
        # Flow sometimes silently drops a render: retry any remaining missing scenes in a wave.
        if healthy:
            still_missing = C._missing_scene_orders(pid, orders, step)
            if still_missing:
                _run(still_missing, pw=min(parallel_window, len(still_missing)))
        C._sync_storage_to_project_folder(slug, pid)
        missing = C._missing_scene_orders(pid, orders, step)
    elif step in ("image", "video") and multi_account_sharding:
        # Multi-account sharding: split all target scenes across all idle Flow accounts concurrently!
        orders = C._selected_scene_orders(pid, args.scenes)
        healthy = _run(orders, pw=parallel_window)
        C._sync_storage_to_project_folder(slug, pid)
        if healthy:
            still_missing = C._missing_scene_orders(pid, orders, step)
            if still_missing:
                _run(still_missing, pw=min(parallel_window, len(still_missing)))
                C._sync_storage_to_project_folder(slug, pid)
        missing = C._missing_scene_orders(pid, orders, step)
    else:
        _run(None, pw=parallel_window)
        C._sync_storage_to_project_folder(slug, pid)

    ok = not missing and not worker_errors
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
                    else f"Chưa tạo được cảnh {missing} sau khi đã tự thử lại. Nếu vẫn lỗi, hãy đơn giản hoá "
                         f"`video_prompt` của cảnh đó (Flow có thể âm thầm lọc prompt) rồi chạy "
                         f"`python vf.py retry {slug} --scenes {','.join(map(str, missing))} --video-prompt \"...\"`."
                )
            ),
            "missing_scenes": missing,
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
        )
    elif step == "video":
        C.run_project_scenes_worker(
            user_id=1, project_id=pid, scene_ids=scene_ids, gen_mode="video",
            use_first_frame=True, account_id=account_id,
            parallel_window=parallel_window, parallel_accounts=parallel_accounts,
        )
    elif step in ("image-and-video", "both"):
        C.run_project_scenes_worker(
            user_id=1, project_id=pid, scene_ids=scene_ids, gen_mode="both",
            use_first_frame=True, account_id=account_id,
            parallel_window=parallel_window, parallel_accounts=parallel_accounts,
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
        )
        C.run_elevenlabs_voice_worker(user_id=1, project_id=pid)
