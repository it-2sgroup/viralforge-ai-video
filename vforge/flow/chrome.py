"""Persistent Chrome profile, cookie rotation and the keep-alive daemon."""
from __future__ import annotations

import json
import re
import os
import platform
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Dict
from typing import List
from typing import Optional

from vforge.core import browsers
from vforge.flow.common import parse_cookies_any_format
from vforge.core import database as core_db
from vforge.flow import accounts as flow_accounts
from vforge.flow import lock as flow_lock


_COOKIE_ROTATION_STATE: Dict[str, object] = {
    "daemon_started": False,
    "interval_sec": 900,
    "last_check_ts": 0.0,
    "last_check_iso": "",
    "last_status": "idle",
    "last_message": "Chưa chạy chu kỳ xoay vòng nào.",
    "cookie_count": 0,
    "psidts_rotated": False,
}


def get_cookie_rotation_state() -> dict:
    state = dict(_COOKIE_ROTATION_STATE)
    per = state.get("per_account") or {}
    dead = sorted(k for k, v in per.items() if isinstance(v, dict) and v.get("last_status") == "expired")
    state["needs_login"] = bool(dead)  # a keep-alive found the session logged out: only a person can sign in again
    state["needs_login_accounts"] = dead
    return state


def record_rotation(key: str, alive: bool, base: dict) -> dict:
    """Store one keep-alive outcome for an account: consecutive failures, when it last worked, and whether it needs a login."""
    per = _COOKIE_ROTATION_STATE.setdefault("per_account", {})
    prev = per.get(key, {}) if isinstance(per, dict) else {}
    state = dict(base)
    state["consecutive_failures"] = 0 if alive else int(prev.get("consecutive_failures", 0)) + 1
    state["last_ok_ts"] = base.get("last_check_ts") if alive else prev.get("last_ok_ts", 0.0)
    _COOKIE_ROTATION_STATE.update(state)
    per[key] = state  # type: ignore[index]
    return state


def _cleanup_stale_profile_processes(profile_dir: Optional[Path] = None) -> None:
    """Wait briefly if another process is finishing with the profile directory, then clear a stale lock.

    Windows: `lockfile` cannot be deleted while Chrome holds it, so deleting it is safe. macOS / Linux: `SingletonLock`
    is a link to `<host>-<pid>`; it is removed (with SingletonSocket / SingletonCookie) only when that pid is gone."""
    pdir = Path(profile_dir or flow_accounts.CHROME_PROFILE_DIR)
    if os.name == "nt":
        lockfile = pdir / "lockfile"
        t0 = time.time()
        while lockfile.exists() and time.time() - t0 < 12:
            try:
                lockfile.unlink()
                break
            except PermissionError:
                time.sleep(1.0)
            except Exception:
                break
        return
    singleton = pdir / "SingletonLock"
    try:
        target = os.readlink(singleton)
    except OSError:
        return
    pid_text = target.rsplit("-", 1)[-1]
    if pid_text.isdigit():
        try:
            os.kill(int(pid_text), 0)
            return  # that Chrome is still running
        except ProcessLookupError:
            pass
        except OSError:
            return
    for lock in browsers.profile_lock_files(pdir):
        try:
            lock.unlink()
        except OSError:
            pass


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
    ignore_defaults = ["--use-mock-keychain", "--password-store=basic", "--enable-automation"]
    try:
        context = playwright_inst.chromium.launch_persistent_context(
            user_data_dir=str(pdir),
            channel="chrome",
            headless=headless,
            viewport={"width": 1440, "height": 900},
            accept_downloads=True,
            args=launch_args,
            ignore_default_args=ignore_defaults,
        )
    except Exception as exc:
        if "ProcessSingleton" in str(exc) or "lock file" in str(exc).lower():
            raise
        context = None
        for channel in ("msedge", "chromium"):  # Edge, then the Chromium bundled with Playwright (Linux without Chrome)
            try:
                context = playwright_inst.chromium.launch_persistent_context(
                    user_data_dir=str(pdir),
                    channel=channel,
                    headless=headless,
                    viewport={"width": 1440, "height": 900},
                    accept_downloads=True,
                    args=launch_args,
                    ignore_default_args=ignore_defaults,
                )
                break
            except Exception as inner:
                if "ProcessSingleton" in str(inner) or "lock file" in str(inner).lower():
                    raise
        if context is None:
            raise exc

    seed_marker = pdir / ".last_cookie_seed_ts"
    last_seed_ts = 0.0
    if seed_marker.exists():
        try:
            last_seed_ts = float(seed_marker.read_text(encoding="utf-8").strip() or "0")
        except Exception:
            last_seed_ts = 0.0

    # Cookies pasted/updated outside the profile are MERGED in, never replacing a fresher cookie the profile rotated
    # itself (the old code cleared the whole profile first, so a stale snapshot could overwrite newer rotation tokens).
    if pw_cookies and (cookies_updated_at <= 0 or cookies_updated_at > last_seed_ts + 0.5):
        try:
            to_add = cookies_to_inject(context.cookies(), pw_cookies)
            if to_add:
                context.add_cookies(to_add)
            seed_marker.write_text(str(max(time.time(), cookies_updated_at)), encoding="utf-8")
        except Exception:
            pass

    if headless:
        normalize_headless_identity(context)
    page = context.pages[0] if len(context.pages) > 0 else context.new_page()
    if headless:
        _apply_identity(context, page)
    return context, page


def _cookie_id(c: dict) -> tuple:
    return (c.get("name"), c.get("domain"), c.get("path", "/"))


def _expiry(c: dict) -> float:
    exp = c.get("expires", c.get("expirationDate", -1))
    try:
        exp = float(exp)
    except (TypeError, ValueError):
        exp = -1.0
    return exp if exp > 0 else 0.0  # session cookies count as 0


def cookies_to_inject(existing: List[dict], incoming: List[dict]) -> List[dict]:
    """The incoming cookies worth adding: those the profile does not have, or that expire LATER than its copy (a newer
    issue). A cookie the profile holds with an equal or later expiry is kept: it is at least as fresh as the snapshot."""
    have = {_cookie_id(c): _expiry(c) for c in existing}
    out: List[dict] = []
    for c in incoming:
        cur = have.get(_cookie_id(c))
        if cur is None or _expiry(c) > cur + 1.0:
            out.append(c)
    return out


def _real_chrome_identity(user_agent: str) -> Optional[dict]:
    """User agent + client hints of a normal Chrome for a `HeadlessChrome` one, or None when it is not headless."""
    if "HeadlessChrome" not in (user_agent or ""):
        return None
    ua = user_agent.replace("HeadlessChrome", "Chrome")
    m = re.search(r"Chrome/(\d+)\.(\d+\.\d+\.\d+)", ua)
    major, rest = (m.group(1), m.group(2)) if m else ("0", "0.0.0")
    full = f"{major}.{rest}"
    brands = [{"brand": "Chromium", "version": major}, {"brand": "Google Chrome", "version": major}, {"brand": "Not.A/Brand", "version": "24"}]
    full_list = [{"brand": "Chromium", "version": full}, {"brand": "Google Chrome", "version": full}, {"brand": "Not.A/Brand", "version": "24.0.0.0"}]
    return {
        "userAgent": ua,
        "userAgentMetadata": {
            "brands": brands, "fullVersionList": full_list, "fullVersion": full, **_client_platform(),
            "model": "", "mobile": False, "bitness": "64", "wow64": False,
        },
    }


def _client_platform() -> dict:
    """Sec-CH-UA platform fields matching the machine we run on (a Windows identity on a Mac would be inconsistent)."""
    machine = platform.machine().lower()
    arch = "arm" if machine.startswith(("arm", "aarch")) else "x86"
    if sys.platform == "win32":
        return {"platform": "Windows", "platformVersion": "10.0.0", "architecture": arch}
    if sys.platform == "darwin":
        return {"platform": "macOS", "platformVersion": platform.mac_ver()[0] or "14.0.0", "architecture": arch}
    return {"platform": "Linux", "platformVersion": "", "architecture": arch}


def _apply_identity(context, page) -> bool:
    """Make one page of a headless Chrome present itself as a normal Chrome (UA and Sec-CH-UA brands)."""
    try:
        ua = page.evaluate("navigator.userAgent")
        identity = _real_chrome_identity(ua)
        if not identity:
            return False
        session = context.new_cdp_session(page)
        session.send("Emulation.setUserAgentOverride", identity)
        return True
    except Exception:
        return False


def normalize_headless_identity(context) -> None:
    """Pages opened later in a headless context get the same normal-Chrome identity."""
    try:
        context.on("page", lambda pg: _apply_identity(context, pg))
    except Exception:
        pass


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

            if default_id is None:
                cur = conn.execute(
                    """INSERT INTO flow_accounts
                       (owner_user_id, label, project_url, cookies_raw, cookie_count, is_shared, headless, status, updated_at)
                       VALUES (1, 'Google Flow ULTRA #1', 'https://flow.google.com', ?, ?, 1, 1, 'active', ?)""",
                    (raw_fresh, len(fresh_cookies), now),
                )
                default_id = cur.lastrowid
                target_id = default_id
            else:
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
    - Headlessly ping & rotate `__Secure-1PSIDTS` every 15 minutes (`interactive_login=False`), or
    - Open a visible Chrome window (`interactive_login=True`) so the user can log in once permanently.

    Never touches a profile while another process/thread is rendering with it: the background
    rotation is skipped, and an interactive login reports that the browser is busy."""
    try:
        return _refresh_flow_cookie_session_impl(user_id, interactive_login, wait_login_sec, account_id)
    except flow_lock.FlowBrowserBusy as busy:
        if interactive_login:
            return {"ok": False, "alive": False, "error": str(busy)}
        return {"ok": True, "skipped": True, "reason": f"{busy} Bỏ qua lượt xoay vòng cookie này."}


def _find_chrome_or_edge_exe() -> Optional[str]:
    """Locate genuine Google Chrome or Microsoft Edge (Windows, macOS, Linux) so interactive login launches cleanly
    in a visible desktop window without Playwright's anti-signin flags (`--use-mock-keychain`, `SW_HIDE`)."""
    found = browsers.find_chrome_or_edge()
    return found[1] if found else None


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _run_interactive_login_window(
    playwright_inst,
    pdir: Path,
    flow_url: str,
    acc_id: Optional[int],
    wait_login_sec: int,
) -> tuple[bool, int, bool, str, str]:
    """Open a real visible Chrome/Edge window (`SW_SHOWNORMAL`) attached via CDP so:
    1. Windows never hides the window even when Web Studio runs as a background process.
    2. Google Sign-In never blocks login with 'This browser or app may not be secure'.
    3. Landing on `/about` automatically forwards straight to Google Sign-In."""
    pdir.mkdir(parents=True, exist_ok=True)
    _cleanup_stale_profile_processes(pdir)

    exe = _find_chrome_or_edge_exe()
    if not exe:
        raise RuntimeError("Không tìm thấy Google Chrome hoặc Microsoft Edge trên máy để mở cửa sổ đăng nhập.")

    port = _free_tcp_port()
    target_continue = flow_url if "flow.google.com" in flow_url else "https://flow.google.com/"
    # Start directly on Google AccountChooser (`passive=false`) so the window ALWAYS waits for explicit user selection/login
    # and never auto-closes before the user interacts with it!
    signin_url = (
        "https://accounts.google.com/AccountChooser?hl=vi&continue="
        + urllib.parse.quote(target_continue, safe="")
    )

    cmd = [
        exe,
        f"--user-data-dir={pdir}",
        f"--remote-debugging-port={port}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-session-crashed-bubble",
        "--start-maximized",
        "--new-window",
        signin_url,
    ]

    popen_kwargs: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 1  # SW_SHOWNORMAL — overrides hidden daemon console window!
        popen_kwargs["startupinfo"] = si
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP

    proc = subprocess.Popen(cmd, **popen_kwargs)
    cur_url = ""
    title = ""
    alive = False
    saved_count = 0
    has_psidts = False

    try:
        browser = None
        for _ in range(25):
            if proc.poll() is not None:
                break
            try:
                browser = playwright_inst.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=3000)
                break
            except Exception:
                time.sleep(0.5)

        if browser and browser.contexts:
            context = browser.contexts[0]
            t0 = time.time()

            while time.time() - t0 < wait_login_sec:
                if proc.poll() is not None:
                    break
                http_pages = [pg for pg in context.pages if (pg.url or "").startswith("http")]
                if not http_pages:
                    time.sleep(1.0)
                    continue
                # Prefer a tab that has navigated onto flow.google.com after login
                flow_tabs = [
                    pg for pg in http_pages
                    if "flow.google.com" in (pg.url or "")
                    and "/about" not in (pg.url or "")
                    and "accounts.google.com" not in (pg.url or "")
                ]
                page = flow_tabs[-1] if flow_tabs else http_pages[-1]
                try:
                    cur_url = page.url or ""
                except Exception:
                    cur_url = ""

                if (
                    "flow.google.com" in cur_url
                    and "/about" not in cur_url
                    and "accounts.google.com" not in cur_url
                ):
                    # Wait 6s for SPA auth check & cookies to settle, then verify BOTH steady URL AND real SID/__Secure-1PSID cookie!
                    time.sleep(6.0)
                    if proc.poll() is not None:
                        break
                    try:
                        cur_url = page.url or ""
                        flow_cks = context.cookies(["https://flow.google.com", "https://www.google.com"])
                    except Exception:
                        cur_url = ""
                        flow_cks = []

                    has_google_sid = any(c.get("name") in ("__Secure-1PSID", "__Secure-3PSID", "SID") for c in flow_cks)
                    if (
                        has_google_sid
                        and "flow.google.com" in cur_url
                        and "/about" not in cur_url
                        and "accounts.google.com" not in cur_url
                    ):
                        alive = True
                        try:
                            title = page.title()
                        except Exception:
                            pass
                        saved_count = persist_rotated_cookies(context, acc_id)
                        has_psidts = any("PSIDTS" in (c.get("name") or "") for c in flow_cks)
                        break

                time.sleep(1.5)

            try:
                browser.close()
            except Exception:
                pass
    finally:
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    return alive, saved_count, has_psidts, cur_url, title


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

    with flow_lock.FlowBrowserLock("flow-login" if interactive_login else "cookie-rotation", timeout=15 if interactive_login else 0, key=key):
        try:
            with sync_playwright() as p:
                if interactive_login:
                    alive, saved_count, has_psidts, cur_url, title = _run_interactive_login_window(
                        p,
                        pdir=pdir,
                        flow_url=flow_url,
                        acc_id=acc["id"] if acc else None,
                        wait_login_sec=wait_login_sec,
                    )
                else:
                    cookies_ts = float(acc.get("updated_at") or 0.0) if acc else 0.0
                    context, page = open_persistent_flow_context(
                        p, headless=True, pw_cookies=pw_cookies, cookies_updated_at=cookies_ts, profile_dir=pdir
                    )
                    try:
                        page.goto(flow_url, wait_until="domcontentloaded", timeout=60000)
                    except Exception:
                        pass
                    page.wait_for_timeout(6000)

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
            record_rotation(key, alive, state)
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


def start_cookie_keepalive_daemon(interval_sec: int = 900) -> None:
    """Start a background daemon thread that wakes up every 15 minutes (900s), visits `flow.google.com`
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
