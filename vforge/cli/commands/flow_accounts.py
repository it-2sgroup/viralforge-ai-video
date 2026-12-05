"""`flow-accounts`: list / add / disable / enable / remove Google Flow accounts."""
from __future__ import annotations

import argparse
import shutil
import time

from vforge.cli import common as C


def _row(conn, account_id):
    r = conn.execute("SELECT * FROM flow_accounts WHERE id = ?", (int(account_id),)).fetchone()
    return dict(r) if r else None


def _manage(args: argparse.Namespace, conn) -> int:
    """disable | enable | remove <id>: what used to need hand-editing of the database."""
    action = args.action
    account_id = getattr(args, "account_id", None)
    if not account_id:
        conn.close()
        raise C.InputError(f"`flow-accounts {action}` cần số tài khoản: `vf flow-accounts {action} <id>` (xem `vf flow-accounts list`).")
    acc = _row(conn, account_id)
    if acc is None:
        conn.close()
        raise C.InputError(f"Không có tài khoản Flow #{account_id}.")
    if C.flow_browser_busy(str(acc["id"])):
        conn.close()
        raise C.InputError(f"Tài khoản Flow #{acc['id']} đang render hoặc xoay cookie; thử lại sau khi nó rảnh.")
    default_id = conn.execute("SELECT MIN(id) FROM flow_accounts").fetchone()[0]
    note = ""
    if action == "disable":
        conn.execute("UPDATE flow_accounts SET status = 'disabled', updated_at = ? WHERE id = ?", (time.time(), acc["id"]))
        summary = f"Đã tắt tài khoản Flow #{acc['id']} ({acc['label']}): `gen`, `batch`, `retry` sẽ không dùng nó nữa. Bật lại bằng `vf flow-accounts enable {acc['id']}`."
    elif action == "enable":
        status = "active" if int(acc["cookie_count"] or 0) > 0 else "empty"
        conn.execute("UPDATE flow_accounts SET status = ?, updated_at = ? WHERE id = ?", (status, time.time(), acc["id"]))
        summary = f"Đã bật lại tài khoản Flow #{acc['id']} ({acc['label']}), trạng thái `{status}`."
    else:  # remove
        if not getattr(args, "yes", False):
            conn.close()
            raise C.InputError(f"Xoá tài khoản Flow #{acc['id']} ({acc['label']}) là không hoàn tác được; thêm `--yes` để xác nhận (hoặc dùng `disable` để chỉ tắt).")
        bound = conn.execute("DELETE FROM campaign_flow_projects WHERE account_id = ?", (acc["id"],)).rowcount
        conn.execute("DELETE FROM flow_accounts WHERE id = ?", (acc["id"],))
        profile = C.profile_dir_for(acc)
        if getattr(args, "delete_profile", False) and profile.exists():
            shutil.rmtree(profile, ignore_errors=True)
            note = f"Đã xoá hồ sơ Chrome `{profile}`."
        else:
            note = f"Hồ sơ Chrome `{profile}` được giữ lại (thêm `--delete-profile` để xoá)."
        if acc["id"] == default_id:
            note += " Đây là tài khoản mặc định: tài khoản có id nhỏ nhất còn lại sẽ thành mặc định và nhận `flow_cookies.txt`."
        summary = f"Đã xoá tài khoản Flow #{acc['id']} ({acc['label']}) và {bound} liên kết dự án Flow của chiến dịch."
    conn.commit()
    conn.close()
    C.emit_output({"ok": True, "command": "flow-accounts", "summary": summary, "account_id": acc["id"], "note": note}, as_json=args.json)
    return 0


def cmd_flow_accounts(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    conn = C.get_db()
    if args.action in ("disable", "enable", "remove"):
        return _manage(args, conn)
    if args.action == "add":
        label = args.label.strip() or "Google Flow ULTRA (tài khoản mới)"
        cur = conn.execute(
            """INSERT INTO flow_accounts
               (owner_user_id, label, project_url, cookies_raw, cookie_count, is_shared, headless, status, updated_at)
               VALUES (1, ?, ?, '', 0, 1, ?, 'empty', ?)""",
            (label, args.project_url.strip() or "https://flow.google.com", 0 if args.visible else 1, time.time()),
        )
        conn.commit()
        new_id = cur.lastrowid
        acc = dict(conn.execute("SELECT * FROM flow_accounts WHERE id = ?", (new_id,)).fetchone())
        conn.close()
        C.emit_output(
            {
                "ok": True,
                "command": "flow-accounts",
                "summary": f"Đã tạo tài khoản Flow #{new_id}. Chạy `python vf.py flow-login --account {new_id}` để đăng nhập 1 lần trong Chrome riêng của tài khoản này.",
                "account_id": new_id,
                "chrome_profile_dir": str(C.profile_dir_for(acc)),
            },
            as_json=args.json,
        )
        return 0

    rows = [dict(r) for r in conn.execute("SELECT * FROM flow_accounts ORDER BY id ASC").fetchall()]
    conn.close()
    accounts = [
        {
            "id": r["id"],
            "label": r["label"],
            "status": r["status"],
            "cookie_count": r["cookie_count"],
            "headless": bool(r["headless"]),
            "chrome_profile_dir": str(C.profile_dir_for(r)),
            "busy": C.flow_browser_busy(str(r["id"])),
        }
        for r in rows
    ]
    C.emit_output({"ok": True, "command": "flow-accounts", "summary": f"{len(accounts)} tài khoản Google Flow.", "accounts": accounts}, as_json=args.json)
    return 0
