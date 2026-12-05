"""Google Flow accounts: which account/profile/URL to use and cookie syncing from the paste file."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List
from typing import Optional

from vforge.flow.common import FLOW_BASE_URL
from vforge.flow.common import parse_cookies_any_format
from vforge.core import database as core_db
from vforge.core import paths
from vforge.flow import lock as flow_lock


CHROME_PROFILE_DIR = core_db.MEDIA_STORAGE_DIR / "chrome_flow_profile"


def account_key(acc: Optional[dict]) -> str:
    """Stable key (lock + tracker + profile) of a flow account; the default account when unknown."""
    return str(int(acc["id"])) if acc and acc.get("id") else flow_lock.DEFAULT_ACCOUNT_KEY


def profile_dir_for(acc: Optional[dict]) -> Path:
    """Persistent Chrome profile of an account. Account #1 keeps the historical `chrome_flow_profile` folder
    so existing logins survive; every other account gets `chrome_flow_profile_<id>` unless `profile_dir` is set."""
    if not acc:
        return CHROME_PROFILE_DIR
    custom = (acc.get("profile_dir") or "").strip()
    if custom:
        # A custom profile folder must stay inside the workspace (never in the Core, never anywhere else).
        safe = paths.safe_join(core_db.MEDIA_STORAGE_DIR, custom)
        if safe is None:
            raise ValueError(f"profile_dir `{custom}` của tài khoản Flow #{acc.get('id')} phải là đường dẫn tương đối trong studio_storage/.")
        return safe
    if int(acc.get("id") or 1) == 1:
        return CHROME_PROFILE_DIR
    return core_db.MEDIA_STORAGE_DIR / f"chrome_flow_profile_{int(acc['id'])}"


def default_account_id() -> Optional[int]:
    """The legacy/default account = lowest id. Only this account is mirrored to the `flow_cookies.txt` paste file."""
    conn = core_db.get_db()
    try:
        row = conn.execute("SELECT MIN(id) FROM flow_accounts").fetchone()
        return int(row[0]) if row and row[0] is not None else None
    finally:
        conn.close()


def list_flow_account_ids(only_usable: bool = True) -> List[int]:
    """Ids of the accounts to keep alive / use for batch rendering (have cookies and are not disabled)."""
    conn = core_db.get_db()
    try:
        sql = "SELECT id FROM flow_accounts"
        if only_usable:
            sql += " WHERE cookie_count > 0 AND status != 'disabled'"
        return [int(r[0]) for r in conn.execute(sql + " ORDER BY id ASC").fetchall()]
    finally:
        conn.close()


def flow_url_for(acc: Optional[dict]) -> str:
    """Project URL to open for an account. The FLOW_PROJECT_URL env override belongs to the default account only."""
    url = ((acc or {}).get("project_url") or "").strip()
    if not acc or int(acc.get("id") or 0) == default_account_id():
        url = os.environ.get("FLOW_PROJECT_URL") or url
    url = url or FLOW_BASE_URL
    if "YOUR_PROJECT_ID" in url:
        return "https://flow.google.com/"
    # A dedicated Chrome profile holds ONE signed-in Google account: it is always index 0. A pasted `/u/3/` (the index in
    # the user's everyday browser) sent the login window to Google's account chooser every time.
    return re.sub(r"^(https://flow\.google\.com)/u/\d+/", r"\g<1>/u/0/", url)


def get_active_flow_account_for_user(user_id: int, account_id: Optional[int] = None) -> Optional[dict]:
    """Return the requested Google Flow account (`account_id`, must be the user's own or shared), otherwise the
    user's own account if configured, otherwise the shared Team ULTRA account (lowest id first, so the choice is
    stable). Only the DEFAULT account (lowest id) auto-syncs with `flow_cookies.txt`, which is a single-account
    paste file: syncing it into other accounts would overwrite their cookies."""
    conn = core_db.get_db()
    if account_id:
        # No cookie requirement: a freshly added account gets its cookies from an interactive login.
        row = conn.execute(
            "SELECT * FROM flow_accounts WHERE id = ? AND (owner_user_id = ? OR is_shared = 1) AND status != 'disabled'",
            (int(account_id), user_id),
        ).fetchone()
    else:
        row = conn.execute(
            """SELECT * FROM flow_accounts
               WHERE (owner_user_id = ? OR is_shared = 1) AND cookie_count > 0 AND status != 'disabled'
               ORDER BY (owner_user_id = ?) DESC, id ASC LIMIT 1""",
            (user_id, user_id),
        ).fetchone()
    acc = dict(row) if row else None
    default_row = conn.execute("SELECT MIN(id) FROM flow_accounts").fetchone()
    default_id = default_row[0] if default_row else None

    cookie_txt = core_db.PROJECT_ROOT / "flow_cookies.txt"
    if acc and acc["id"] == default_id and cookie_txt.exists():
        try:
            txt_mtime = cookie_txt.stat().st_mtime
            txt_raw = cookie_txt.read_text(encoding="utf-8", errors="ignore").strip()
            if txt_raw and (txt_mtime > float(acc.get("updated_at") or 0) + 1.0 or txt_raw != (acc.get("cookies_raw") or "").strip()):
                _, pw = parse_cookies_any_format(txt_raw)
                if len(pw) > 0:
                    conn.execute(
                        "UPDATE flow_accounts SET cookies_raw = ?, cookie_count = ?, updated_at = ? WHERE id = ?",
                        (txt_raw, len(pw), txt_mtime, acc["id"]),
                    )
                    conn.commit()
                    acc["cookies_raw"] = txt_raw
                    acc["cookie_count"] = len(pw)
                    acc["updated_at"] = txt_mtime
        except Exception:
            pass
    conn.close()
    return acc
