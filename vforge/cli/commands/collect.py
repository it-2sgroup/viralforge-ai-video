"""`flow-collect` (download clips Flow already rendered) and `images-clear` (forget bad scene images for good)."""
from __future__ import annotations

import argparse

from vforge.cli import common as C
from vforge.cli.commands.generate import _scene_ids_for
from vforge.core import scene_media


def _pid_or_fail(slug: str, as_json: bool, command: str) -> int:
    pid = C._ensure_synced_db_project(slug)
    if pid <= 0:
        C.emit_output({"ok": False, "command": command, "summary": f"Chưa có `plan.json` hợp lệ cho dự án `{slug}` (chạy `vf plan-validate {slug}`)."}, as_json=as_json)
    return pid


def cmd_flow_collect(args: argparse.Namespace) -> int:
    """Download clips that are already rendered on Google Flow for scenes without a clip. Nothing is submitted, so it
    costs no credit; use it when `gen` timed out but the clip is on Flow (or after an interrupted run)."""
    C.load_dotenv_file()
    C.init_db()
    slug = C.normalize_slug(args.slug)
    pid = _pid_or_fail(slug, args.json, "flow-collect")
    if pid <= 0:
        return C.EXIT_INPUT
    orders = C._selected_scene_orders(pid, args.scenes)
    todo = orders if args.all else C._missing_scene_orders(pid, orders, "video")
    if not todo:
        C.emit_output({"ok": True, "command": "flow-collect", "summary": "Mọi cảnh được chọn đã có clip; không cần thu lại.", "collected_scenes": [], "missing_scenes": []}, as_json=args.json)
        return 0
    before = set(C._missing_scene_orders(pid, orders, "video"))
    C.run_collect_worker(user_id=1, project_id=pid, scene_ids=_scene_ids_for(pid, todo), account_id=getattr(args, "account", None), only_missing=not args.all)
    C._sync_storage_to_project_folder(slug, pid)
    missing = C._missing_scene_orders(pid, orders, "video")
    collected = sorted(before - set(missing))
    issues = scene_media.audit_project(pid, collected, ("video",)) if collected else []
    bad = sorted({int(i["scene"]) for i in issues if i.get("severity") == "error"})
    ok = not missing and not bad
    C.emit_output(
        {
            "ok": ok,
            "command": "flow-collect",
            "summary": (
                f"Đã thu lại clip cho cảnh {collected}." if ok and collected
                else f"Thu lại được cảnh {collected}; còn thiếu {missing} (Flow chưa render xong hoặc không khớp chắc chắn). Chờ rồi chạy lại `vf flow-collect {slug}`, hoặc `vf retry {slug} --scenes {','.join(map(str, missing))}`."
                if missing else f"Thu lại được cảnh {collected} nhưng kiểm tra tự động báo lỗi ở cảnh {bad} (xem `media_issues`)."
            ),
            "collected_scenes": collected,
            "missing_scenes": missing,
            "media_issues": issues,
        },
        as_json=args.json,
    )
    return 0 if ok else C.EXIT_RUNTIME


def cmd_images_clear(args: argparse.Namespace) -> int:
    """Forget and delete the AI images of scenes everywhere a copy lives (DB, storage, PNG cache, project folder), so that
    `gen --step images` / `retry` can never restore the old picture."""
    C.load_dotenv_file()
    C.init_db()
    slug = C.normalize_slug(args.slug)
    pid = _pid_or_fail(slug, args.json, "images-clear")
    if pid <= 0:
        return C.EXIT_INPUT
    if not (args.scenes or args.all):
        raise C.InputError("Chỉ định cảnh cần xoá ảnh: `--scenes 1,3` (hoặc `--all` cho mọi cảnh).")
    orders = C._selected_scene_orders(pid, "" if args.all else args.scenes)
    if not orders:
        raise C.InputError(f"Không tìm thấy cảnh nào khớp `--scenes {args.scenes}` trong `{slug}`.")
    result = scene_media.clear_scene_images(pid, C.get_project_dir(slug), orders, include_clips=args.include_clips)
    C._sync_storage_to_project_folder(slug, pid)
    C.emit_output(
        {
            "ok": True,
            "command": "images-clear",
            "summary": f"Đã xoá ảnh của cảnh {result['cleared_scenes']}" + (" và cả clip" if args.include_clips else "") + f". Tạo lại: `vf gen {slug} --step images --scenes {','.join(map(str, result['cleared_scenes']))}`.",
            "cleared_scenes": result["cleared_scenes"],
            "removed_files": len(result["removed_files"]),
        },
        as_json=args.json,
    )
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    """Copy every saved picture / clip / master of a video from the Studio storage to `projects/<slug>/` right now. The
    renderer already does this scene by scene as each file is saved; use this after an interrupted run or a manual change."""
    from vforge.core import livesync

    C.load_dotenv_file()
    C.init_db()
    slug = C.normalize_slug(args.slug)
    pid = _pid_or_fail(slug, args.json, "sync")
    if pid <= 0:
        return C.EXIT_INPUT
    conn = C.get_db()
    try:
        scenes = [(int(r["id"]), int(r["scene_order"])) for r in conn.execute("SELECT id, scene_order FROM scenes WHERE project_id = ? ORDER BY scene_order", (pid,)).fetchall()]
    finally:
        conn.close()
    copied = {od: livesync.mirror_scene_asset(pid, sid, "all")["copied"] for sid, od in scenes}
    C._sync_storage_to_project_folder(slug, pid)  # master video, voice, edit pack
    total = sum(len(v) for v in copied.values())
    C.emit_output(
        {"ok": True, "command": "sync", "summary": f"Đã đồng bộ {total} tệp của {len(scenes)} cảnh sang `projects/{slug}/`.", "copied": {f"{k:02d}": v for k, v in copied.items() if v}},
        as_json=args.json,
    )
    return 0
