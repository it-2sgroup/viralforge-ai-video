"""Regression tests for the cross-process Chrome-profile lock (flow_worker.FlowBrowserLock).

Root cause being guarded: `vf.py gen` and the Web Studio keep-alive daemon are separate processes sharing one
Chrome profile; the daemon used to open it mid-render and silently killed the render browser.

Run: python -m unittest tests.test_flow_browser_lock -v
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from vforge.core import database as core_db  # noqa: E402
from vforge.flow import accounts as flow_accounts, lock as flow_lock  # noqa: E402
from vforge.flow import worker as fw  # noqa: E402


class FlowBrowserLockTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.lock_file = root / ".flow_browser.lock"
        self._orig = flow_lock.FLOW_BROWSER_LOCK_FILE
        flow_lock.FLOW_BROWSER_LOCK_FILE = self.lock_file

        # Isolate from the developer's real DB / cookie file / storage: the rotation test below reaches
        # get_active_flow_account_for_user(), which reads flow_studio.db and flow_cookies.txt.
        storage = root / "studio_storage"
        storage.mkdir()
        db_path = root / "test.db"
        conn = sqlite3.connect(db_path)
        conn.execute(
            """CREATE TABLE flow_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT, owner_user_id INTEGER NOT NULL, label TEXT NOT NULL,
                project_url TEXT NOT NULL, cookies_raw TEXT NOT NULL, cookie_count INTEGER NOT NULL DEFAULT 0,
                is_shared INTEGER NOT NULL DEFAULT 1, headless INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'active', updated_at REAL NOT NULL, profile_dir TEXT NOT NULL DEFAULT '')"""
        )
        cookies = json.dumps([{"name": f"C{i}", "value": f"v{i}", "domain": ".google.com", "path": "/"} for i in range(9)])
        conn.execute(
            "INSERT INTO flow_accounts (owner_user_id, label, project_url, cookies_raw, cookie_count, updated_at) "
            "VALUES (1, 'acc1', 'https://flow.google.com', ?, 9, 1000)",
            (cookies,),
        )
        conn.commit()
        conn.close()

        def _get_db() -> sqlite3.Connection:
            c = sqlite3.connect(db_path)
            c.row_factory = sqlite3.Row
            return c

        self._patches = [
            mock.patch.object(core_db, "get_db", _get_db),
            mock.patch.object(core_db, "PROJECT_ROOT", root),
            mock.patch.object(core_db, "MEDIA_STORAGE_DIR", storage),
            mock.patch.object(flow_accounts, "CHROME_PROFILE_DIR", storage / "chrome_flow_profile"),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        for p in self._patches:
            p.stop()
        flow_lock.FLOW_BROWSER_LOCK_FILE = self._orig
        self._tmp.cleanup()

    def test_acquire_release_cycle(self) -> None:
        lock = fw.FlowBrowserLock("test")
        self.assertTrue(lock.acquire())
        self.assertTrue(self.lock_file.exists())
        self.assertTrue(fw.flow_browser_busy())
        lock.release()
        self.assertFalse(self.lock_file.exists())
        self.assertFalse(fw.flow_browser_busy())

    def test_with_block_raises_busy_when_held_by_other_thread_lock(self) -> None:
        holder = fw.FlowBrowserLock("holder")
        self.assertTrue(holder.acquire())
        try:
            with self.assertRaises(fw.FlowBrowserBusy):
                with fw.FlowBrowserLock("second", timeout=0):
                    pass
        finally:
            holder.release()

    def test_other_process_holding_lock_blocks_us_and_rotation_is_skipped(self) -> None:
        child_code = (
            "import sys, time, pathlib\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "from vforge.flow import lock as flow_lock\n"
            "flow_lock.FLOW_BROWSER_LOCK_FILE = pathlib.Path(sys.argv[1])\n"
            "l = flow_lock.FlowBrowserLock('child'); assert l.acquire()\n"
            "print('held', flush=True); time.sleep(30)\n"
        )
        child = subprocess.Popen([sys.executable, "-c", child_code, str(self.lock_file)], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(), "held")
            self.assertTrue(fw.flow_browser_busy())
            self.assertFalse(fw.FlowBrowserLock("parent", timeout=0).acquire())
            # The daemon-style rotation must skip instead of opening the profile.
            res = fw.refresh_flow_cookie_session_once(user_id=1, interactive_login=False)
            self.assertTrue(res.get("skipped"))
        finally:
            child.kill()
            child.wait()
        # Once the owner process is dead the lock is stale and can be taken over.
        self.assertFalse(fw.flow_browser_busy())
        lock = fw.FlowBrowserLock("parent", timeout=0)
        self.assertTrue(lock.acquire())
        lock.release()

    def test_stale_lock_of_dead_pid_is_reclaimed(self) -> None:
        self.lock_file.write_text(json.dumps({"pid": 999999, "owner": "ghost", "ts": time.time()}), encoding="utf-8")
        lock = fw.FlowBrowserLock("test", timeout=0)
        self.assertTrue(lock.acquire())
        lock.release()


if __name__ == "__main__":
    unittest.main()
