"""Persistent Chrome profile, cookie rotation and the keep-alive daemon."""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Dict
from typing import List
from typing import Optional

from vforge.flow.common import parse_cookies_any_format
from vforge.core import database as core_db
from vforge.flow import accounts as flow_accounts
from vforge.flow import lock as flow_lock


_COOKIE_ROTATION_STATE: Dict[str, object] = {
    "daemon_started": False,
    "interval_sec": 1500,
    "last_check_ts": 0.0,
    "last_check_iso": "",
    "last_status": "idle",
    "last_message": "Chưa chạy chu kỳ xoay vòng nào.",
    "cookie_count": 0,
    "psidts_rotated": False,
}


def get_cookie_rotation_state() -> dict:
    return dict(_COOKIE_ROTATION_STATE)


def _cleanup_stale_profile_processes(profile_dir: Optional[Path] = None) -> None:
    """Wait briefly if another process is finishing with the profile directory."""
    lockfile = (profile_dir or flow_accounts.CHROME_PROFILE_DIR) / "lockfile"
    t0 = time.time()
    while lockfile.exists() and time.time() - t0 < 12:
        try:
            lockfile.unlink()
            break
        except PermissionError:
            time.sleep(1.0)
        except Exception:
            break


def open_persistent_flow_context(
    playwright_inst,
    headless: bool,
    pw_cookies: Optional[List[dict]] = None,
    cookies_updated_at: float = 0.0,
    profile_dir: Optional[Path] = None,
):
    """Launch a persistent Chrome profile (default `studio_storage/chrome_flow_profile`, or the account's own
    `profile_dir`) so Google's Device Bound Session Credentials (IndexedDB, LocalStorage, long-lived
    SID/1PSID tokens) are preserved across runs and automatically rotate `__Secure-1PSIDTS`."""
    pdir = Path(profile_dir) if profile_dir else flow_accounts.CHROME_PROFILE_DIR
    pdir.mkdir(parents=True, exist_ok=True)
    _cleanup_stale_profile_processes(pdir)

    launch_args = [
        "--disable-blink-features=AutomationControlled",
        "--mute-audio",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    try:
        context = playwright_inst.chromium.launch_persistent_context(
            user_data_dir=str(pdir),
            channel="chrome",
            headless=headless,
            viewport={"width": 1440, "height": 900},
            accept_downloads=True,
            args=launch_args,
        )
    except Exception as exc:
        if "ProcessSingleton" in str(exc) or "lock file" in str(exc).lower():
            raise
        context = playwright_inst.chromium.launch_persistent_context(
            user_data_dir=str(pdir),
            channel="msedge",
            headless=headless,
            viewport={"width": 1440, "height": 900},
            accept_downloads=True,
            args=launch_args,
        )

    seed_marker = pdir / ".last_cookie_seed_ts"
    last_seed_ts = 0.0
    if seed_marker.exists():
        try:
            last_seed_ts = float(seed_marker.read_text(encoding="utf-8").strip() or "0")
        except Exception:
            last_seed_ts = 0.0

    # Only clear & inject cookies when new cookies were pasted/updated externally
    if pw_cookies and (cookies_updated_at <= 0 or cookies_updated_at > last_seed_ts + 0.5):
        try:
            context.clear_cookies()
        except Exception:
            pass
        try:
            context.add_cookies(pw_cookies)
            seed_marker.write_text(str(max(time.time(), cookies_updated_at)), encoding="utf-8")
        except Exception:
            pass

    page = context.pages[0] if len(context.pages) > 0 else context.new_page()
    return context, page


def persist_rotated_cookies(context, acc_id: Optional[int] = None) -> int:
    """Extract freshly rotated Google cookies (including new `__Secure-1PSIDTS` / `__Secure-3PSIDTS`)
    from the persistent Chrome context and save them back to that account's row in `flow_studio.db`
    (and to `flow_cookies.txt`, but only for the default account: it is a single-account paste file)."""
    try:
        fresh_cookies = context.cookies(["https://flow.google.com", "https://accounts.google.com", "https://www.google.com"])
        if not fresh_cookies or len(fresh_cookies) < 8:
            fresh_cookies = context.cookies()
        if not fresh_cookies or len(fresh_cookies) < 8:
            return 0

        raw_fresh = json.dumps(fresh_cookies, ensure_ascii=False, indent=2)
        now = time.time()
        conn = core_db.get_db()
        try:
            row = conn.execute("SELECT * FROM flow_accounts WHERE id = ?", (acc_id,)).fetchone() if acc_id else None
            acc = dict(row) if row else None
            default_id = conn.execute("SELECT MIN(id) FROM flow_accounts").fetchone()[0]
            target_id = acc["id"] if acc else default_id

            if target_id is not None and target_id == default_id:
                (core_db.PROJECT_ROOT / "flow_cookies.txt").write_text(raw_fresh + "\n", encoding="utf-8")
            try:
                pdir = flow_accounts.profile_dir_for(acc)
                pdir.mkdir(parents=True, exist_ok=True)
                (pdir / ".last_cookie_seed_ts").write_text(str(now + 1.0), encoding="utf-8")
            except Exception:
                pass

            if target_id is not None:
                conn.execute(
                    "UPDATE flow_accounts SET cookies_raw = ?, cookie_count = ?, status = 'active', updated_at = ? WHERE id = ?",
                    (raw_fresh, len(fresh_cookies), now, target_id),
                )
                conn.commit()
        finally:
            conn.close()
        return len(fresh_cookies)
    except Exception:
        return 0


def refresh_flow_cookie_session_once(
    user_id: int = 1, interactive_login: bool = False, wait_login_sec: int = 240, account_id: Optional[int] = None
) -> dict:
    """Open Google Flow with an account's Persistent Chrome Profile to either:
    - Headlessly ping & rotate `__Secure-1PSIDTS` every 25 minutes (`interactive_login=False`), or
    - Open a visible Chrome window (`interactive_login=True`) so the user can log in once permanently.

    Never touches a profile while another process/thread is rendering with it: the background
    rotation is skipped, and an interactive login reports that the browser is busy."""
    try:
        return _refresh_flow_cookie_session_impl(user_id, interactive_login, wait_login_sec, account_id)
    except flow_lock.FlowBrowserBusy as busy:
        if interactive_login:
            return {"ok": False, "alive": False, "error": str(busy)}
        return {"ok": True, "skipped": True, "reason": f"{busy} Bỏ qua lượt xoay vòng cookie này."}


def _refresh_flow_cookie_session_impl(
    user_id: int, interactive_login: bool, wait_login_sec: int, account_id: Optional[int] = None
) -> dict:
    from playwright.sync_api import sync_playwright

    acc = flow_accounts.get_active_flow_account_for_user(user_id, account_id)
    if account_id and not acc:
        return {"ok": False, "alive": False, "error": f"Không tìm thấy tài khoản Google Flow #{account_id}."}
    key = flow_accounts.account_key(acc)
    pdir = flow_accounts.profile_dir_for(acc)

    if not interactive_login and flow_lock.flow_browser_busy(key):
        return {
            "ok": True,
            "skipped": True,
            "reason": "Trình duyệt Google Flow đang bận render video nên tự động xoay vòng trong phiên render.",
        }

    pw_cookies: List[dict] = []
    if acc and acc.get("cookies_raw"):
        _, pw_cookies = parse_cookies_any_format(acc["cookies_raw"])

    flow_url = flow_accounts.flow_url_for(acc)

    with flow_lock.FlowBrowserLock("flow-login" if interactive_login else "cookie-rotation", timeout=60 if interactive_login else 0, key=key):
        try:
            with sync_playwright() as p:
                headless = False if interactive_login else True
                cookies_ts = float(acc.get("updated_at") or 0.0) if acc else 0.0
                context, page = open_persistent_flow_context(
                    p, headless=headless, pw_cookies=pw_cookies, cookies_updated_at=cookies_ts, profile_dir=pdir
                )
                try:
                    page.goto(flow_url, wait_until="domcontentloaded", timeout=60000)
                except Exception:
                    pass
                page.wait_for_timeout(6000)

                if interactive_login:
                    t0 = time.time()
                    while time.time() - t0 < wait_login_sec:
                        cur_u = page.url
                        if "flow.google.com" in cur_u and "/about" not in cur_u and "accounts.google.com" not in cur_u:
                            # Wait 4 extra seconds for Google Flow cookies & IndexedDB to settle
                            page.wait_for_timeout(4000)
                            break
                        page.wait_for_timeout(2000)

                cur_url = page.url
                title = ""
                try:
                    title = page.title()
                except Exception:
                    pass
                alive = ("flow.google.com" in cur_url and "/about" not in cur_url and "accounts.google.com" not in cur_url)

                saved_count = 0
                has_psidts = False
                if alive:
                    saved_count = persist_rotated_cookies(context, acc["id"] if acc else None)
                    try:
                        cks = context.cookies()
                        has_psidts = any("PSIDTS" in (c.get("name") or "") for c in cks)
                    except Exception:
                        pass

                context.close()

            now = time.time()
            iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            state = {
                "last_check_ts": now,
                "last_check_iso": iso,
                "last_status": "alive" if alive else "expired",
                "last_message": (
                    f"Đã xoay vòng & lưu {saved_count} cookie mới lúc {iso}"
                    if alive
                    else f"Phiên chưa đăng nhập hoặc đã hết hạn ({cur_url[:80]})"
                ),
                "cookie_count": saved_count,
                "psidts_rotated": has_psidts,
            }
            _COOKIE_ROTATION_STATE.update(state)
            _COOKIE_ROTATION_STATE.setdefault("per_account", {})[key] = state  # type: ignore[union-attr]
            return {
                "ok": alive,
                "alive": alive,
                "account_id": acc["id"] if acc else None,
                "cookie_count": saved_count,
                "psidts_rotated": has_psidts,
                "landed_url": cur_url,
                "title": title,
                "checked_at": iso,
                "chrome_profile_dir": str(pdir),
            }
        except Exception as e:
            iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _COOKIE_ROTATION_STATE.update(
                {
                    "last_check_ts": time.time(),
                    "last_check_iso": iso,
                    "last_status": "error",
                    "last_message": f"Lỗi xoay vòng cookie: {e}",
                }
            )
            return {"ok": False, "alive": False, "error": str(e), "checked_at": iso}


def start_cookie_keepalive_daemon(interval_sec: int = 1500) -> None:
    """Start a background daemon thread that wakes up every 25 minutes (1500s), visits `flow.google.com`
    with EACH usable account's own persistent Chrome profile (skipping accounts that are rendering),
    rotates `__Secure-1PSIDTS`, and saves fresh cookies to `flow_studio.db` (+ `flow_cookies.txt` for account #1)."""
    if _COOKIE_ROTATION_STATE.get("daemon_started"):
        return
    _COOKIE_ROTATION_STATE["daemon_started"] = True
    _COOKIE_ROTATION_STATE["interval_sec"] = interval_sec

    def _loop() -> None:
        # Initial check 15 seconds after server startup
        time.sleep(15)
        while True:
            try:
                account_ids = flow_accounts.list_flow_account_ids() or [None]
            except Exception:
                account_ids = [None]
            for acc_id in account_ids:
                try:
                    res = refresh_flow_cookie_session_once(user_id=1, interactive_login=False, account_id=acc_id)
                    if not res.get("skipped"):
                        status_icon = "✅" if res.get("alive") else "⚠️"
                        print(
                            f"[Flow Cookie Keep-Alive] {status_icon} {res.get('checked_at', '')} | "
                            f"account={acc_id or 'default'} | alive={res.get('alive')} | "
                            f"cookies={res.get('cookie_count', 0)} | PSIDTS={res.get('psidts_rotated', False)}"
                        )
                except Exception as exc:
                    print(f"[Flow Cookie Keep-Alive] ⚠️ Error (account={acc_id or 'default'}): {exc}")
            time.sleep(max(300, interval_sec))

    t = threading.Thread(target=_loop, name="FlowCookieKeepAliveDaemon", daemon=True)
    t.start()
