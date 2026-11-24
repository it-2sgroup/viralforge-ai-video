"""C-03: ffmpeg/render failures must be reported (not swallowed) and `edit`/`retry` must exit non-zero on failure.

Exit codes: 0 ok, 1 input error (missing/invalid input), 2 runtime failure (render, ffmpeg, external service).
"""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

import vforge.core.database as db
import vforge.flow.worker as fw
from vforge.cli import common as cli_common
from vforge.cli.commands import edit as edit_cmd

from tests.parity import fixtures as fx
from tests.parity import harness as H


class _Tracker:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def log(self, msg: str) -> None:
        self.lines.append(msg)


def _make_project(sb, slug: str = "fx", clips=(8.0, 8.0, 4.0), corrupt=()):
    """Create + validate a 3-scene project in the sandbox and drop fixture clips into studio_storage."""
    H.run_vf("new", slug, "--title", "FX", "--json")
    fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
    pdir = sb.projects / slug
    (pdir / "02_plan" / "plan.json").write_text(json.dumps(fx.make_plan("reference/demo_ref.png")), encoding="utf-8")
    H.run_vf("plan-validate", slug, "--json")
    pid = int(json.loads((pdir / "project.json").read_text(encoding="utf-8"))["db_project_id"])
    conn = db.get_db()
    scenes = conn.execute("SELECT id, scene_order FROM scenes WHERE project_id = ? ORDER BY scene_order", (pid,)).fetchall()
    if clips:
        for sc, secs in zip(scenes, clips):
            clip = sb.storage / f"proj_{pid}" / f"scene_{sc['id']}_clip.mp4"
            if sc["scene_order"] in corrupt:
                clip.parent.mkdir(parents=True, exist_ok=True)
                clip.write_bytes(os.urandom(6000))
            else:
                fx.make_clip(clip, secs)
            conn.execute("UPDATE scenes SET video_clip_relpath = ? WHERE id = ?", (clip.relative_to(sb.root).as_posix(), sc["id"]))
        conn.commit()
    conn.close()
    return slug, pid, [dict(s) for s in scenes]


class AssembleIssuesTests(unittest.TestCase):
    def test_corrupt_scene_clip_is_reported_and_the_others_are_still_merged(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, corrupt=(2,))
            tracker, issues = _Tracker(), []
            rel = fw.assemble_project_video(pid, tracker, 1.55, issues=issues)
            self.assertTrue(rel, "the two healthy scenes must still produce a master video")
            self.assertEqual(1, len(issues), issues)
            self.assertIn("2", issues[0])
            self.assertIn("ffmpeg", issues[0].lower())
            self.assertTrue(any(issues[0] in line for line in tracker.lines))

    def test_all_clips_corrupt_returns_none_with_one_issue_per_scene(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, corrupt=(1, 2, 3))
            issues = []
            self.assertIsNone(fw.assemble_project_video(pid, None, 1.55, issues=issues))
            self.assertEqual(3, len(issues), issues)


class EditExitCodeTests(unittest.TestCase):
    def test_edit_without_any_clip_fails_with_exit_2(self) -> None:
        with H.sandbox() as sb:
            slug, pid, _ = _make_project(sb, clips=())
            code, text = H.run_vf("edit", slug, "--json")
            data = H.extract_json(text)
            self.assertEqual(2, code)
            self.assertFalse(data["ok"])

    def test_edit_with_valid_clips_succeeds_and_reports_plan_to_project(self) -> None:
        with H.sandbox() as sb:
            slug, pid, _ = _make_project(sb)
            code, text = H.run_vf("edit", slug, "--json")
            data = H.extract_json(text)
            self.assertEqual(0, code, data)
            self.assertTrue(data["ok"])
            self.assertTrue((sb.projects / slug / "04_edit" / "merged_master.mp4").exists())
            self.assertIn("plan_to_project", data)
            self.assertIn("issues", data)
            self.assertEqual([], data["issues"])

    def test_edit_unknown_project_is_an_input_error(self) -> None:
        with H.sandbox():
            code, _ = H.run_vf("edit", "no-such-project", "--json")
            self.assertEqual(1, code)


class RetryTests(unittest.TestCase):
    def _worker(self, sb, pid, mode: str, calls: list):
        def fake(**kw):
            calls.append(kw)
            tracker = fw.get_user_tracker(fw.tracker_key(1, kw.get("account_id")))
            if mode == "error":
                tracker.finish(False, "❌ boom: phiên đăng nhập hết hạn")
                return
            if mode == "ok":
                conn = db.get_db()
                for sid in kw["scene_ids"]:
                    clip = fx.make_clip(sb.storage / f"proj_{pid}" / f"scene_{sid}_clip.mp4", 3)
                    conn.execute("UPDATE scenes SET video_clip_relpath = ? WHERE id = ?", (clip.relative_to(sb.root).as_posix(), sid))
                conn.commit()
                conn.close()
            # mode == "nothing": the worker "succeeds" but no clip appears
        return fake

    def _no_postprod(self):
        def boom(*a, **k):
            raise AssertionError("post-production must not run after a failed render")
        return boom

    def test_worker_error_exits_2_and_skips_post_production(self) -> None:
        with H.sandbox() as sb:
            slug, pid, _ = _make_project(sb)
            calls: list = []
            with mock.patch.object(cli_common, "run_project_scenes_worker", self._worker(sb, pid, "error", calls)), \
                 mock.patch.object(edit_cmd, "cmd_postprod", self._no_postprod()):
                code, text = H.run_vf("retry", slug, "--scenes", "1", "--json")
            data = H.extract_json(text)
            self.assertEqual(2, code, data)
            self.assertFalse(data["ok"])
            self.assertEqual(1, len(calls))

    def test_clip_still_missing_after_render_exits_2(self) -> None:
        with H.sandbox() as sb:
            slug, pid, _ = _make_project(sb)
            with mock.patch.object(cli_common, "run_project_scenes_worker", self._worker(sb, pid, "nothing", [])), \
                 mock.patch.object(edit_cmd, "cmd_postprod", self._no_postprod()):
                code, text = H.run_vf("retry", slug, "--scenes", "2", "--json")
            data = H.extract_json(text)
            self.assertEqual(2, code, data)
            self.assertFalse(data["ok"])

    def test_missing_reference_image_is_an_input_error_and_nothing_runs(self) -> None:
        with H.sandbox() as sb:
            slug, pid, _ = _make_project(sb)
            calls: list = []
            with mock.patch.object(cli_common, "run_project_scenes_worker", self._worker(sb, pid, "ok", calls)):
                code, text = H.run_vf("retry", slug, "--scenes", "1", "--ref", "reference/does-not-exist.png", "--json")
            self.assertEqual(1, code)
            self.assertEqual([], calls)
            self.assertFalse(H.extract_json(text)["ok"])

    def test_successful_retry_exits_0(self) -> None:
        with H.sandbox() as sb:
            slug, pid, _ = _make_project(sb)
            post = lambda args: {"merged": "studio_storage/x.mp4", "plan_to_project": {"ran": False}, "issues": []}
            with mock.patch.object(cli_common, "run_project_scenes_worker", self._worker(sb, pid, "ok", [])), \
                 mock.patch.object(edit_cmd, "cmd_postprod", post):
                code, text = H.run_vf("retry", slug, "--scenes", "1", "--json")
            data = H.extract_json(text)
            self.assertEqual(0, code, data)
            self.assertTrue(data["ok"])

    def test_voice_mux_failure_is_a_warning_not_a_traceback(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb)
            voice = sb.storage / f"proj_{pid}" / "elevenlabs_voices"
            voice.mkdir(parents=True, exist_ok=True)
            (voice / "scene_01_fitted.wav").write_bytes(os.urandom(4000))  # not a real wav -> ffmpeg fails
            post = lambda args: {"merged": "studio_storage/x.mp4", "plan_to_project": {"ran": False}, "issues": []}
            with mock.patch.object(cli_common, "run_project_scenes_worker", self._worker(sb, pid, "ok", [])), \
                 mock.patch.object(edit_cmd, "cmd_postprod", post):
                code, text = H.run_vf("retry", slug, "--scenes", "1", "--json")
            data = H.extract_json(text)
            self.assertEqual(0, code, data)
            self.assertTrue(data.get("warnings"), data)


if __name__ == "__main__":
    unittest.main()
