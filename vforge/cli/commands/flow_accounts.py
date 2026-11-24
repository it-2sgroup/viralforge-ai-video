"""`flow-accounts`: list / add Google Flow accounts."""
from __future__ import annotations

import argparse
import time

from vforge.cli import common as C


def cmd_flow_accounts(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    conn = C.get_db()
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
