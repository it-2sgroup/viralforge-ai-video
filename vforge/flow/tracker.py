"""Per-user job progress/log tracker shared by every Google Flow worker."""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Dict
from typing import List
from typing import Optional

from vforge.core.console import safe_print


class UserJobTracker:
    """Thread-safe per-user job progress and console log tracker."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.status: str = "idle"
        self.task_title: str = ""
        self.total_steps: int = 0
        self.completed_steps: int = 0
        self.logs: List[str] = []
        self.error_count: int = 0  # number of `❌` lines logged since the job started
        self.media_seq: int = 0  # +1 every time a picture / clip is saved: the Studio refreshes the moment it changes
        self.last_asset: dict = {}

    def log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        safe_print(line)
        with self.lock:
            if "❌" in msg:
                self.error_count += 1
            self.logs.append(line)
            if len(self.logs) > 200:
                self.logs = self.logs[-200:]

    def asset_ready(self, scene_order: int, kind: str) -> None:
        """A picture (`image`) or clip (`video`) of a scene was just saved, mirrored to the project folder and recorded."""
        with self.lock:
            self.media_seq += 1
            self.last_asset = {"scene_order": int(scene_order), "kind": kind, "seq": self.media_seq}

    def start(self, title: str, total_steps: int = 1) -> None:
        with self.lock:
            self.status = "running"
            self.task_title = title
            self.total_steps = max(1, total_steps)
            self.completed_steps = 0
            self.error_count = 0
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
                "media_seq": self.media_seq,
                "last_asset": dict(self.last_asset),
                "logs": list(self.logs[-80:]),
            }


_USER_TRACKERS: Dict[int, UserJobTracker] = {}


def tracker_key(user_id: int, account_id: Optional[int] = None):
    """Job trackers are per user, and per account when a specific account is requested (parallel jobs)."""
    return user_id if account_id is None else f"{user_id}:{int(account_id)}"


_TRACKERS_LOCK = threading.Lock()


def get_user_tracker(user_id) -> UserJobTracker:
    with _TRACKERS_LOCK:  # check-then-set must be atomic: two threads must never get two trackers for one key
        if user_id not in _USER_TRACKERS:
            _USER_TRACKERS[user_id] = UserJobTracker()
        return _USER_TRACKERS[user_id]
