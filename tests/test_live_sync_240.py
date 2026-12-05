"""2.4.0: every picture / clip is visible everywhere the moment it is saved (project folder, tracker, Web Studio signature),
the master is re-assembled in the background, and the Studio notices work done by ANY process."""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import vforge.core.database as db
import vforge.studio.server as srv
from fastapi import HTTPException
from vforge.cli import common as cli_common
from vforge.core import livesync
from vforge.flow import imaging, matching, render, tracker as flow_tracker

from tests.parity import fixtures as fx
from tests.parity import harness as H
from tests.test_deep_research import vf
from tests.test_media_ffmpeg_exit import _make_project

ADMIN = {"id": 1, "role": "admin", "display_name": "Admin"}
FFMPEG = shutil.which("ffmpeg") is not None


class MirrorTests(unittest.TestCase):
    def test_one_saved_clip_and_picture_reach_the_project_folder_at_once(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, clips=(2.0, 3.0, 4.0))
            sid, od = scenes[1]["id"], scenes[1]["scene_order"]
            got = livesync.mirror_scene_asset(pid, sid, "video")
            self.assertEqual(["video"], got["copied"])
            dst = sb.projects / slug / "03_assets" / "videos" / f"scene_{od:02d}_clip.mp4"
            self.assertTrue(dst.is_file())
            self.assertFalse(list(dst.parent.glob("*.part")))
            self.assertFalse((sb.projects / slug / "03_assets" / "videos" / "scene_01_clip.mp4").exists())  # only that scene
            img = sb.storage / f"proj_{pid}" / f"scene_{sid}_first_frame.jpg"
            img.write_bytes(b"\xff\xd8\xff" + b"x" * 2000)
            conn = db.get_db()
            conn.execute("UPDATE scenes SET first_frame_relpath = ? WHERE id = ?", (img.relative_to(sb.root).as_posix(), sid))
            conn.commit()
            conn.close()
            self.assertEqual(["image"], livesync.mirror_scene_asset(pid, sid, "image")["copied"])
            state = json.loads((sb.projects / slug / "03_assets" / "state.json").read_text(encoding="utf-8"))
            rec = next(r for r in state if r["scene_order"] == od)
            self.assertEqual((True, True), (rec["image_ready"], rec["video_ready"]))

    def test_no_project_folder_or_unknown_scene_copies_nothing_and_never_raises(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, clips=(2.0, 2.5, 3.0))
            self.assertEqual("scene not found", livesync.mirror_scene_asset(pid, 99999, "all")["skipped"])
            shutil.rmtree(sb.projects / slug)
            self.assertEqual("no project folder", livesync.mirror_scene_asset(pid, scenes[0]["id"], "all")["skipped"])

    def test_vf_sync_copies_everything_that_is_saved(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, clips=(2.0, 3.0, 4.0))
            code, data = vf("sync", slug)
            self.assertEqual(0, code, data)
            self.assertEqual(3, len(list((sb.projects / slug / "03_assets" / "videos").glob("scene_*_clip.mp4"))))
            self.assertEqual(3, sum(len(v) for v in data["copied"].values()))


class MediaStateTests(unittest.TestCase):
    def test_the_signature_changes_when_any_process_saves_or_replaces_something(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, clips=())
            first = srv.api_project_media_state(pid, user=ADMIN)
            self.assertTrue(first["ok"] and first["sig"])
            self.assertEqual(first["sig"], srv.api_project_media_state(pid, user=ADMIN)["sig"])  # stable while nothing happens
            sid = scenes[0]["id"]
            clip = fx.make_clip(sb.storage / f"proj_{pid}" / f"scene_{sid}_clip.mp4", 2.0)
            conn = db.get_db()
            conn.execute("UPDATE scenes SET video_clip_relpath = ?, status = 'completed' WHERE id = ?", (clip.relative_to(sb.root).as_posix(), sid))
            conn.commit()
            conn.close()
            second = srv.api_project_media_state(pid, user=ADMIN)
            self.assertNotEqual(first["sig"], second["sig"])
            self.assertGreater(second["scenes"][0]["video_at"], 0)
            import os
            os.utime(clip, (time.time() + 5, time.time() + 5))  # the clip is replaced by a newer file
            self.assertNotEqual(second["sig"], srv.api_project_media_state(pid, user=ADMIN)["sig"])

    def test_unknown_project_is_404(self) -> None:
        with H.sandbox():
            with self.assertRaises(HTTPException) as ctx:
                srv.api_project_media_state(424242, user=ADMIN)
            self.assertEqual(404, ctx.exception.status_code)

    def test_the_studio_page_polls_it_every_second(self) -> None:
        js = (Path(__file__).resolve().parents[1] / "vforge" / "studio" / "static" / "js" / "studio.js").read_text(encoding="utf-8")
        self.assertIn("/media-state", js)
        self.assertIn("setInterval(pollProjectMedia, 1000)", js)
        self.assertIn("media_seq", js)


class AssemblerTests(unittest.TestCase):
    def test_requests_return_at_once_and_are_folded_into_few_runs(self) -> None:
        runs, gate = [], threading.Event()

        def slow(pid):
            runs.append(pid)
            gate.wait(2)

        a = livesync.LiveAssembler(7, slow)
        t0 = time.time()
        for _ in range(6):
            a.request()
        self.assertLess(time.time() - t0, 0.5)  # nobody waited for the assembly
        gate.set()
        a.wait(5)
        self.assertLessEqual(len(runs), 2)
        self.assertGreaterEqual(len(runs), 1)

    def test_a_failing_assembly_never_breaks_the_caller(self) -> None:
        a = livesync.LiveAssembler(1, mock.Mock(side_effect=RuntimeError("ffmpeg boom")))
        a.request()
        a.wait(5)

    def test_one_assembler_per_project(self) -> None:
        self.assertIs(livesync.assembler_for(9001, lambda p: None), livesync.assembler_for(9001, lambda p: None))
        self.assertIsNot(livesync.assembler_for(9001, lambda p: None), livesync.assembler_for(9002, lambda p: None))


class TrackerTests(unittest.TestCase):
    def test_saving_an_asset_is_visible_in_the_job_status(self) -> None:
        t = flow_tracker.UserJobTracker()
        self.assertEqual(0, t.to_dict()["media_seq"])
        t.asset_ready(3, "image")
        t.asset_ready(3, "video")
        d = t.to_dict()
        self.assertEqual(2, d["media_seq"])
        self.assertEqual({"scene_order": 3, "kind": "video", "seq": 2}, d["last_asset"])


class _Resp:
    def __init__(self, body: bytes) -> None:
        self._b, self.ok = body, True

    def body(self) -> bytes:
        return self._b


class _Ctx:
    def __init__(self, body: bytes) -> None:
        self.body, self.request = body, self

    def get(self, url, timeout=0):
        return _Resp(self.body)


@unittest.skipUnless(FFMPEG, "ffmpeg required")
class SaveOrderTests(unittest.TestCase):
    def test_a_clip_is_published_before_the_thumbnail_is_made(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, clips=())
            sc = dict(db.get_db().execute("SELECT * FROM scenes WHERE id = ?", (scenes[0]["id"],)).fetchone())
            mp4 = fx.make_clip(sb.root / "src.mp4", 2.0).read_bytes()
            proj_dir = sb.storage / f"proj_{pid}"
            proj_dir.mkdir(parents=True, exist_ok=True)
            tracker = flow_tracker.UserJobTracker()
            seen = {}
            real_run = subprocess.run

            def spy(cmd, *a, **k):
                if cmd and cmd[0] == "ffmpeg" and "-ss" in cmd:  # the 0.2 s thumbnail
                    row = db.get_db().execute("SELECT video_clip_relpath, status FROM scenes WHERE id = ?", (sc["id"],)).fetchone()
                    seen["db"] = (bool(row["video_clip_relpath"]), row["status"])
                    seen["mirrored"] = (sb.projects / slug / "03_assets" / "videos" / "scene_01_clip.mp4").is_file()
                    seen["seq"] = tracker.media_seq
                return real_run(cmd, *a, **k)

            with mock.patch.object(render.subprocess, "run", spy):
                ok = render._save_completed_scene_video(_Ctx(mp4), proj_dir, sc, "https://v.test/a.mp4", True, 1, tracker)
            self.assertTrue(ok)
            self.assertEqual({"db": (True, "completed"), "mirrored": True, "seq": 1}, seen)  # all visible BEFORE ffmpeg ran
            self.assertEqual(2, tracker.media_seq)  # video, then the thumbnail picture
            self.assertEqual("image", tracker.last_asset["kind"])
            self.assertTrue((sb.projects / slug / "03_assets" / "images" / "scene_01_first_frame.jpg").is_file())
            self.assertFalse(list(proj_dir.glob("*.part")))


class WrongSceneRegressionTests(unittest.TestCase):
    """Found by a real Flow run (2.4.0): scene 2 was given scene 1's finished clip. The card came back with a new signed URL,
    so "already saved" did not recognise it, and it looked like the only new card of a 1-scene wave."""

    SC1 = {"id": 1, "video_prompt": "[CONSISTENCY LOCK: x] The ice cubes in the glass slowly shift and the milk swirls gently, camera pushes in"}
    SC2 = {"id": 2, "video_prompt": "[CONSISTENCY LOCK: x] A hand pours a thin stream of milk from a small jug into the glass, static camera"}

    def test_urls_are_compared_without_their_signature(self) -> None:
        a = "https://storage.test/video/abc?GoogleAccessId=1&Signature=AAA"
        b = "https://storage.test/video/abc?GoogleAccessId=1&Signature=BBB"
        self.assertEqual(matching.url_key(a), matching.url_key(b))
        card = {"src": b, "card_index": 0, "prompt_text": ""}
        got = matching.match_completed_cards_to_scenes([self.SC2], [card], all_wave_settled=True, exclude_urls={matching.url_key(a)})
        self.assertEqual({}, got)  # the same clip, re-signed: not "new"

    def test_a_card_that_is_another_scenes_prompt_is_not_handed_to_the_one_waiting(self) -> None:
        card = {"src": "https://storage.test/video/other", "card_index": 0, "prompt_text": "play_circle " + self.SC1["video_prompt"]}
        alone = matching.match_completed_cards_to_scenes([self.SC2], [card], all_wave_settled=True)
        self.assertEqual(card["src"], alone.get(2))  # without knowing scene 1 the card WOULD have been guessed for scene 2
        got = matching.match_completed_cards_to_scenes([self.SC2], [card], all_wave_settled=True, all_scenes=[self.SC1, self.SC2])
        self.assertEqual({}, got)

    @unittest.skipUnless(FFMPEG, "ffmpeg required")
    def test_the_same_video_re_encoded_is_flagged_but_two_different_clips_are_not(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            a = fx.make_clip(tmp / "a.mp4", 3.0)
            b = tmp / "b.mp4"  # the same picture content, different bytes (what Flow served the second time)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(a), "-c:v", "libx264", "-crf", "35", str(b)], check=True, capture_output=True)
            self.assertNotEqual(a.read_bytes(), b.read_bytes())
            c = tmp / "c.mp4"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "mandelbrot=size=720x1280:rate=24", "-t", "3", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(c)], check=True, capture_output=True)
            issues = imaging.verify_scene_media({1: a, 2: b, 3: c}, kind="video")
            flagged = {i["scene"] for i in issues if i["code"] == "duplicate_clip" and i["severity"] == "error"}
            self.assertEqual({1, 2}, flagged)


if __name__ == "__main__":
    unittest.main()
