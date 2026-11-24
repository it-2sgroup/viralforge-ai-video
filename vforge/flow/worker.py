"""Multi-User Google Flow Worker Engine for Dynamic Projects & Quick Playground.

Supports:
- Per-user live job logs and progress tracking
- Multi-account Google Flow Cookie Pool (User's own account or Shared Team ULTRA account)
- Dynamic aspect ratios: 9:16 (Portrait), 16:9 (Landscape), 1:1, 4:3, 3:4
- Dynamic scene lists (1 to 35+ scenes per project)
- Quick Single-Prompt Image / Video Playground
- FFmpeg Dynamic Timeline Assembler (trims each scene to its custom `duration_sec` and merges)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from vforge.core.console import safe_print
from vforge.core.database import MEDIA_STORAGE_DIR, PROJECT_ROOT, get_db
from vforge.flow.common import (
    FLOW_BASE_URL,
    parse_cookies_any_format,
    _attach_reference_image_if_present,
    _count_rendering_cards_on_page,
    _extract_all_video_urls_on_page,
)


class UserJobTracker:
    """Thread-safe per-user job progress and console log tracker."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.status: str = "idle"
        self.task_title: str = ""
        self.total_steps: int = 0
        self.completed_steps: int = 0
        self.logs: List[str] = []

    def log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        safe_print(line)
        with self.lock:
            self.logs.append(line)
            if len(self.logs) > 200:
                self.logs = self.logs[-200:]

    def start(self, title: str, total_steps: int = 1) -> None:
        with self.lock:
            self.status = "running"
            self.task_title = title
            self.total_steps = max(1, total_steps)
            self.completed_steps = 0
        self.log(f"🚀 Bắt đầu: {title}")

    def finish(self, ok: bool, msg: str = "") -> None:
        with self.lock:
            self.status = "completed" if ok else "error"
        if msg:
            self.log(msg)

    def to_dict(self) -> dict:
        with self.lock:
            return {
                "status": self.status,
                "task_title": self.task_title,
                "total_steps": self.total_steps,
                "completed_steps": self.completed_steps,
                "logs": list(self.logs[-80:]),
            }


_USER_TRACKERS: Dict[int, UserJobTracker] = {}
CHROME_PROFILE_DIR = MEDIA_STORAGE_DIR / "chrome_flow_profile"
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


# ------------------------------------------------------------------------------
# Per-account Chrome profiles + cross-process locks
# ------------------------------------------------------------------------------
# Every Google Flow account owns its own persistent Chrome profile directory and its own lock, so several
# accounts can render in parallel while one account is never driven by two browsers at once.
#
# `vf.py gen` (CLI) and the Web Studio server (with its 25-minute cookie keep-alive daemon) are separate
# processes: an in-memory threading lock cannot protect a profile shared between them. When the daemon
# opened the shared profile in the middle of a render it hijacked/closed the render browser and every
# following scene silently timed out. The lock file below makes every code path that drives a profile
# mutually exclusive across processes as well as threads.
FLOW_BROWSER_LOCK_FILE = MEDIA_STORAGE_DIR / ".flow_browser.lock"  # lock file of the default account (id 1)
DEFAULT_ACCOUNT_KEY = "1"
_LOCK_STALE_SEC = 6 * 3600  # guards against PID reuse after a crash


class FlowBrowserBusy(RuntimeError):
    """Another process/thread is currently driving this account's persistent Chrome profile."""


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def account_key(acc: Optional[dict]) -> str:
    """Stable key (lock + tracker + profile) of a flow account; the default account when unknown."""
    return str(int(acc["id"])) if acc and acc.get("id") else DEFAULT_ACCOUNT_KEY


def profile_dir_for(acc: Optional[dict]) -> Path:
    """Persistent Chrome profile of an account. Account #1 keeps the historical `chrome_flow_profile` folder
    so existing logins survive; every other account gets `chrome_flow_profile_<id>` unless `profile_dir` is set."""
    if not acc:
        return CHROME_PROFILE_DIR
    custom = (acc.get("profile_dir") or "").strip()
    if custom:
        return MEDIA_STORAGE_DIR / custom  # an absolute path stays absolute
    if int(acc.get("id") or 1) == 1:
        return CHROME_PROFILE_DIR
    return MEDIA_STORAGE_DIR / f"chrome_flow_profile_{int(acc['id'])}"


def lock_file_for(key: str) -> Path:
    key = str(key or DEFAULT_ACCOUNT_KEY)
    if key == DEFAULT_ACCOUNT_KEY:
        return FLOW_BROWSER_LOCK_FILE
    return FLOW_BROWSER_LOCK_FILE.with_name(f".flow_browser.{key}.lock")


_THREAD_LOCKS: Dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def _thread_lock(key: str) -> threading.Lock:
    with _THREAD_LOCKS_GUARD:
        return _THREAD_LOCKS.setdefault(str(key), threading.Lock())


def _read_lock_owner(key: str = DEFAULT_ACCOUNT_KEY) -> Optional[dict]:
    try:
        data = json.loads(lock_file_for(key).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _foreign_lock_owner(key: str = DEFAULT_ACCOUNT_KEY) -> Optional[dict]:
    """Return the live owner (a different process) of the lock file, or None. Stale files are removed."""
    path = lock_file_for(key)
    if not path.exists():
        return None
    owner = _read_lock_owner(key)
    if owner is None:
        # Empty/partial file: another process may be writing it right now.
        try:
            if time.time() - path.stat().st_mtime < 5:
                return {"pid": 0, "owner": "unknown"}
            path.unlink()
        except OSError:
            pass
        return None
    pid = int(owner.get("pid") or 0)
    stale = (
        pid == os.getpid()  # we hold the thread lock when we get here, so this is a leftover of ours
        or not _pid_alive(pid)
        or time.time() - float(owner.get("ts") or 0) > _LOCK_STALE_SEC
    )
    if stale:
        try:
            path.unlink()
        except OSError:
            pass
        return None
    return owner


def flow_browser_busy(key: str = DEFAULT_ACCOUNT_KEY) -> bool:
    """True when this process or another process is currently driving that account's Chrome profile."""
    if _thread_lock(key).locked():
        return True
    owner = _foreign_lock_owner(key)
    return owner is not None and int(owner.get("pid") or 0) != os.getpid()


class FlowBrowserLock:
    """Thread lock + lock file for ONE account profile. `acquire()` returns False if the browser stays busy
    for `timeout` seconds; `with lock:` raises FlowBrowserBusy instead when it could not acquire."""

    def __init__(self, owner: str, timeout: float = 0.0, key: str = DEFAULT_ACCOUNT_KEY) -> None:
        self.owner = owner
        self.key = str(key or DEFAULT_ACCOUNT_KEY)
        self.timeout = max(0.0, float(timeout))
        self.busy_with = ""
        self._held = False

    def _try_create_file(self) -> bool:
        foreign = _foreign_lock_owner(self.key)
        if foreign is not None:
            self.busy_with = f"{foreign.get('owner', '?')} (pid {foreign.get('pid', '?')})"
            return False
        path = lock_file_for(self.key)
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        except OSError:
            path.parent.mkdir(parents=True, exist_ok=True)
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"pid": os.getpid(), "owner": self.owner, "key": self.key, "ts": time.time()}, fh)
        return True

    def acquire(self) -> bool:
        if self._held:
            return True
        tlock = _thread_lock(self.key)
        if not tlock.acquire(True, self.timeout):
            self.busy_with = "một tác vụ khác trong cùng tiến trình"
            return False
        deadline = time.time() + self.timeout
        while True:
            try:
                if self._try_create_file():
                    self._held = True
                    return True
            except Exception:
                tlock.release()
                raise
            if time.time() >= deadline:
                tlock.release()
                return False
            time.sleep(1.0)

    def release(self) -> None:
        if not self._held:
            return
        self._held = False
        try:
            owner = _read_lock_owner(self.key)
            if owner is None or int(owner.get("pid") or 0) == os.getpid():
                lock_file_for(self.key).unlink()
        except OSError:
            pass
        finally:
            _thread_lock(self.key).release()

    def __enter__(self) -> "FlowBrowserLock":
        if not self.acquire():
            raise FlowBrowserBusy(
                f"Trình duyệt Google Flow (tài khoản #{self.key}) đang được {self.busy_with or 'tiến trình khác'} sử dụng."
            )
        return self

    def __exit__(self, *exc) -> None:
        self.release()


def _acquire_browser_or_finish(
    tracker: "UserJobTracker", owner: str, timeout: float = 180.0, key: str = DEFAULT_ACCOUNT_KEY
) -> Optional[FlowBrowserLock]:
    """Acquire the browser lock for a long-running worker, or finish the tracker with a clear error."""
    lock = FlowBrowserLock(owner, timeout=timeout, key=key)
    if lock.acquire():
        return lock
    tracker.finish(
        False,
        f"❌ Trình duyệt Google Flow (tài khoản #{key}) đang được {lock.busy_with or 'tiến trình khác'} sử dụng "
        f"(đã chờ {int(timeout)}s). Hãy chờ tác vụ đó xong rồi chạy lại.",
    )
    return None


def default_account_id() -> Optional[int]:
    """The legacy/default account = lowest id. Only this account is mirrored to the `flow_cookies.txt` paste file."""
    conn = get_db()
    try:
        row = conn.execute("SELECT MIN(id) FROM flow_accounts").fetchone()
        return int(row[0]) if row and row[0] is not None else None
    finally:
        conn.close()


def list_flow_account_ids(only_usable: bool = True) -> List[int]:
    """Ids of the accounts to keep alive / use for batch rendering (have cookies and are not disabled)."""
    conn = get_db()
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
    return "https://flow.google.com/" if "YOUR_PROJECT_ID" in url else url


def tracker_key(user_id: int, account_id: Optional[int] = None):
    """Job trackers are per user, and per account when a specific account is requested (parallel jobs)."""
    return user_id if account_id is None else f"{user_id}:{int(account_id)}"


def _cleanup_stale_profile_processes(profile_dir: Optional[Path] = None) -> None:
    """Wait briefly if another process is finishing with the profile directory."""
    lockfile = (profile_dir or CHROME_PROFILE_DIR) / "lockfile"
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
    pdir = Path(profile_dir) if profile_dir else CHROME_PROFILE_DIR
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
        conn = get_db()
        row = conn.execute("SELECT * FROM flow_accounts WHERE id = ?", (acc_id,)).fetchone() if acc_id else None
        acc = dict(row) if row else None
        default_id = conn.execute("SELECT MIN(id) FROM flow_accounts").fetchone()[0]
        target_id = acc["id"] if acc else default_id

        if target_id is not None and target_id == default_id:
            (PROJECT_ROOT / "flow_cookies.txt").write_text(raw_fresh + "\n", encoding="utf-8")
        try:
            pdir = profile_dir_for(acc)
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
    except FlowBrowserBusy as busy:
        if interactive_login:
            return {"ok": False, "alive": False, "error": str(busy)}
        return {"ok": True, "skipped": True, "reason": f"{busy} Bỏ qua lượt xoay vòng cookie này."}


def _refresh_flow_cookie_session_impl(
    user_id: int, interactive_login: bool, wait_login_sec: int, account_id: Optional[int] = None
) -> dict:
    from playwright.sync_api import sync_playwright

    acc = get_active_flow_account_for_user(user_id, account_id)
    if account_id and not acc:
        return {"ok": False, "alive": False, "error": f"Không tìm thấy tài khoản Google Flow #{account_id}."}
    key = account_key(acc)
    pdir = profile_dir_for(acc)

    if not interactive_login and flow_browser_busy(key):
        return {
            "ok": True,
            "skipped": True,
            "reason": "Trình duyệt Google Flow đang bận render video nên tự động xoay vòng trong phiên render.",
        }

    pw_cookies: List[dict] = []
    if acc and acc.get("cookies_raw"):
        _, pw_cookies = parse_cookies_any_format(acc["cookies_raw"])

    flow_url = flow_url_for(acc)

    with FlowBrowserLock("flow-login" if interactive_login else "cookie-rotation", timeout=60 if interactive_login else 0, key=key):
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
                account_ids = list_flow_account_ids() or [None]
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


def get_user_tracker(user_id) -> UserJobTracker:
    if user_id not in _USER_TRACKERS:
        _USER_TRACKERS[user_id] = UserJobTracker()
    return _USER_TRACKERS[user_id]


def get_active_flow_account_for_user(user_id: int, account_id: Optional[int] = None) -> Optional[dict]:
    """Return the requested Google Flow account (`account_id`, must be the user's own or shared), otherwise the
    user's own account if configured, otherwise the shared Team ULTRA account (lowest id first, so the choice is
    stable). Only the DEFAULT account (lowest id) auto-syncs with `flow_cookies.txt`, which is a single-account
    paste file: syncing it into other accounts would overwrite their cookies."""
    conn = get_db()
    if account_id:
        # No cookie requirement: a freshly added account gets its cookies from an interactive login.
        row = conn.execute(
            "SELECT * FROM flow_accounts WHERE id = ? AND (owner_user_id = ? OR is_shared = 1)",
            (int(account_id), user_id),
        ).fetchone()
    else:
        row = conn.execute(
            """SELECT * FROM flow_accounts
               WHERE (owner_user_id = ? OR is_shared = 1) AND cookie_count > 0
               ORDER BY (owner_user_id = ?) DESC, id ASC LIMIT 1""",
            (user_id, user_id),
        ).fetchone()
    acc = dict(row) if row else None
    default_row = conn.execute("SELECT MIN(id) FROM flow_accounts").fetchone()
    default_id = default_row[0] if default_row else None

    cookie_txt = PROJECT_ROOT / "flow_cookies.txt"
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


def _configure_flow_settings_dynamic(
    page,
    media_type: str = "video",  # 'image' | 'video'
    aspect_ratio: str = "9:16",
    use_frames_mode: bool = False,
    fixed_model_name: str = "",
) -> str:
    """Configure Google Flow settings and lock a fixed AI model across all scenes."""
    selected_model = fixed_model_name
    trig = page.locator("button.settings-trigger-button")
    if trig.count() == 0:
        return selected_model
    trig.first.click()
    page.wait_for_timeout(1000)

    overlay = page.locator(".cdk-overlay-container")
    if media_type == "image":
        tab = overlay.locator("mat-button-toggle").filter(has_text="Hình ảnh")
        if tab.count() > 0:
            tab.first.click()
            page.wait_for_timeout(600)
        ar_btn = overlay.locator("mat-button-toggle").filter(has_text=aspect_ratio)
        if ar_btn.count() > 0:
            ar_btn.first.click()
            page.wait_for_timeout(400)
    else:
        tab = overlay.locator("mat-button-toggle").filter(has_text="Video")
        if tab.count() > 0:
            tab.first.click()
            page.wait_for_timeout(600)
        mode_text = "Khung hình" if use_frames_mode else "Thành phần"
        m_btn = overlay.locator("mat-button-toggle").filter(has_text=mode_text)
        if m_btn.count() > 0:
            m_btn.first.click()
            page.wait_for_timeout(400)
        vid_ar = "9:16" if aspect_ratio in ("9:16", "3:4", "1:1") else "16:9"
        ar_btn = overlay.locator("mat-button-toggle").filter(has_text=vid_ar)
        if ar_btn.count() > 0:
            ar_btn.first.click()
            page.wait_for_timeout(400)
        res_btn = overlay.locator("mat-button-toggle").filter(has_text="720p")
        if res_btn.count() > 0:
            res_btn.first.click()
            page.wait_for_timeout(300)

    x1_btn = overlay.locator("mat-button-toggle").filter(has_text="x1")
    if x1_btn.count() > 0:
        x1_btn.first.click()
        page.wait_for_timeout(300)

    # Read or lock the fixed model selector inside the settings popover
    try:
        model_select = overlay.locator("mat-select, button.model-select, [role='combobox']").first
        if model_select.count() > 0:
            cur_model_txt = (model_select.inner_text() or "").strip().replace("\n", " ")
            if fixed_model_name and fixed_model_name.lower() not in cur_model_txt.lower():
                model_select.click()
                page.wait_for_timeout(500)
                opt = page.locator("mat-option, [role='option']").filter(has_text=fixed_model_name).first
                if opt.count() > 0:
                    opt.click()
                    page.wait_for_timeout(500)
                    selected_model = fixed_model_name
                else:
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(300)
                    selected_model = cur_model_txt
            else:
                selected_model = cur_model_txt or fixed_model_name
    except Exception:
        pass

    page.keyboard.press("Escape")
    page.wait_for_timeout(600)
    return selected_model


def _extract_all_image_urls(page) -> List[str]:
    imgs = page.evaluate("""() => {
        return Array.from(document.querySelectorAll('img')).map(img => ({
            src: img.currentSrc || img.src || '',
            w: img.naturalWidth || img.width || 0
        })).filter(x => x.src && x.src.startsWith('http') && !x.src.includes('googleusercontent.com/a/') && (x.w > 120 || x.src.includes('/asb/'))).map(x => x.src);
    }""")
    return list(dict.fromkeys(imgs))


# ------------------------------------------------------------------------------
# Parallel "Fire-and-Collect" Queueing Engine & Deterministic Scene Matching
# ------------------------------------------------------------------------------
DEFAULT_PARALLEL_WINDOW = int(os.environ.get("FLOW_PARALLEL_WINDOW", "5") or "5")


def _unique_prompt_signature(prompt: str) -> str:
    """Strip the shared `[CONSISTENCY LOCK: ...]` prefix so only the scene-unique action text remains."""
    raw = (prompt or "").split("--ar")[0].strip()
    stripped = re.sub(r"^\s*\[CONSISTENCY\s+LOCK:[^\]]*\]\s*", "", raw, flags=re.IGNORECASE).strip()
    norm = re.sub(r"\s+", " ", stripped or raw).strip().lower()
    return norm


def _prompt_match_score(candidate_text: str, scene_prompt: str) -> float:
    """Return a similarity score in [0.0, 1.0] between a DOM card / payload text and a scene's unique prompt."""
    sig = _unique_prompt_signature(scene_prompt)
    cand = re.sub(r"\s+", " ", (candidate_text or "")).strip().lower()
    if not sig or not cand or len(cand) < 12:
        return 0.0
    if sig in cand:
        return 1.0
    # Check distinctive head / middle / tail 36-char slices (handles UI ellipsis truncation)
    head = sig[:42]
    mid = sig[len(sig) // 3 : len(sig) // 3 + 42] if len(sig) > 60 else sig
    tail = sig[-42:] if len(sig) > 42 else sig
    slice_hits = sum(1 for sl in (head, mid, tail) if len(sl) >= 18 and sl in cand)
    if slice_hits >= 2:
        return 0.90
    if slice_hits == 1:
        return 0.75

    # Token Jaccard / coverage on distinctive words (>= 4 chars)
    stop = {"with", "from", "into", "that", "this", "same", "shot", "video", "commercial", "vertical", "floor", "white"}
    sig_tokens = {w for w in re.findall(r"[a-z0-9_à-ỹ]{4,}", sig) if w not in stop}
    if not sig_tokens:
        return 0.0
    cand_tokens = set(re.findall(r"[a-z0-9_à-ỹ]{4,}", cand))
    overlap = len(sig_tokens & cand_tokens) / float(len(sig_tokens))
    return overlap if overlap >= 0.45 else 0.0


class FlowNetworkSniffer:
    """Playwright network response interceptor (`page.on('response', sniffer.on_response)`) that captures
    Google Flow async generation `operation` IDs at submission time and maps completed `fifeUrl` video/image
    streams back to the exact `scene_id` even when 5 scenes render concurrently out of order."""

    def __init__(self) -> None:
        self.current_submitting_sc_id: Optional[int] = None
        self.last_submit_ack_ts: float = 0.0
        self.scene_prompts: Dict[int, str] = {}
        self.op_to_scene_id: Dict[str, int] = {}
        self.completed_video_urls: Dict[int, str] = {}
        self.failed_scenes: Dict[int, str] = {}

    def register_scene(self, sc_id: int, prompt: str) -> None:
        self.scene_prompts[int(sc_id)] = prompt or ""
        self.current_submitting_sc_id = int(sc_id)

    def _match_scene_by_text(self, text: str) -> Optional[int]:
        if not text:
            return None
        best_sid: Optional[int] = None
        best_score = 0.0
        for sid, pr in self.scene_prompts.items():
            sc = _prompt_match_score(text, pr)
            if sc > best_score:
                best_score = sc
                best_sid = sid
        return best_sid if best_score >= 0.55 else None

    @staticmethod
    def _extract_video_url_from_op(op_entry: dict) -> str:
        if not isinstance(op_entry, dict):
            return ""
        meta_vid = ((op_entry.get("operation") or {}).get("metadata") or {}).get("video") or {}
        direct_vid = op_entry.get("video") or {}
        for cand in (
            meta_vid.get("fifeUrl"),
            meta_vid.get("uri"),
            meta_vid.get("videoUrl"),
            direct_vid.get("fifeUrl"),
            direct_vid.get("uri"),
            direct_vid.get("videoUrl"),
            op_entry.get("fifeUrl"),
        ):
            if isinstance(cand, str) and cand.startswith("http"):
                return cand
        return ""

    def ingest_payload(self, data: Any, request_post_data: str = "", url: str = "") -> None:
        """Process a parsed JSON response dictionary from Google Flow / AISandbox."""
        if not isinstance(data, dict):
            return
        ops = data.get("operations")
        if not isinstance(ops, list) or not ops:
            return

        req_sc_id = self._match_scene_by_text(request_post_data) or self.current_submitting_sc_id
        is_submit_url = any(k in (url or "") for k in ("GenerateVideo", "GenerateImage", "batchAsyncGenerate"))

        for op_entry in ops:
            if not isinstance(op_entry, dict):
                continue
            op_name = str(((op_entry.get("operation") or {}).get("name") or op_entry.get("name") or "")).strip()
            embedded_prompt = str(((op_entry.get("textInput") or {}).get("prompt") or "")).strip()
            entry_sc_id = self._match_scene_by_text(embedded_prompt) if embedded_prompt else None

            if op_name and op_name not in self.op_to_scene_id:
                mapped_sid = entry_sc_id or req_sc_id
                if mapped_sid is not None:
                    self.op_to_scene_id[op_name] = int(mapped_sid)
                    if is_submit_url or not op_entry.get("status"):
                        self.last_submit_ack_ts = time.time()

            target_sid = self.op_to_scene_id.get(op_name) or entry_sc_id
            status = str(op_entry.get("status") or "")
            vid_url = self._extract_video_url_from_op(op_entry)
            if vid_url and target_sid is not None:
                self.completed_video_urls[int(target_sid)] = vid_url
            elif any(err in status for err in ("FAILED", "FILTERED", "BLOCKED", "ERROR")) and target_sid is not None:
                self.failed_scenes[int(target_sid)] = status

    def on_response(self, response) -> None:
        try:
            if response.status != 200:
                return
            url = response.url or ""
            if not any(d in url for d in ("googleapis.com", "flow.google.com", "labs.google")):
                return
            ctype = (response.headers.get("content-type") or "").lower()
            if "json" not in ctype and "video:" not in url:
                return
            post_data = ""
            try:
                post_data = response.request.post_data or ""
            except Exception:
                pass
            data = response.json()
            self.ingest_payload(data, request_post_data=post_data, url=url)
        except Exception:
            pass


def match_completed_cards_to_scenes(
    pending_scenes: List[dict],
    unclaimed_cards: List[dict],
    sniffer: Optional[FlowNetworkSniffer] = None,
    all_wave_settled: bool = False,
) -> Dict[int, str]:
    """Deterministically match newly completed video URLs to their exact `scene_id` across a parallel wave:
      1. Tier 1: Network Sniffer (`operationId -> scene_id`) from Google Flow RPC responses.
      2. Tier 2: DOM Card Unique Prompt Signature match (stripping `[CONSISTENCY LOCK: ...]`).
      3. Tier 3: Gallery Card Index reverse-submission mapping once the wave settles (`card_index` 0 is newest/last submitted)."""
    matched: Dict[int, str] = {}
    used_urls: set = set()

    # Tier 1: Exact Network Operation ID match
    if sniffer is not None:
        for sc in pending_scenes:
            sid = int(sc["id"])
            u = sniffer.completed_video_urls.get(sid)
            if u and u not in used_urls:
                matched[sid] = u
                used_urls.add(u)

    # Tier 2: Unique Prompt Signature match on DOM cards
    for sc in pending_scenes:
        sid = int(sc["id"])
        if sid in matched:
            continue
        pr = sc.get("video_prompt") or sc.get("description_vi") or ""
        best_url = ""
        best_score = 0.0
        for card in unclaimed_cards:
            u = card.get("src") or ""
            if not u or u in used_urls:
                continue
            score = _prompt_match_score(card.get("prompt_text") or card.get("title") or "", pr)
            if score > best_score:
                best_score = score
                best_url = u
        if best_url and best_score >= 0.45:
            matched[sid] = best_url
            used_urls.add(best_url)

    # Tier 3: Deterministic Gallery Card Index mapping once all cards in the wave have settled
    rem_scenes = [sc for sc in pending_scenes if int(sc["id"]) not in matched]
    rem_cards = [c for c in unclaimed_cards if (c.get("src") or "") and c["src"] not in used_urls]
    if rem_scenes and rem_cards and all_wave_settled:
        n_take = min(len(rem_scenes), len(rem_cards))
        # Take the top `n_take` newest cards in the gallery (lowest `card_index` = topmost/newest)
        top_new_cards = sorted(rem_cards, key=lambda c: int(c.get("card_index", 0)))[:n_take]
        # Reverse to chronological submission order (oldest of wave first -> newest of wave last)
        chronological_cards = list(reversed(top_new_cards))
        for sc, card in zip(rem_scenes[:n_take], chronological_cards):
            sid = int(sc["id"])
            matched[sid] = card["src"]
            used_urls.add(card["src"])

    return matched


def shard_scenes_across_accounts(scene_ids: List[int], account_ids: List[int]) -> Dict[int, List[int]]:
    """Split a single project's `scene_ids` into contiguous chunks across multiple usable Google Flow accounts
    so all accounts render different parts of the same project simultaneously."""
    clean_scenes = [int(s) for s in scene_ids]
    clean_accs = [int(a) for a in account_ids]
    if not clean_scenes or not clean_accs:
        return {}
    n_workers = min(len(clean_accs), len(clean_scenes))
    chosen_accs = clean_accs[:n_workers]
    base, rem = divmod(len(clean_scenes), n_workers)
    shards: Dict[int, List[int]] = {}
    cursor = 0
    for idx, acc_id in enumerate(chosen_accs):
        size = base + (1 if idx < rem else 0)
        shards[acc_id] = clean_scenes[cursor : cursor + size]
        cursor += size
    return {k: v for k, v in shards.items() if v}


def _clear_composer_attachment_chip(page) -> None:
    try:
        clear_btns = page.locator('button:has-text("close"), button[aria-label*="Xoá"], button[aria-label*="Xóa"]')
        if clear_btns.count() > 0 and clear_btns.first.is_visible():
            clear_btns.first.click(timeout=1200)
            page.wait_for_timeout(300)
    except Exception:
        pass


def _submit_scene_to_flow_composer(
    page,
    sc: dict,
    media_type: str,
    attach_img: Optional[Path],
    sniffer: FlowNetworkSniffer,
    tracker: UserJobTracker,
) -> None:
    """Attach the reference image (if any), fill the prompt into Google Flow's composer, and click 'Bắt đầu tạo'
    without waiting for the full render to finish (Rapid-Fire submission for parallel rendering)."""
    sc_id = int(sc["id"])
    sc_order = int(sc["scene_order"])

    if page.locator(".cdk-overlay-backdrop").count() > 0:
        page.keyboard.press("Escape")
        page.wait_for_timeout(350)

    _clear_composer_attachment_chip(page)

    if attach_img and attach_img.exists():
        tracker.log(f"📎 [Cảnh #{sc_order:02d}] Đang đính kèm `{attach_img.name}`...")
        att_ok = _attach_reference_image_if_present(page, attach_img)
        if att_ok:
            tracker.log(f"   ✅ Đã đính kèm `{attach_img.name}` vào Cảnh #{sc_order:02d}!")

    if page.locator(".cdk-overlay-backdrop").count() > 0:
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)

    if media_type == "image":
        prompt_txt = (sc["image_prompt"] or sc["description_vi"] or "").split("--ar")[0].strip()
    else:
        prompt_txt = (sc["video_prompt"] or sc["description_vi"] or "").strip()

    sniffer.register_scene(sc_id, prompt_txt)
    prev_ack = sniffer.last_submit_ack_ts

    pbox = page.locator('div[contenteditable="true"]').first
    pbox.click(force=True)
    page.wait_for_timeout(150)
    try:
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
    except Exception:
        pass
    pbox.fill(prompt_txt)
    page.keyboard.type(" ")
    page.wait_for_timeout(350)

    sbtn = page.locator('button[aria-label="Bắt đầu tạo"]').first
    if sbtn.count() > 0:
        sbtn.click()
    else:
        page.keyboard.press("Enter")

    tracker.log(f"🚀 [Cảnh #{sc_order:02d}] Đã bắn lệnh lên hàng đợi GPU Google Flow (Chế độ Song Song)!")

    # Wait briefly (~2.0-3.5s) until Google Flow accepts the request into its queue before submitting the next scene
    t_sub = time.time()
    while time.time() - t_sub < 3.5:
        page.wait_for_timeout(450)
        if sniffer.last_submit_ack_ts > prev_ack and time.time() - t_sub >= 1.6:
            break
    page.wait_for_timeout(400)


def _save_completed_scene_video(
    context,
    proj_dir: Path,
    sc: dict,
    video_url: str,
    force_regenerate: bool,
    total_scenes_in_run: int,
    tracker: UserJobTracker,
) -> bool:
    """Download a completed Veo video stream URL, extract its 0.2s first-frame, update SQLite DB & silent backup."""
    sc_id = int(sc["id"])
    sc_order = int(sc["scene_order"])
    try:
        dl = context.request.get(video_url, timeout=60000)
        if not dl.ok or len(dl.body()) <= 10000:
            return False
        body = dl.body()
        out_mp4 = proj_dir / f"scene_{sc_id}_clip.mp4"
        out_mp4.write_bytes(body)
        rel_mp4 = out_mp4.relative_to(PROJECT_ROOT).as_posix()

        ff_save_rel = sc.get("first_frame_relpath") or ""
        if force_regenerate or total_scenes_in_run == 1 or not ff_save_rel or not (PROJECT_ROOT / ff_save_rel).exists():
            out_ff = proj_dir / f"scene_{sc_id}_first_frame.jpg"
            try:
                subprocess.run(
                    ["ffmpeg", "-y", "-ss", "0.2", "-i", str(out_mp4), "-frames:v", "1", "-q:v", "2", str(out_ff)],
                    capture_output=True,
                    check=True,
                    timeout=15,
                )
                if out_ff.exists():
                    ff_save_rel = out_ff.relative_to(PROJECT_ROOT).as_posix()
            except Exception:
                pass

        silent_bak = proj_dir / "elevenlabs_voices" / f"scene_{sc_id}_raw_silent.mp4"
        if silent_bak.exists():
            try:
                import shutil
                shutil.copy2(out_mp4, silent_bak)
            except Exception:
                pass

        c3 = get_db()
        c3.execute(
            "UPDATE scenes SET first_frame_relpath = ?, video_clip_relpath = ?, status = 'completed', updated_at = ? WHERE id = ?",
            (ff_save_rel, rel_mp4, time.time(), sc_id),
        )
        c3.commit()
        c3.close()
        mb = len(body) / (1024 * 1024)
        tracker.log(f"🎉 [Cảnh #{sc_order:02d}] Đã tải xong video song song `{out_mp4.name}` ({mb:.2f} MB)!")
        return True
    except Exception as exc:
        tracker.log(f"⚠️ [Cảnh #{sc_order:02d}] Lỗi khi tải video: {exc}")
        return False


def run_project_scenes_worker(
    user_id: int,
    project_id: int,
    scene_ids: List[int],
    gen_mode: str = "video",  # 'image' | 'video' | 'both'
    use_first_frame: bool = True,
    force_regenerate: bool = False,
    account_id: Optional[int] = None,
    parallel_window: int = DEFAULT_PARALLEL_WINDOW,
    parallel_accounts: bool = True,
    _shared_tracker: Optional[UserJobTracker] = None,
) -> None:
    """Background worker to generate First-Frame images and/or AI Videos for dynamic project scenes.
    - Uses Parallel 'Fire-and-Collect' Queueing (`parallel_window` scenes submitted concurrently per wave, default 5)
      so Google Flow's GPU cluster renders 4-5 scenes simultaneously instead of waiting sequentially.
    - If `account_id is None`, `parallel_accounts=True`, and multiple usable Google Flow accounts are idle,
      automatically shards the project's scenes across all available accounts in parallel threads."""
    from playwright.sync_api import sync_playwright

    parallel_window = max(1, min(8, int(parallel_window or DEFAULT_PARALLEL_WINDOW)))
    tracker = _shared_tracker or get_user_tracker(tracker_key(user_id, account_id))

    # Multi-Account Scene Sharding: if multiple usable Flow accounts are configured and idle, split scenes across them
    if account_id is None and parallel_accounts and _shared_tracker is None and len(scene_ids) > 1:
        usable_accs = [aid for aid in list_flow_account_ids(only_usable=True) if not flow_browser_busy(str(aid))]
        if len(usable_accs) > 1:
            shards = shard_scenes_across_accounts(scene_ids, usable_accs)
            if len(shards) > 1:
                conn = get_db()
                proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
                conn.close()
                if proj:
                    ar = proj["aspect_ratio"] or "9:16"
                    total_steps = len(scene_ids) * (2 if gen_mode == "both" else 1)
                    tracker.start(
                        f"Dự án [{proj['title'][:28]}] · Song Song {len(shards)} Tài Khoản × Lô {parallel_window} Cảnh ({len(scene_ids)} cảnh · {ar})",
                        total_steps,
                    )
                    tracker.log(
                        f"⚡ [ĐA LUỒNG ĐA TÀI KHOẢN] Chia {len(scene_ids)} cảnh cho {len(shards)} tài khoản Google Flow chạy đồng thời: "
                        + ", ".join(f"TK #{aid} ({len(sids)} cảnh)" for aid, sids in shards.items())
                    )
                    with ThreadPoolExecutor(max_workers=len(shards)) as pool:
                        futs = [
                            pool.submit(
                                run_project_scenes_worker,
                                user_id,
                                project_id,
                                sub_sids,
                                gen_mode,
                                use_first_frame,
                                force_regenerate,
                                aid,
                                parallel_window,
                                False,
                                tracker,
                            )
                            for aid, sub_sids in shards.items()
                        ]
                        for f in as_completed(futs):
                            try:
                                f.result()
                            except Exception as exc:
                                tracker.log(f"⚠️ Lỗi nhánh tài khoản song song: {exc}")
                    assemble_project_video(project_id, tracker=tracker)
                    tracker.finish(True, "✅ Hoàn tất render song song đa tài khoản trên Google Flow ULTRA!")
                    return

    acc = get_active_flow_account_for_user(user_id, account_id)
    if account_id and not acc:
        if _shared_tracker is None:
            tracker.finish(False, f"❌ Không tìm thấy tài khoản Google Flow #{account_id}.")
        return
    if not acc:
        if _shared_tracker is None:
            tracker.finish(False, "❌ Chưa có tài khoản Google Flow ULTRA nào được nạp Cookie!")
        return

    _, pw_cookies = parse_cookies_any_format(acc["cookies_raw"])
    if not pw_cookies:
        if _shared_tracker is None:
            tracker.finish(False, "❌ Cookie trong tài khoản Google Flow không hợp lệ hoặc bị trống.")
        return

    conn = get_db()
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not proj:
        conn.close()
        if _shared_tracker is None:
            tracker.finish(False, f"❌ Không tìm thấy dự án #{project_id}")
        return

    placeholders = ",".join("?" for _ in scene_ids)
    scenes = [
        dict(r)
        for r in conn.execute(
            f"SELECT * FROM scenes WHERE project_id = ? AND id IN ({placeholders}) ORDER BY scene_order ASC",
            [project_id, *scene_ids],
        ).fetchall()
    ]
    conn.close()

    if not scenes:
        if _shared_tracker is None:
            tracker.finish(False, "⚠️ Không có cảnh nào được chọn.")
        return

    aspect_ratio = proj["aspect_ratio"] or "9:16"
    proj_ref_assets = json.loads(proj["reference_assets_json"] or "[]")
    default_ref_path = (PROJECT_ROOT / proj_ref_assets[0]) if proj_ref_assets and (PROJECT_ROOT / proj_ref_assets[0]).exists() else None

    proj_dir = MEDIA_STORAGE_DIR / f"proj_{project_id}"
    proj_dir.mkdir(parents=True, exist_ok=True)

    if _shared_tracker is None:
        total_steps = len(scenes) * (2 if gen_mode == "both" else 1)
        tracker.start(
            f"Dự án [{proj['title'][:28]}] · Tạo {gen_mode.upper()} Song Song (Lô {parallel_window} cảnh · {len(scenes)} cảnh · {aspect_ratio})",
            total_steps,
        )

    browser_lock = _acquire_browser_or_finish(tracker, f"render-project-{project_id}", key=account_key(acc))
    if browser_lock is None:
        return

    with browser_lock:
        try:
            with sync_playwright() as p:
                headless = bool(acc.get("headless", 1))
                context, page = open_persistent_flow_context(
                    p,
                    headless=headless,
                    pw_cookies=pw_cookies,
                    cookies_updated_at=float(acc.get("updated_at") or 0.0),
                    profile_dir=profile_dir_for(acc),
                )

                sniffer = FlowNetworkSniffer()
                page.on("response", sniffer.on_response)

                flow_url = flow_url_for(acc)
                tracker.log(f"🌐 Đang kết nối tài khoản [{acc['label']}] (Persistent Chrome Profile)...")
                page.goto(flow_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(6500)

                if "/about" in page.url or "accounts.google.com" in page.url:
                    tracker.log("⚠️ Phiên Cookie Google Flow chưa đăng nhập hoặc đã hết hạn. Vui lòng chạy `python vf.py flow-login` hoặc mở Tab [🔑 3. Tài Khoản Google Flow] để đăng nhập/dán Cookie mới!")
                    context.close()
                    if _shared_tracker is None:
                        tracker.finish(False, "❌ Cookie hết hạn — Hãy chạy `python vf.py flow-login` hoặc dán Cookie mới.")
                    return

                # If on Google Flow dashboard without a specific /project/ URL, automatically open the first project or create a new one
                if "/project/" not in page.url:
                    proj_link = page.locator("a[href*='/project/']").first
                    if proj_link.count() > 0:
                        proj_link.click(force=True)
                        page.wait_for_timeout(5000)
                    else:
                        new_proj_btn = page.locator("button:has-text('Dự án mới'), button:has-text('New project'), button:has-text('Tạo dự án')").first
                        if new_proj_btn.count() > 0:
                            new_proj_btn.click(force=True)
                            page.wait_for_timeout(5000)
                    if "/project/" in page.url:
                        c_url = get_db()
                        c_url.execute("UPDATE flow_accounts SET project_url = ? WHERE id = ?", (page.url, acc["id"]))
                        c_url.commit()
                        c_url.close()

                # Auto-persist rotated cookies back to DB and flow_cookies.txt so session stays alive
                persist_rotated_cookies(context, acc["id"])
                tracker.log(f"✅ Đã mở Google Flow ULTRA: {page.title()}")

                # STEP 1: PARALLEL IMAGE GENERATION (Nano Banana 2.1 - 0 credits) WITH REFERENCE IMAGE
                if gen_mode in ("image", "both"):
                    locked_img_model = _configure_flow_settings_dynamic(
                        page, media_type="image", aspect_ratio=aspect_ratio, fixed_model_name="Nano Banana"
                    ) or "Nano Banana 2.1"
                    tracker.log(f"🔒 [KHÓA MODEL HÌNH ẢNH CỐ ĐỊNH]: {locked_img_model} · Chế độ Bắn Song Song {parallel_window} cảnh/lô · {aspect_ratio} · x1")
                    known_imgs = set(_extract_all_image_urls(page))

                    todo_img_scenes: List[dict] = []
                    for sc in scenes:
                        if len(scenes) > 1 and not force_regenerate and sc.get("first_frame_relpath") and (PROJECT_ROOT / sc["first_frame_relpath"]).exists():
                            tracker.log(f"⏭️ [Cảnh #{sc['scene_order']:02d}] Đã có sẵn ảnh First-Frame, bỏ qua.")
                            tracker.completed_steps += 1
                        else:
                            todo_img_scenes.append(sc)

                    total_img_waves = (len(todo_img_scenes) + parallel_window - 1) // parallel_window
                    for w_idx in range(0, len(todo_img_scenes), parallel_window):
                        wave = todo_img_scenes[w_idx : w_idx + parallel_window]
                        wave_num = (w_idx // parallel_window) + 1
                        wave_lbl = ", ".join(f"#{s['scene_order']:02d}" for s in wave)
                        tracker.log(f"⚡ [Lô Ảnh Song Song {wave_num}/{total_img_waves}] Đang bắn liên hoàn {len(wave)} cảnh ({wave_lbl})...")

                        for sc in wave:
                            ref_rel = sc.get("ref_image_relpath") or ""
                            ref_file = (PROJECT_ROOT / ref_rel) if ref_rel and (PROJECT_ROOT / ref_rel).exists() else default_ref_path
                            _submit_scene_to_flow_composer(page, sc, "image", ref_file, sniffer, tracker)

                        pending_imgs = list(wave)
                        t0 = time.time()
                        timeout_img = 120 + 15 * len(wave)
                        while pending_imgs and time.time() - t0 < timeout_img:
                            page.wait_for_timeout(4500)
                            cur_imgs = _extract_all_image_urls(page)
                            new_imgs = [u for u in cur_imgs if u not in known_imgs]
                            if not new_imgs:
                                continue
                            # Wait until all images in wave finish or no active spinners remain so top-to-bottom order is stable
                            rendering_cnt = _count_rendering_cards_on_page(page)
                            if len(new_imgs) < len(pending_imgs) and rendering_cnt > 0 and time.time() - t0 < timeout_img - 15:
                                continue
                            n_take = min(len(pending_imgs), len(new_imgs))
                            # Newest images are at the top of the gallery (index 0), so reverse top `n_take` to match submission order
                            ordered_urls = list(reversed(new_imgs[:n_take]))
                            for sc, img_url in zip(list(pending_imgs[:n_take]), ordered_urls):
                                known_imgs.add(img_url)
                                sc_id, sc_order = int(sc["id"]), int(sc["scene_order"])
                                resp = context.request.get(img_url, timeout=45000)
                                if resp.ok and len(resp.body()) > 4000:
                                    out_img = proj_dir / f"scene_{sc_id}_first_frame.jpg"
                                    out_img.write_bytes(resp.body())
                                    rel_out = out_img.relative_to(PROJECT_ROOT).as_posix()
                                    c2 = get_db()
                                    c2.execute(
                                        "UPDATE scenes SET first_frame_relpath = ?, status = CASE WHEN video_clip_relpath != '' THEN 'completed' ELSE 'image_ready' END, updated_at = ? WHERE id = ?",
                                        (rel_out, time.time(), sc_id),
                                    )
                                    c2.commit()
                                    c2.close()
                                    tracker.log(f"🎉 [Cảnh #{sc_order:02d}] Đã lưu ảnh First-Frame song song ({len(resp.body()) // 1024} KB)!")
                                    pending_imgs.remove(sc)
                                    tracker.completed_steps += 1
                        for sc in pending_imgs:
                            tracker.log(f"⚠️ [Cảnh #{sc['scene_order']:02d}] Hết thời gian chờ tạo ảnh.")
                            tracker.completed_steps += 1
                        persist_rotated_cookies(context, acc["id"])

                # STEP 2: PARALLEL VIDEO GENERATION (Veo 720p - Fire-and-Collect) WITH REFERENCE IMAGE
                if gen_mode in ("video", "both"):
                    locked_vid_model = _configure_flow_settings_dynamic(
                        page, media_type="video", aspect_ratio=aspect_ratio, use_frames_mode=False, fixed_model_name="Omni 1.2 Flash"
                    ) or "Omni 1.2 Flash (Veo 720p)"
                    tracker.log(
                        f"🔒 [KHÓA MODEL VIDEO CỐ ĐỊNH]: {locked_vid_model} · Chế độ Bắn Song Song {parallel_window} cảnh/lô · Thành phần Tham Chiếu · {aspect_ratio} · 720p · x1"
                    )
                    existing_vids = _extract_all_video_urls_on_page(page, max_cards=max(15, parallel_window * 3))
                    known_vids = {v["src"] for v in existing_vids if v.get("src")}

                    todo_vid_scenes: List[dict] = []
                    for sc in scenes:
                        sc_id = int(sc["id"])
                        sc_order = int(sc["scene_order"])
                        c_sc = get_db()
                        fresh_row = c_sc.execute("SELECT * FROM scenes WHERE id = ?", (sc_id,)).fetchone()
                        c_sc.close()
                        fresh_sc = dict(fresh_row) if fresh_row else dict(sc)

                        if len(scenes) > 1 and not force_regenerate and fresh_sc.get("video_clip_relpath") and (PROJECT_ROOT / fresh_sc["video_clip_relpath"]).exists():
                            tracker.log(f"⏭️ [Cảnh #{sc_order:02d}] Đã có sẵn video `{fresh_sc['video_clip_relpath']}`, bỏ qua.")
                            tracker.completed_steps += 1
                        else:
                            todo_vid_scenes.append(fresh_sc)

                    total_waves = (len(todo_vid_scenes) + parallel_window - 1) // parallel_window
                    for w_idx in range(0, len(todo_vid_scenes), parallel_window):
                        wave = todo_vid_scenes[w_idx : w_idx + parallel_window]
                        wave_num = (w_idx // parallel_window) + 1
                        wave_lbl = ", ".join(f"#{s['scene_order']:02d}" for s in wave)
                        tracker.log(
                            f"⚡ [Lô Video Song Song {wave_num}/{total_waves}] Đang bắn liên hoàn {len(wave)} cảnh ({wave_lbl}) lên cụm GPU Google Flow Veo..."
                        )

                        # PHASE 1: Rapid-Fire Submit all scenes in the parallel wave (~3-4s per scene)
                        for sc in wave:
                            ff_rel = sc.get("first_frame_relpath") or ""
                            ref_rel = sc.get("ref_image_relpath") or ""
                            attach_img = None
                            if ref_rel and (PROJECT_ROOT / ref_rel).exists():
                                attach_img = PROJECT_ROOT / ref_rel
                            elif use_first_frame and ff_rel and (PROJECT_ROOT / ff_rel).exists():
                                attach_img = PROJECT_ROOT / ff_rel
                            elif default_ref_path and default_ref_path.exists():
                                attach_img = default_ref_path

                            _submit_scene_to_flow_composer(page, sc, "video", attach_img, sniffer, tracker)

                        # PHASE 2: Concurrent Poll & Collect all scenes in the wave as they render in parallel
                        pending_map: Dict[int, dict] = {int(sc["id"]): sc for sc in wave}
                        t0 = time.time()
                        wave_timeout = 240 + 25 * max(0, len(wave) - 1)
                        idle_render_streaks = 0

                        while pending_map and time.time() - t0 < wave_timeout:
                            page.wait_for_timeout(6000)
                            if page.is_closed():
                                raise RuntimeError("Trình duyệt Google Flow đã bị đóng giữa chừng khi đang render song song.")
                            if "/about" in page.url or "accounts.google.com" in page.url:
                                raise RuntimeError("Phiên Google Flow bị đăng xuất khi đang render song song.")

                            # Remove any scene that Google Flow explicitly reported as FAILED/FILTERED in network RPC
                            for fail_sid, fail_reason in list(sniffer.failed_scenes.items()):
                                if fail_sid in pending_map:
                                    f_sc = pending_map.pop(fail_sid)
                                    tracker.log(f"⚠️ [Cảnh #{f_sc['scene_order']:02d}] Google Flow báo lỗi render ({fail_reason}).")
                                    tracker.completed_steps += 1

                            if not pending_map:
                                break

                            rendering_cnt = _count_rendering_cards_on_page(page)
                            if rendering_cnt == 0 and time.time() - t0 > 18:
                                idle_render_streaks += 1
                            else:
                                idle_render_streaks = 0

                            cur_cards = _extract_all_video_urls_on_page(page, max_cards=max(15, len(wave) * 3))
                            unclaimed_cards = [c for c in cur_cards if c.get("src") and c["src"] not in known_vids]

                            all_settled = (
                                len(unclaimed_cards) >= len(pending_map)
                                or len(pending_map) == 1
                                or idle_render_streaks >= 2
                                or (time.time() - t0 >= wave_timeout - 15)
                            )

                            pending_list = [sc for sc in wave if int(sc["id"]) in pending_map]
                            matched_urls = match_completed_cards_to_scenes(
                                pending_scenes=pending_list,
                                unclaimed_cards=unclaimed_cards,
                                sniffer=sniffer,
                                all_wave_settled=all_settled,
                            )

                            elapsed = int(time.time() - t0)
                            rem_lbl = ", ".join(f"#{s['scene_order']:02d}" for s in pending_list)
                            tracker.log(
                                f"   ⏳ [Lô {wave_num}/{total_waves}] Đang render song song {len(pending_map)} cảnh ({rem_lbl})... "
                                f"({elapsed}s · Đang xoay: {rendering_cnt} thẻ · Mới xong: {len(unclaimed_cards)} clip)"
                            )

                            saved_any_in_tick = False
                            for sid, v_url in matched_urls.items():
                                sc_obj = pending_map.get(sid)
                                if not sc_obj:
                                    continue
                                known_vids.add(v_url)
                                if _save_completed_scene_video(context, proj_dir, sc_obj, v_url, force_regenerate, len(scenes), tracker):
                                    pending_map.pop(sid, None)
                                    tracker.completed_steps += 1
                                    saved_any_in_tick = True

                            if saved_any_in_tick:
                                assemble_project_video(project_id)

                        for sid, leftover_sc in list(pending_map.items()):
                            tracker.log(f"⚠️ [Cảnh #{leftover_sc['scene_order']:02d}] Hết thời gian chờ render video trong lô song song.")
                            tracker.completed_steps += 1

                        persist_rotated_cookies(context, acc["id"])

                persist_rotated_cookies(context, acc["id"])
                context.close()

            if _shared_tracker is None:
                assemble_project_video(project_id, tracker=tracker)
                tracker.finish(True, "✅ Hoàn tất toàn bộ tác vụ song song trên Google Flow ULTRA!")
        except Exception as e:
            if _shared_tracker is None:
                tracker.finish(False, f"❌ Lỗi thực thi Google Flow: {e}")
            else:
                tracker.log(f"❌ Lỗi trên tài khoản #{acc.get('id')}: {e}")


def run_quick_playground_worker(user_id: int, creation_id: int) -> None:
    """Generate a standalone single Image or Video in the Quick Playground."""
    from playwright.sync_api import sync_playwright

    tracker = get_user_tracker(user_id)
    acc = get_active_flow_account_for_user(user_id)
    if not acc:
        tracker.finish(False, "❌ Chưa cấu hình tài khoản Google Flow ULTRA.")
        return

    _, pw_cookies = parse_cookies_any_format(acc["cookies_raw"])
    conn = get_db()
    item = conn.execute("SELECT * FROM quick_creations WHERE id = ?", (creation_id,)).fetchone()
    conn.close()
    if not item:
        return

    mtype = item["media_type"]  # 'image' | 'video'
    ar = item["aspect_ratio"] or "9:16"
    prompt = item["prompt"]
    ref_rel = item["ref_image_relpath"]
    ref_path = (PROJECT_ROOT / ref_rel) if ref_rel and (PROJECT_ROOT / ref_rel).exists() else None

    quick_dir = MEDIA_STORAGE_DIR / "quick_playground"
    quick_dir.mkdir(parents=True, exist_ok=True)

    tracker.start(f"Tạo nhanh {mtype.upper()} ({ar}): {prompt[:40]}...", total_steps=1)

    browser_lock = _acquire_browser_or_finish(tracker, "quick-playground", key=account_key(acc))
    if browser_lock is None:
        return

    with browser_lock:
        try:
            with sync_playwright() as p:
                headless = bool(acc.get("headless", 1))
                context, page = open_persistent_flow_context(
                    p,
                    headless=headless,
                    pw_cookies=pw_cookies,
                    cookies_updated_at=float(acc.get("updated_at") or 0.0),
                    profile_dir=profile_dir_for(acc),
                )

                page.goto(flow_url_for(acc), wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(6500)
                persist_rotated_cookies(context, acc["id"])

                _configure_flow_settings_dynamic(page, media_type=mtype, aspect_ratio=ar, use_frames_mode=bool(ref_path))
                if mtype == "image":
                    known = set(_extract_all_image_urls(page))
                else:
                    known = {v["src"] for v in _extract_all_video_urls_on_page(page) if v.get("src")}

                if ref_path:
                    tracker.log(f"📎 Đính kèm ảnh tham chiếu `{ref_path.name}`...")
                    _attach_reference_image_if_present(page, ref_path)

                pbox = page.locator('div[contenteditable="true"]').first
                pbox.click()
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
                pbox.fill(prompt.split("--ar")[0].strip())
                page.wait_for_timeout(500)

                sbtn = page.locator('button[aria-label="Bắt đầu tạo"]').first
                if sbtn.count() > 0:
                    sbtn.click()
                else:
                    page.keyboard.press("Enter")

                t0 = time.time()
                timeout_s = 120 if mtype == "image" else 240
                saved_rel = ""
                while time.time() - t0 < timeout_s:
                    page.wait_for_timeout(6000)
                    if mtype == "image":
                        cur = _extract_all_image_urls(page)
                        new_urls = [u for u in cur if u not in known]
                    else:
                        cur = _extract_all_video_urls_on_page(page)
                        new_urls = [v["src"] for v in cur if v.get("src") and v["src"] not in known]

                    if new_urls:
                        dl = context.request.get(new_urls[0], timeout=60000)
                        if dl.ok and len(dl.body()) > 4000:
                            ext = "jpg" if mtype == "image" else "mp4"
                            out_f = quick_dir / f"quick_{creation_id}.{ext}"
                            out_f.write_bytes(dl.body())
                            saved_rel = out_f.relative_to(PROJECT_ROOT).as_posix()
                            break

                persist_rotated_cookies(context, acc["id"])
                context.close()

            c2 = get_db()
            if saved_rel:
                c2.execute("UPDATE quick_creations SET output_relpath = ?, status = 'completed' WHERE id = ?", (saved_rel, creation_id))
                tracker.completed_steps = 1
                tracker.finish(True, f"🎉 Đã tạo xong {mtype.upper()} tại `{saved_rel}`!")
            else:
                c2.execute("UPDATE quick_creations SET status = 'error' WHERE id = ?", (creation_id,))
                tracker.finish(False, "⚠️ Hết thời gian chờ tạo media.")
            c2.commit()
            c2.close()
        except Exception as e:
            tracker.finish(False, f"❌ Lỗi Quick Playground: {e}")


def _ffmpeg_error_tail(exc: BaseException) -> str:
    if isinstance(exc, subprocess.CalledProcessError):
        raw = exc.stderr or b""
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
        text = " ".join(text.split())
        return text[-300:] or f"mã thoát {exc.returncode}"
    if isinstance(exc, subprocess.TimeoutExpired):
        return "quá thời gian chờ"
    return str(exc)[-300:]


def assemble_project_video(
    project_id: int,
    tracker: Optional[UserJobTracker] = None,
    speed_override: Optional[float] = None,
    issues: Optional[List[str]] = None,
) -> Optional[str]:
    """Dynamically speed-up each scene clip by `speed_multiplier` (default 1.55x), trim to `duration_sec`, and merge.

    Scenes whose clip cannot be processed by ffmpeg are skipped but reported: appended to `issues` (when given) and
    logged on `tracker`, instead of silently disappearing from the master video."""
    def _note(msg: str) -> None:
        if issues is not None:
            issues.append(msg)
        if tracker:
            tracker.log(msg)

    conn = get_db()
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    scenes = conn.execute(
        "SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order ASC",
        (project_id,),
    ).fetchall()
    conn.close()
    if not proj or not scenes:
        return None

    proj_dict = dict(proj)
    speed = float(speed_override or proj_dict.get("speed_multiplier") or 1.55)
    speed = max(0.5, min(2.5, round(speed, 2)))

    ar = proj["aspect_ratio"] or "9:16"
    if ar == "16:9":
        w, h = 1280, 720
    elif ar == "1:1":
        w, h = 1080, 1080
    else:
        w, h = 720, 1280

    proj_dir = MEDIA_STORAGE_DIR / f"proj_{project_id}"
    trim_dir = proj_dir / "_trimmed"
    trim_dir.mkdir(parents=True, exist_ok=True)

    trimmed_files: List[Path] = []
    voice_dir = proj_dir / "elevenlabs_voices"
    for sc in scenes:
        rel = sc["video_clip_relpath"]
        if not rel:
            continue
        raw_silent_cand = voice_dir / f"scene_{sc['id']}_raw_silent.mp4"
        src = raw_silent_cand if raw_silent_cand.exists() and raw_silent_cand.stat().st_size > 5000 else (PROJECT_ROOT / rel)
        if not src.exists() or src.stat().st_size < 5000:
            continue
        dur = max(0.5, float(sc["duration_sec"] or 4.0))
        t_out = trim_dir / f"trim_{sc['scene_order']:03d}_{sc['id']}_spd{int(speed*100)}.mp4"

        fitted_wav = voice_dir / f"scene_{sc['scene_order']:02d}_fitted.wav"
        vf_str = f"setpts=PTS/{speed:.2f},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=24"
        if fitted_wav.exists() and fitted_wav.stat().st_size > 1000:
            cmd_voiced = [
                "ffmpeg", "-y",
                "-i", str(src),
                "-i", str(fitted_wav),
                "-t", f"{dur:.2f}",
                "-vf", vf_str,
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                "-shortest",
                str(t_out),
            ]
            try:
                subprocess.run(cmd_voiced, capture_output=True, check=True, timeout=45)
            except Exception as exc:
                _note(f"⚠️ Cảnh #{sc['scene_order']} (id {sc['id']}): ffmpeg lỗi khi ghép giọng đọc: {_ffmpeg_error_tail(exc)}")
        else:
            # Apply speed-up filter (setpts=PTS/speed for video, atempo=speed for audio) and trim to target duration_sec
            cmd = [
                "ffmpeg", "-y",
                "-i", str(src),
                "-t", f"{dur:.2f}",
                "-vf", vf_str,
                "-af", f"atempo={speed:.2f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                "-c:a", "aac", "-ar", "44100", "-ac", "2",
                str(t_out),
            ]
            try:
                subprocess.run(cmd, capture_output=True, check=True, timeout=45)
            except Exception:
                cmd_no_aud = [
                    "ffmpeg", "-y",
                    "-i", str(src),
                    "-t", f"{dur:.2f}",
                    "-vf", vf_str,
                    "-an",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                    str(t_out),
                ]
                try:
                    subprocess.run(cmd_no_aud, capture_output=True, check=True, timeout=45)
                except Exception as exc:
                    _note(f"⚠️ Cảnh #{sc['scene_order']} (id {sc['id']}): ffmpeg lỗi khi tăng tốc/cắt clip: {_ffmpeg_error_tail(exc)}")
        if t_out.exists() and t_out.stat().st_size > 1000:
            trimmed_files.append(t_out)

    if not trimmed_files:
        return None

    # Concatenate trimmed clips
    concat_txt = trim_dir / "concat.txt"
    concat_txt.write_text(
        "\n".join(f"file '{f.resolve().as_posix()}'" for f in trimmed_files) + "\n",
        encoding="utf-8",
    )
    merged_out = proj_dir / "merged_master.mp4"
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                str(merged_out),
            ],
            capture_output=True,
            check=True,
            timeout=60,
        )
        rel_merged = merged_out.relative_to(PROJECT_ROOT).as_posix()
        c2 = get_db()
        c2.execute("UPDATE projects SET merged_video_relpath = ?, speed_multiplier = ?, updated_at = ? WHERE id = ?",
                   (rel_merged, speed, time.time(), project_id))
        c2.commit()
        c2.close()
        if tracker:
            tracker.log(f"🎞️ Đã tăng tốc {speed:.2f}x và ghép {len(trimmed_files)} cảnh thành video hoàn chỉnh ({w}x{h})!")
        return rel_merged
    except Exception as e:
        _note(f"⚠️ Lỗi khi ghép video: {_ffmpeg_error_tail(e)}")
        return None


def run_cleanup_flow_cloud_worker(user_id: int) -> None:
    """Backup any remaining media on Google Flow cloud and delete all images, videos,
    uploaded files, and empty Trash on the Google Flow project via the user's cookie."""
    from playwright.sync_api import sync_playwright

    tracker = get_user_tracker(user_id)
    acc = get_active_flow_account_for_user(user_id)
    if not acc:
        tracker.start("Dọn sạch & Xóa toàn bộ ảnh/video trên Google Flow", 1)
        tracker.finish(False, "❌ Chưa có Cookie Google Flow.")
        return

    _, pw_cookies = parse_cookies_any_format(acc["cookies_raw"])
    cloud_backup_dir = PROJECT_ROOT / "SAVED_GOOGLE_FLOW_MEDIA" / "Tat_Ca_Tu_Google_Flow_Cloud"
    cloud_backup_dir.mkdir(parents=True, exist_ok=True)

    tracker.start("Sao lưu & Xóa toàn bộ Ảnh/Video/Tệp tải lên trên Google Flow ULTRA", 5)

    def _delete_cards_in_tab(page, tab_name: str) -> int:
        deleted = 0
        for _ in range(80):
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(600)
            more_btns = page.locator('button[aria-label="Tuỳ chọn khác"], button[aria-label="More options"]')
            if more_btns.count() == 0:
                break
            try:
                more_btns.first.click(force=True, timeout=4000)
                page.wait_for_timeout(600)
                menu_items = page.locator('.cdk-overlay-container [role="menuitem"]')
                clicked = False
                for i in range(menu_items.count()):
                    it = menu_items.nth(i)
                    txt = (it.inner_text() or "").strip().lower()
                    if any(k in txt for k in ["chuyển vào thùng rác", "xoá vĩnh viễn", "xóa vĩnh viễn", "xoá", "xóa", "delete", "move to trash"]) and "xem trong" not in txt:
                        it.click(force=True, timeout=3000)
                        clicked = True
                        deleted += 1
                        tracker.log(f"🗑️ [{tab_name}] Đã xóa mục #{deleted} ({txt.replace(chr(10), ' ')})")
                        break
                if not clicked:
                    page.keyboard.press("Escape")
                    break
                page.wait_for_timeout(700)
                # Confirm dialog if present
                c_btns = page.locator('mat-dialog-container button, [role="dialog"] button')
                for i in range(c_btns.count()):
                    cb = c_btns.nth(i)
                    ctxt = (cb.inner_text() or "").strip().lower()
                    if any(k in ctxt for k in ["xoá", "xóa", "delete", "xác nhận", "confirm", "đồng ý"]):
                        cb.click(force=True, timeout=3000)
                        page.wait_for_timeout(700)
                        break
            except Exception:
                page.keyboard.press("Escape")
                page.wait_for_timeout(400)
        return deleted

    browser_lock = _acquire_browser_or_finish(tracker, "cleanup-flow-cloud", key=account_key(acc))
    if browser_lock is None:
        return

    with browser_lock:
        try:
            with sync_playwright() as p:
                headless = bool(acc.get("headless", 1))
                context, page = open_persistent_flow_context(
                    p,
                    headless=headless,
                    pw_cookies=pw_cookies,
                    cookies_updated_at=float(acc.get("updated_at") or 0.0),
                    profile_dir=profile_dir_for(acc),
                )

                flow_url = flow_url_for(acc)
                tracker.log(f"🌐 Đang mở dự án Google Flow: {flow_url}")
                page.goto(flow_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(6500)

                if "/about" in page.url or "accounts.google.com" in page.url:
                    context.close()
                    tracker.finish(False, "❌ Cookie Google Flow đã hết hạn xoay vòng (2 giờ). Hãy chạy `python vf.py flow-login` hoặc dán lại Cookie mới!")
                    return

                persist_rotated_cookies(context, acc["id"])

                # Step 1: Backup any remaining visible media
                tracker.log("📥 Bước 1/4: Kiểm tra và tải sao lưu mọi ảnh/video còn trên Google Flow về SAVED_GOOGLE_FLOW_MEDIA...")
                media_list = page.evaluate("""() => {
                    const out = [];
                    document.querySelectorAll('video').forEach(v => {
                        const s = v.currentSrc || v.src;
                        if (s && !s.startsWith('blob:')) out.push({type:'video', url:s});
                    });
                    document.querySelectorAll('img').forEach(i => {
                        const s = i.currentSrc || i.src;
                        if (s && (s.includes('/asb/') || s.includes('fife'))) out.push({type:'image', url:s});
                    });
                    return out;
                }""")
                seen = set()
                for idx, m in enumerate(media_list):
                    u = m["url"]
                    if u in seen:
                        continue
                    seen.add(u)
                    ext = ".mp4" if m["type"] == "video" else ".jpg"
                    f_out = cloud_backup_dir / f"cloud_{m['type']}_{idx+1:02d}{ext}"
                    if not f_out.exists():
                        try:
                            r = context.request.get(u, timeout=30000)
                            if r.ok and len(r.body()) > 1000:
                                f_out.write_bytes(r.body())
                        except Exception:
                            pass
                tracker.completed_steps = 1

                # Step 2: Delete all in 'Tất cả nội dung nghe nhìn'
                tracker.log("🗑️ Bước 2/4: Đang xóa toàn bộ Hình ảnh & Video đã tạo trong dự án...")
                n1 = _delete_cards_in_tab(page, "Tất cả nội dung")
                tracker.completed_steps = 2

                # Step 3: Delete all in 'Tệp tải lên' (Uploaded Reference Images)
                tracker.log("🗑️ Bước 3/4: Đang xóa toàn bộ Hình ảnh tham chiếu trong mục [Tệp tải lên]...")
                up_tab = page.locator('text="Tệp tải lên"').first
                if up_tab.count() > 0:
                    up_tab.click(force=True)
                    page.wait_for_timeout(2000)
                    n2 = _delete_cards_in_tab(page, "Tệp tải lên")
                else:
                    n2 = 0
                tracker.completed_steps = 3

                # Step 4: Empty Trash ('Thùng rác')
                tracker.log("🗑️ Bước 4/4: Đang dọn sạch vĩnh viễn mục [Thùng rác]...")
                tr_tab = page.locator('text="Thùng rác"').first
                if tr_tab.count() > 0:
                    tr_tab.click(force=True)
                    page.wait_for_timeout(2000)
                    empty_btn = page.locator('button:has-text("Dọn sạch"), button:has-text("Xoá tất cả"), button:has-text("Xóa tất cả"), button:has-text("Empty")')
                    if empty_btn.count() > 0:
                        empty_btn.first.click(force=True)
                        page.wait_for_timeout(1000)
                        c_btns = page.locator('.cdk-overlay-container button')
                        for i in range(c_btns.count()):
                            cb = c_btns.nth(i)
                            ctxt = (cb.inner_text() or "").strip().lower()
                            if any(k in ctxt for k in ["xoá", "xóa", "delete", "xác nhận", "dọn"]):
                                cb.click(force=True)
                                page.wait_for_timeout(1500)
                                break
                    else:
                        _delete_cards_in_tab(page, "Thùng rác")
                tracker.completed_steps = 5

                shot_path = PROJECT_ROOT / "SAVED_GOOGLE_FLOW_MEDIA" / "flow_cleaned_verification.png"
                page.screenshot(path=str(shot_path))
                persist_rotated_cookies(context, acc["id"])
                context.close()
                tracker.finish(True, f"✅ HOÀN TẤT! Đã xóa sạch toàn bộ {n1 + n2} Hình ảnh, Video & Tệp tải lên trên Google Flow và dọn sạch Thùng rác!")
        except Exception as e:
            tracker.finish(False, f"❌ Lỗi khi xóa trên Google Flow: {e}")


_EXPRESSIVE_TAGS_CYCLE = [
    "[excited gasp] [exclaims]",
    "[chuckles] [excitedly]",
    "[cheerfully] [chuckles]",
    "[excited gasp] [exclaims]",
    "[cheerfully] [chuckles]",
    "[sighs] [exclaims]",
    "[giggles] [excitedly]",
    "[exclaims] [chuckles]",
    "[laughs] [shouting]",
]


def _ensure_expressive_tags(text: str, idx: int) -> str:
    """Ensure every scene voiceover includes ElevenLabs v3 expressive audio tags."""
    clean = (text or "").strip()
    if not clean:
        return ""
    if "[" in clean and "]" in clean:
        return clean
    tag_prefix = _EXPRESSIVE_TAGS_CYCLE[idx % len(_EXPRESSIVE_TAGS_CYCLE)]
    return f"{tag_prefix} {clean}"


def _probe_audio_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def run_elevenlabs_voice_worker(
    user_id: int,
    project_id: int,
    api_key_override: str = "",
    voice_id_override: str = "",
) -> None:
    """Generate ElevenLabs v3 expressive voiceovers for ANY project in the database,
    time-fit each voiceover to its scene duration_sec, mux into each scene clip at the project's
    speed_multiplier, and assemble the final voiced merged_master.mp4."""
    import os
    import shutil
    import requests
    from vforge.core.database import load_dotenv_file

    load_dotenv_file()
    tracker = get_user_tracker(user_id)

    api_key = (api_key_override or os.environ.get("ELEVENLABS_API_KEY") or "").strip()
    voice_id = (voice_id_override or os.environ.get("ELEVENLABS_VOICE_ID") or "pNInz6obpgDQGcFmaJgB").strip()
    model_id = (os.environ.get("ELEVENLABS_MODEL_ID") or "eleven_v3").strip()

    if not api_key:
        tracker.start("Tạo Giọng Đọc Biểu Cảm ElevenLabs v3", 1)
        tracker.finish(False, "❌ Thiếu ELEVENLABS_API_KEY trong file .env hoặc trên giao diện!")
        return

    conn = get_db()
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not proj:
        conn.close()
        tracker.finish(False, f"❌ Không tìm thấy dự án #{project_id}")
        return

    scenes = conn.execute(
        "SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order ASC, id ASC",
        (project_id,),
    ).fetchall()
    conn.close()

    if not scenes:
        tracker.finish(False, "⚠️ Dự án chưa có cảnh nào.")
        return

    p_dict = dict(proj)
    speed = max(0.5, min(2.5, float(p_dict.get("speed_multiplier") or 1.55)))
    ar = p_dict.get("aspect_ratio") or "9:16"
    w, h = (720, 1280) if ar in ("9:16", "3:4") else ((1280, 720) if ar in ("16:9", "4:3") else (1080, 1080))

    proj_dir = MEDIA_STORAGE_DIR / f"proj_{project_id}"
    voice_dir = proj_dir / "elevenlabs_voices"
    trim_dir = proj_dir / "trimmed_voiced"
    voice_dir.mkdir(parents=True, exist_ok=True)
    trim_dir.mkdir(parents=True, exist_ok=True)

    tracker.start(f"🎙️ ElevenLabs v3 Expressive Voiceover + Mux Video ({len(scenes)} cảnh · Tốc độ {speed:.2f}x)", len(scenes) + 1)

    voiced_clips: List[Path] = []
    fitted_wavs: List[Path] = []

    try:
        for idx, sc in enumerate(scenes):
            sc_id = sc["id"]
            sc_order = sc["scene_order"]
            dur = max(1.5, float(sc["duration_sec"] or 4.0))
            raw_vo = (sc["voiceover_vi"] or sc["description_vi"] or "").strip()
            expressive_vo = _ensure_expressive_tags(raw_vo, idx)

            if expressive_vo != raw_vo:
                c_up = get_db()
                c_up.execute("UPDATE scenes SET voiceover_vi = ?, updated_at = ? WHERE id = ?", (expressive_vo, time.time(), sc_id))
                c_up.commit()
                c_up.close()

            tracker.log(f"🎙️ [Cảnh #{sc_order:02d}] Đang gọi ElevenLabs ({model_id}): {expressive_vo}")
            url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
            headers = {
                "xi-api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            }
            payload = {
                "text": expressive_vo,
                "model_id": model_id,
                "voice_settings": {
                    "stability": 0.30,
                    "similarity_boost": 0.80,
                    "style": 0.65,
                    "use_speaker_boost": True,
                },
            }
            resp = requests.post(url, headers=headers, json=payload, timeout=45)
            if not resp.ok:
                tracker.finish(False, f"❌ Lỗi ElevenLabs API ở Cảnh #{sc_order:02d} ({resp.status_code}): {resp.text[:160]}")
                return

            raw_mp3 = voice_dir / f"scene_{sc_order:02d}_elevenlabs_v3_raw.mp3"
            raw_mp3.write_bytes(resp.content)

            # Trim silence and fit to exact scene duration
            trimmed_wav = voice_dir / f"scene_{sc_order:02d}_trimmed.wav"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(raw_mp3),
                    "-af", "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-42dB",
                    "-ar", "44100", "-ac", "2", str(trimmed_wav),
                ],
                capture_output=True, check=True,
            )
            raw_dur = _probe_audio_duration(trimmed_wav)
            usable_slot = max(1.0, dur - 0.12)
            if raw_dur > usable_slot:
                tempo = min(1.85, max(1.0, raw_dur / usable_slot))
            elif raw_dur < usable_slot * 0.72:
                tempo = max(0.92, raw_dur / (usable_slot * 0.82))
            else:
                tempo = 1.0

            fitted_wav = voice_dir / f"scene_{sc_order:02d}_fitted.wav"
            af_chain = f"atempo={tempo:.3f},loudnorm=I=-14:TP=-1.0:LRA=9,apad=whole_dur={dur:.3f}"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(trimmed_wav),
                    "-af", af_chain, "-t", f"{dur:.3f}",
                    "-ar", "44100", "-ac", "2", str(fitted_wav),
                ],
                capture_output=True, check=True,
            )
            fitted_wavs.append(fitted_wav)
            tracker.log(f"   🎚️ Đã khớp thời lượng Cảnh #{sc_order:02d}: gốc {raw_dur:.2f}s -> tempo {tempo:.2f}x -> chuẩn {dur:.2f}s")

            # If scene has a video clip, mux the fitted voiceover into the scene clip at `speed`x
            vc_rel = sc["video_clip_relpath"] or ""
            src_clip = (PROJECT_ROOT / vc_rel) if vc_rel and (PROJECT_ROOT / vc_rel).exists() else (proj_dir / f"scene_{sc_id}_clip.mp4")
            if src_clip.exists() and src_clip.stat().st_size > 5000:
                raw_silent = voice_dir / f"scene_{sc_id}_raw_silent.mp4"
                if not raw_silent.exists():
                    shutil.copy2(src_clip, raw_silent)

                voiced_clip = trim_dir / f"voiced_scene_{sc_order:02d}_{sc_id}.mp4"
                vf_str = f"setpts=PTS/{speed:.2f},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=24"
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-i", str(raw_silent), "-i", str(fitted_wav),
                        "-t", f"{dur:.2f}", "-vf", vf_str,
                        "-map", "0:v:0", "-map", "1:a:0",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                        "-shortest", str(voiced_clip),
                    ],
                    capture_output=True, check=True,
                )
                shutil.copy2(voiced_clip, src_clip)
                voiced_clips.append(voiced_clip)

            tracker.completed_steps = idx + 1

        # Save combined voiceover MP3
        if fitted_wavs:
            wav_concat = voice_dir / "concat_wavs.txt"
            wav_concat.write_text("\n".join(f"file '{wf.resolve().as_posix()}'" for wf in fitted_wavs) + "\n", encoding="utf-8")
            full_vo_mp3 = proj_dir / "full_voiceover_elevenlabs_v3.mp3"
            subprocess.run(
                ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(wav_concat), "-c:a", "libmp3lame", "-b:a", "192k", str(full_vo_mp3)],
                capture_output=True, check=True,
            )

        # Concatenate all voiced scene clips into merged_master.mp4
        if voiced_clips:
            concat_txt = trim_dir / "concat_voiced.txt"
            concat_txt.write_text("\n".join(f"file '{vc.resolve().as_posix()}'" for vc in voiced_clips) + "\n", encoding="utf-8")
            merged_out = proj_dir / "merged_master.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                    "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                    str(merged_out),
                ],
                capture_output=True, check=True,
            )
            rel_merged = merged_out.relative_to(PROJECT_ROOT).as_posix()
            c_m = get_db()
            c_m.execute("UPDATE projects SET merged_video_relpath = ?, updated_at = ? WHERE id = ?", (rel_merged, time.time(), project_id))
            c_m.commit()
            c_m.close()

        tracker.completed_steps = len(scenes) + 1
        tracker.finish(True, f"🎉 Đã tạo xong Giọng Đọc Biểu Cảm ElevenLabs v3 và ghép vào {len(voiced_clips)} cảnh video hoàn chỉnh!")
    except Exception as e:
        tracker.finish(False, f"❌ Lỗi khi tạo/ghép giọng đọc ElevenLabs: {e}")


