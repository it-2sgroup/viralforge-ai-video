"""Installation and workspace commands: `workspace` (init/doctor/upgrade/migrate), `new-workspace`, `verify`,
`check-clean`, `guard-hook`, `studio`; and `flow-cleanup`."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

from vforge.cli import common as C
from vforge.config import defaults
from vforge.core import integrity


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
    if args.ws_cmd == "upgrade":
        info = ws.upgrade_workspace(args.path)
        C.emit_output({"ok": True, "command": "workspace upgrade",
                       "summary": f"Đã làm mới {len(info['refreshed']) + len(info['created'])} tệp sinh từ template cho Core `{info['core']}`.", **info},
                      as_json=as_json)
        return C.EXIT_OK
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
    C.init_db()
    from vforge.flow import cleanup_tool as flow_cleanup_tool

    flow_cleanup_tool.run()
    C.emit_output(
        {"ok": True, "command": "flow-cleanup", "summary": "Đã chạy xong tiến trình sao lưu và dọn Google Flow (xem log ở trên).",
         "backup_dir": str(flow_cleanup_tool.CLOUD_BACKUP_DIR)},
        as_json=args.json,
    )
    return C.EXIT_OK


def cmd_new_workspace(args: argparse.Namespace) -> int:
    from vforge.core import workspace as ws

    info = ws.new_workspace(args.name, root=args.root, set_default=args.set_default, with_example=args.with_example)
    C.emit_output({"ok": True, "command": "new-workspace", "summary": f"Đã tạo workspace `{args.name}` tại `{info['workspace']}`", **info},
                  as_json=args.json)
    return C.EXIT_OK


def cmd_verify(args: argparse.Namespace) -> int:
    from vforge.core import workspace as ws

    info = ws.verify()
    code = info.pop("exit_code")
    C.emit_output({"command": "verify", "summary": "Cài đặt hợp lệ, sẵn sàng làm video." if info["ok"] else "Cài đặt chưa đạt, xem `problems`.", **info},
                  as_json=args.json)
    return code


def cmd_check_clean(args: argparse.Namespace) -> int:
    if args.seal:
        if not C.vf_paths.TOOLKIT_ROOT.joinpath(".git").exists():
            raise C.InputError("Chỉ setup mới niêm phong Core (cần một bản clone git).")
        info = integrity.seal()
        C.emit_output({"ok": True, "command": "check-clean", "summary": f"Đã niêm phong {info['sealed']} tệp của Core.", **info}, as_json=args.json)
        return C.EXIT_OK
    state = integrity.check()
    clean = state["clean"]
    if clean:
        summary = f"Core sạch ({state['mode']}): {state['core']}"
    elif clean is None:
        summary = state.get("problem") or "Không xác định được trạng thái Core."
    else:
        n = len(state["modified"]) + len(state["missing"]) + len(state["extra"])
        summary = f"Core KHÔNG sạch: {n} tệp bị sửa, mất hoặc thêm vào."
    C.emit_output({"ok": bool(clean), "command": "check-clean", "summary": summary, **state}, as_json=args.json)
    return C.EXIT_OK if clean else C.EXIT_INPUT


def cmd_guard_hook(args: argparse.Namespace) -> int:  # normally answered by vf.py before the package is imported
    from vforge.core import guard_hook

    return guard_hook.main(C.vf_paths.TOOLKIT_ROOT)


def cmd_studio(args: argparse.Namespace) -> int:
    root = C.vf_paths.require_workspace()
    env = {**os.environ, C.vf_paths.ENV_WORKSPACE: str(root)}
    host = args.host or defaults.get("studio_host")
    port = int(args.port or defaults.get("studio_port"))
    print(f"Web Studio: http://{host}:{port}  (workspace {root}; Ctrl+C để dừng)", flush=True)
    return subprocess.call([sys.executable, str(C.TOOLKIT_ROOT / "flow_web_studio.py"), "--host", host, "--port", str(port)],
                           env=env, cwd=str(root))
