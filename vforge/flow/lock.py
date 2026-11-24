"""Cross-process lock around ONE Chrome profile (one lock file per Flow account)."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Dict
from typing import Optional

from vforge.core import database as core_db


FLOW_BROWSER_LOCK_FILE = core_db.MEDIA_STORAGE_DIR / ".flow_browser.lock"  # lock file of the default account (id 1)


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
