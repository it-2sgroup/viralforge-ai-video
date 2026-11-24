"""`workspace` (init/doctor/migrate) and `flow-cleanup`."""
from __future__ import annotations

import argparse

from vforge.cli import common as C


def cmd_workspace(args: argparse.Namespace) -> int:
    from vforge.core import workspace as ws

    as_json = getattr(args, "json", False)
    if args.ws_cmd == "init":
        info = ws.init_workspace(args.path, set_default=args.set_default, with_example=args.with_example)
        C.emit_output({"ok": True, "command": "workspace init", "summary": f"Đã khởi tạo workspace tại `{info['workspace']}`", **info}, as_json=as_json)
        return C.EXIT_OK
    if args.ws_cmd == "doctor":
        info = ws.doctor()
        code = info.pop("exit_code")
        C.emit_output({"command": "workspace doctor", "summary": "Workspace hợp lệ." if info["ok"] else "Workspace có vấn đề cần xử lý.", **info}, as_json=as_json)
        return code
    if args.ws_cmd == "migrate":
        dest = args.to or str(C.vf_paths.data_root())
        info = ws.migrate(args.src, dest, dry_run=args.dry_run, merge=args.merge,
                          include_chrome_profile=args.include_chrome_profile, sha256=args.sha256)
        ok = bool(info.get("ok"))
        verb = "(dry-run) sẽ sao chép" if args.dry_run else "đã sao chép"
        C.emit_output(
            {"command": "workspace migrate", "summary": f"Migrate {verb} {info['totals']['files']} file ({info['totals']['bytes'] // (1024 * 1024)} MB) sang `{info['dest']}`.", **info},
            as_json=as_json,
        )
        return C.EXIT_OK if ok else C.EXIT_INPUT
    return C.EXIT_INPUT


def cmd_flow_cleanup(args: argparse.Namespace) -> int:
    """Backup what is on the Google Flow project, then DELETE everything there (irreversible)."""
    if not args.yes:
        C.emit_output(
            {
                "ok": False,
                "command": "flow-cleanup",
                "summary": "Lệnh này sao lưu media trên Google Flow rồi XOÁ TOÀN BỘ ảnh, video, tệp tải lên và thùng rác trên "
                           "flow.google.com (không hoàn tác). Chưa làm gì. Chạy lại với --yes nếu chắc chắn.",
            },
            as_json=args.json,
        )
        return C.EXIT_INPUT
    blocked = C.toolkit_guard(args, "flow-cleanup")
    if blocked is not None:
        return blocked
    C.init_db()
    from vforge.flow import cleanup_tool as flow_cleanup_tool

    flow_cleanup_tool.run()
    C.emit_output(
        {"ok": True, "command": "flow-cleanup", "summary": "Đã chạy xong tiến trình sao lưu và dọn Google Flow (xem log ở trên).",
         "backup_dir": str(flow_cleanup_tool.CLOUD_BACKUP_DIR)},
        as_json=args.json,
    )
    return C.EXIT_OK
