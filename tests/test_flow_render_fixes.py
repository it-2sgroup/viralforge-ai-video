"""Phase 5 fixes in the Google Flow worker. Each test was written to fail on the code as it was before the fix."""
from __future__ import annotations

import ast
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from vforge.core import database as core_db
from vforge.core import paths
from vforge.flow import accounts as flow_accounts
from vforge.flow import chrome as flow_chrome
from vforge.flow import lock as flow_lock
from vforge.flow import render as flow_render
from vforge.flow import tracker as flow_tracker
from vforge.media import assemble as media_assemble
from vforge.media import voice as media_voice
from tests.parity import harness as H

REPO = H.REPO


class ShardedRunReportingTests(unittest.TestCase):
    """A sharded (multi-account) render must not say "completed" when a shard failed."""

    def _run(self, shard_behaviour) -> flow_tracker.UserJobTracker:
        real_worker = flow_render.run_project_scenes_worker
        user_id = 987001
        tracker = flow_tracker.get_user_tracker(flow_tracker.tracker_key(user_id))
        tracker.status = "idle"
        fake_conn = mock.MagicMock()
        fake_conn.execute.return_value.fetchone.return_value = {"id": 10, "title": "Demo", "aspect_ratio": "9:16"}

        def intercept(user_id, project_id, scene_ids, gen_mode="video", use_first_frame=True, force_regenerate=False,
                      account_id=None, parallel_window=5, parallel_accounts=True, _shared_tracker=None):
            return shard_behaviour(account_id, _shared_tracker)

        with mock.patch.object(flow_accounts, "list_flow_account_ids", return_value=[1, 2]),              mock.patch.object(flow_lock, "flow_browser_busy", return_value=False),              mock.patch.object(core_db, "get_db", return_value=fake_conn),              mock.patch.object(flow_render, "run_project_scenes_worker", side_effect=intercept),              mock.patch.object(media_assemble, "assemble_project_video", return_value="x.mp4"),              mock.patch("sys.stdout"):
            real_worker(user_id, 10, [1, 2, 3, 4], "video", False, False, None, 5, True)
        return tracker

    def test_all_shards_ok_is_completed(self) -> None:
        self.assertEqual("completed", self._run(lambda acc, tr: None).status)

    def test_a_shard_that_raises_makes_the_run_an_error(self) -> None:
        def behaviour(acc, tr):
            if acc == 2:
                raise RuntimeError("boom")

        self.assertEqual("error", self._run(behaviour).status)

    def test_a_shard_that_logs_an_error_makes_the_run_an_error(self) -> None:
        def behaviour(acc, tr):
            if acc == 2:
                tr.log("❌ Cookie hết hạn — Hãy chạy flow-login")

        self.assertEqual("error", self._run(behaviour).status)


class TrackerRaceTests(unittest.TestCase):
    def test_get_user_tracker_hands_out_a_single_tracker_per_key_under_contention(self) -> None:
        class SlowDict(dict):
            def __contains__(self, key):  # widens the check-then-set window
                found = super().__contains__(key)
                time.sleep(0.01)
                return found

        results = []
        with mock.patch.object(flow_tracker, "_USER_TRACKERS", SlowDict()):
            threads = [threading.Thread(target=lambda: results.append(id(flow_tracker.get_user_tracker("same-key")))) for _ in range(12)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(1, len(set(results)), "several trackers were created for the same key")

    def test_error_lines_are_counted(self) -> None:
        tracker = flow_tracker.UserJobTracker()
        with mock.patch("sys.stdout"):
            tracker.log("ok")
            tracker.log("❌ failed")
            tracker.log("❌ failed again")
        self.assertEqual(2, tracker.error_count)


class AspectRatioTests(unittest.TestCase):
    def test_one_size_table_for_every_aspect_ratio(self) -> None:
        for ratio, size in {"9:16": (720, 1280), "3:4": (720, 1280), "16:9": (1280, 720), "4:3": (1280, 720),
                            "1:1": (1080, 1080), "": (720, 1280), None: (720, 1280)}.items():
            self.assertEqual(size, media_assemble.aspect_to_size(ratio), ratio)

    def test_assemble_and_voice_share_the_helper(self) -> None:
        self.assertIn("aspect_to_size", (REPO / "vforge/media/assemble.py").read_text(encoding="utf-8"))
        self.assertIn("aspect_to_size", (REPO / "vforge/media/voice.py").read_text(encoding="utf-8"))


class ConnectionLeakTests(unittest.TestCase):
    def test_persist_rotated_cookies_closes_the_connection_even_when_the_update_fails(self) -> None:
        cookies = [{"name": f"C{i}", "value": "v", "domain": ".google.com", "path": "/"} for i in range(9)]

        class Ctx:
            def cookies(self, *_a):
                return cookies

        conn = mock.MagicMock()

        def execute(sql, *args):
            if sql.lstrip().upper().startswith("UPDATE"):
                raise RuntimeError("disk full")
            result = mock.MagicMock()
            result.fetchone.return_value = (1,)
            return result

        conn.execute.side_effect = execute
        with mock.patch.object(core_db, "get_db", return_value=conn), mock.patch.object(core_db, "PROJECT_ROOT", Path(__file__).parent / "_no_such_root"):
            self.assertEqual(0, flow_chrome.persist_rotated_cookies(Ctx(), acc_id=None))
        conn.close.assert_called()


class RelativePathSafetyTests(unittest.TestCase):
    def test_safe_join_rejects_paths_that_leave_the_root(self) -> None:
        root = Path(__file__).resolve().parent
        self.assertEqual((root / "a" / "b.png").resolve(), paths.safe_join(root, "a/b.png"))
        for bad in ("../x", "a/../../x", "/etc/passwd", "C:/Windows/win.ini", "C:\\Windows\\win.ini", "", None, "..\\x"):
            self.assertIsNone(paths.safe_join(root, bad), bad)

    def test_render_never_joins_a_database_path_to_the_root_with_a_bare_slash(self) -> None:
        source = (REPO / "vforge/flow/render.py").read_text(encoding="utf-8")
        self.assertNotIn("core_db.PROJECT_ROOT /", source)

    def test_under_root_turns_escaping_paths_into_non_existent_ones(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "root"
            root.mkdir()
            (root / "inside.png").write_bytes(b"x")
            (base / "secret.txt").write_bytes(b"secret")  # exists, but outside the data root
            with mock.patch.object(core_db, "PROJECT_ROOT", root):
                self.assertTrue(flow_render._under_root("inside.png").exists())
                self.assertTrue((root / "../secret.txt").exists(), "sanity: a naive join WOULD reach the outside file")
                self.assertFalse(flow_render._under_root("../secret.txt").exists())
                self.assertFalse(flow_render._under_root(str(base / "secret.txt")).exists())  # absolute path


class CorruptReferenceAssetsTests(unittest.TestCase):
    def test_corrupt_reference_assets_json_means_no_reference_images(self) -> None:
        self.assertEqual([], flow_render._load_reference_assets({"reference_assets_json": "{not json"}))
        self.assertEqual([], flow_render._load_reference_assets({"reference_assets_json": None}))
        self.assertEqual([], flow_render._load_reference_assets({"reference_assets_json": '{"a": 1}'}))
        self.assertEqual(["a.png"], flow_render._load_reference_assets({"reference_assets_json": '["a.png"]'}))


class FfmpegTimeoutTests(unittest.TestCase):
    def test_every_ffmpeg_call_has_a_timeout(self) -> None:
        for rel in ("vforge/media/voice.py", "vforge/media/assemble.py", "vforge/media/upscale.py"):
            tree = ast.parse((REPO / rel).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run" \
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess":
                    self.assertIn("timeout", [k.arg for k in node.keywords], f"{rel}:{node.lineno} subprocess.run without timeout")


if __name__ == "__main__":
    unittest.main()
