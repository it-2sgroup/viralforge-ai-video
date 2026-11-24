"""Multi-account Google Flow support: per-account profile/lock, cookie isolation, parallel batch scheduling.

Run: python -m unittest tests.test_flow_multi_account -v
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from vforge.core import database as core_db  # noqa: E402
from vforge.flow import accounts as flow_accounts, lock as flow_lock  # noqa: E402
from vforge.flow import worker as fw  # noqa: E402
from vforge.flow.batch import run_batch  # noqa: E402


def _cookies(tag: str, n: int = 9) -> list[dict]:
    return [{"name": f"C{i}", "value": f"{tag}{i}", "domain": ".google.com", "path": "/"} for i in range(n)]


class _FakeContext:
    def __init__(self, cookies: list[dict]) -> None:
        self._cookies = cookies

    def cookies(self, *_args) -> list[dict]:
        return self._cookies


class MultiAccountTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.root = root
        self.storage = root / "studio_storage"
        self.storage.mkdir()
        self.db_path = root / "test.db"
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            """CREATE TABLE flow_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT, owner_user_id INTEGER NOT NULL, label TEXT NOT NULL,
                project_url TEXT NOT NULL, cookies_raw TEXT NOT NULL, cookie_count INTEGER NOT NULL DEFAULT 0,
                is_shared INTEGER NOT NULL DEFAULT 1, headless INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'active', updated_at REAL NOT NULL, profile_dir TEXT NOT NULL DEFAULT '')"""
        )
        for label, tag in (("acc1", "A"), ("acc2", "B")):
            raw = json.dumps(_cookies(tag))
            conn.execute(
                "INSERT INTO flow_accounts (owner_user_id, label, project_url, cookies_raw, cookie_count, updated_at) VALUES (1, ?, 'https://flow.google.com', ?, 9, 1000)",
                (label, raw),
            )
        conn.commit()
        conn.close()

        def _get_db() -> sqlite3.Connection:
            c = sqlite3.connect(self.db_path)
            c.row_factory = sqlite3.Row
            return c

        self._patches = [
            mock.patch.object(core_db, "get_db", _get_db),
            mock.patch.object(core_db, "PROJECT_ROOT", root),
            mock.patch.object(core_db, "MEDIA_STORAGE_DIR", self.storage),
            mock.patch.object(flow_accounts, "CHROME_PROFILE_DIR", self.storage / "chrome_flow_profile"),
            mock.patch.object(flow_lock, "FLOW_BROWSER_LOCK_FILE", self.storage / ".flow_browser.lock"),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        for p in self._patches:
            p.stop()
        self._tmp.cleanup()

    def _row(self, acc_id: int) -> dict:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            return dict(conn.execute("SELECT * FROM flow_accounts WHERE id = ?", (acc_id,)).fetchone())
        finally:
            conn.close()

    # ---- profiles & locks -------------------------------------------------------------
    def test_profile_dirs_are_per_account_and_default_is_backward_compatible(self) -> None:
        self.assertEqual(fw.profile_dir_for({"id": 1}), self.storage / "chrome_flow_profile")
        self.assertEqual(fw.profile_dir_for({"id": 2}), self.storage / "chrome_flow_profile_2")
        self.assertEqual(fw.profile_dir_for({"id": 3, "profile_dir": "my_profile"}), self.storage / "my_profile")
        self.assertEqual(fw.profile_dir_for(None), self.storage / "chrome_flow_profile")

    def test_two_accounts_can_hold_their_locks_at_once_but_one_account_cannot_be_shared(self) -> None:
        a = fw.FlowBrowserLock("render-a", key="1")
        b = fw.FlowBrowserLock("render-b", key="2")
        self.assertTrue(a.acquire())
        self.assertTrue(b.acquire())  # different account -> different profile -> allowed in parallel
        self.assertTrue(fw.flow_browser_busy("1"))
        self.assertTrue(fw.flow_browser_busy("2"))
        self.assertNotEqual(fw.lock_file_for("1"), fw.lock_file_for("2"))
        self.assertFalse(fw.FlowBrowserLock("again", timeout=0, key="2").acquire())  # same account -> blocked
        a.release()
        self.assertFalse(fw.flow_browser_busy("1"))
        self.assertTrue(fw.flow_browser_busy("2"))
        b.release()

    def test_rotation_of_busy_account_is_skipped_but_idle_account_is_not_blocked_by_it(self) -> None:
        busy = fw.FlowBrowserLock("render", key="2")
        self.assertTrue(busy.acquire())
        try:
            res = fw.refresh_flow_cookie_session_once(user_id=1, interactive_login=False, account_id=2)
            self.assertTrue(res.get("skipped"))
            self.assertFalse(fw.flow_browser_busy("1"))
        finally:
            busy.release()

    def test_unknown_account_is_reported_not_silently_replaced_by_default(self) -> None:
        res = fw.refresh_flow_cookie_session_once(user_id=1, interactive_login=False, account_id=99)
        self.assertFalse(res.get("ok"))
        self.assertIn("99", res.get("error", ""))

    def test_tracker_keys_separate_accounts(self) -> None:
        self.assertEqual(fw.tracker_key(1), 1)
        self.assertEqual(fw.tracker_key(1, 2), "1:2")
        self.assertIsNot(fw.get_user_tracker(fw.tracker_key(1, 2)), fw.get_user_tracker(fw.tracker_key(1, 3)))

    # ---- cookie isolation -------------------------------------------------------------
    def test_paste_file_only_syncs_into_the_default_account(self) -> None:
        paste = json.dumps(_cookies("PASTE"))
        (self.root / "flow_cookies.txt").write_text(paste, encoding="utf-8")
        acc2 = fw.get_active_flow_account_for_user(1, account_id=2)
        self.assertEqual(acc2["id"], 2)
        self.assertNotIn("PASTE", self._row(2)["cookies_raw"])  # account #2 keeps its own cookies
        acc1 = fw.get_active_flow_account_for_user(1)  # default account picks the paste file up
        self.assertEqual(acc1["id"], 1)
        self.assertIn("PASTE", self._row(1)["cookies_raw"])

    def test_default_selection_is_stable_lowest_id(self) -> None:
        # account 2 rotated most recently; the default must still be account 1 (was "latest updated" before)
        conn = sqlite3.connect(self.db_path)
        conn.execute("UPDATE flow_accounts SET updated_at = 9999 WHERE id = 2")
        conn.commit()
        conn.close()
        self.assertEqual(fw.get_active_flow_account_for_user(1)["id"], 1)

    def test_persisting_rotated_cookies_only_touches_its_own_account(self) -> None:
        before1 = self._row(1)["cookies_raw"]
        n = fw.persist_rotated_cookies(_FakeContext(_cookies("NEW2")), acc_id=2)
        self.assertEqual(n, 9)
        self.assertIn("NEW2", self._row(2)["cookies_raw"])
        self.assertEqual(self._row(1)["cookies_raw"], before1)
        self.assertFalse((self.root / "flow_cookies.txt").exists())  # paste file is default-account only
        self.assertTrue((self.storage / "chrome_flow_profile_2" / ".last_cookie_seed_ts").exists())

        fw.persist_rotated_cookies(_FakeContext(_cookies("NEW1")), acc_id=1)
        self.assertIn("NEW1", self._row(1)["cookies_raw"])
        self.assertIn("NEW1", (self.root / "flow_cookies.txt").read_text(encoding="utf-8"))
        self.assertIn("NEW2", self._row(2)["cookies_raw"])

    def test_env_project_url_override_is_default_account_only(self) -> None:
        with mock.patch.dict("os.environ", {"FLOW_PROJECT_URL": "https://flow.google.com/u/0/project/ENV"}):
            self.assertIn("ENV", fw.flow_url_for(self._row(1)))
            self.assertNotIn("ENV", fw.flow_url_for(self._row(2)))


class BatchRunnerTests(unittest.TestCase):
    def test_accounts_work_in_parallel_one_project_each(self) -> None:
        active: dict[int, int] = {}
        peak = {"v": 0}
        guard = threading.Lock()

        def runner(slug: str, acc: int) -> dict:
            with guard:
                active[acc] = active.get(acc, 0) + 1
                peak["v"] = max(peak["v"], sum(active.values()))
                assert active[acc] == 1, "an account must never render two projects at once"
            time.sleep(0.3)
            with guard:
                active[acc] -= 1
            return {"ok": True}

        t0 = time.time()
        res = run_batch(["a", "b", "c", "d"], [1, 2], runner)
        elapsed = time.time() - t0
        self.assertTrue(all(r["ok"] for r in res.values()))
        self.assertEqual(peak["v"], 2)
        self.assertLess(elapsed, 1.0)  # 4 x 0.3s sequentially would be 1.2s

    def test_failed_project_is_retried_on_a_different_account(self) -> None:
        def runner(slug: str, acc: int) -> dict:
            return {"ok": acc != 1}  # account 1 is broken

        res = run_batch(["a", "b", "c"], [1, 2], runner)
        self.assertTrue(all(r["ok"] for r in res.values()), res)
        self.assertTrue(all(r["account"] == 2 for r in res.values()))

    def test_broken_account_is_retired_and_does_not_eat_the_queue(self) -> None:
        calls: list[tuple[str, int]] = []

        def runner(slug: str, acc: int) -> dict:
            calls.append((slug, acc))
            return {"ok": acc != 1}

        res = run_batch([f"p{i}" for i in range(6)], [1, 2], runner, retire_after=2)
        self.assertTrue(all(r["ok"] for r in res.values()), res)
        self.assertLessEqual(sum(1 for _, a in calls if a == 1), 2)  # retired after two consecutive failures

    def test_single_failing_account_reports_failure_instead_of_looping(self) -> None:
        res = run_batch(["a"], [1], lambda s, a: {"ok": False, "error": "boom"})
        self.assertFalse(res["a"]["ok"])
        self.assertEqual(res["a"]["error"], "boom")

    def test_runner_exception_counts_as_failed_attempt(self) -> None:
        def runner(slug: str, acc: int) -> dict:
            if acc == 1:
                raise RuntimeError("crash")
            return {"ok": True}

        res = run_batch(["a", "b"], [1, 2], runner)
        self.assertTrue(all(r["ok"] for r in res.values()), res)

    def test_all_accounts_failing_marks_every_project_failed(self) -> None:
        res = run_batch(["a", "b", "c"], [1, 2], lambda s, a: {"ok": False})
        self.assertEqual(set(res), {"a", "b", "c"})
        self.assertFalse(any(r["ok"] for r in res.values()))


if __name__ == "__main__":
    unittest.main()
