"""2.3.0: fewer mistakes and fewer questions. Image checks, adaptive waits, safe matching, collect / images-clear,
preflight, autonomy.json, brief-first plans, plan identity, flow-accounts management, compose, checklist, timing."""
from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import vforge.core.database as db
from vforge.cli import common as cli_common
from vforge.cli.commands import preflight as preflight_cmd
from vforge.core import autonomy, plan_identity, scene_media, timing
from vforge.flow import imaging, matching, waits
from vforge.media import checklist as mk
from vforge.media import compose as mc

from tests.parity import fixtures as fx
from tests.parity import harness as H
from tests.test_deep_research import new_video, vf, write_plan
from tests.test_media_ffmpeg_exit import _make_project

FFMPEG = shutil.which("ffmpeg") is not None


def make_image(path: Path, w: int, h: int, source: str = "testsrc") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"{source}=size={w}x{h}", "-frames:v", "1", str(path)], check=True, capture_output=True)
    return path


def make_sheet(path: Path, w: int, h: int, copies: int) -> Path:
    """`copies` identical portrait pictures side by side (what one Flow account returned)."""
    tile = make_image(path.with_name("_tile.png"), w // copies, h)
    subprocess.run(["ffmpeg", "-y", "-v", "error", *sum([["-i", str(tile)] for _ in range(copies)], []), "-filter_complex", f"hstack=inputs={copies}", "-frames:v", "1", str(path)], check=True, capture_output=True)
    return path


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@unittest.skipUnless(FFMPEG, "ffmpeg required")
class ImagingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="vf-img-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_format_and_size_come_from_the_bytes_not_the_name(self) -> None:
        png = make_image(self.tmp / "a.png", 90, 160)
        jpg = make_image(self.tmp / "b.jpg", 90, 160)
        webp = make_image(self.tmp / "c.webp", 90, 160)
        for path, fmt in ((png, "png"), (jpg, "jpeg"), (webp, "webp")):
            data = path.read_bytes()
            self.assertEqual(fmt, imaging.sniff_format(data), path.name)
            self.assertEqual((90, 160), imaging.image_size(data), path.name)
        self.assertEqual("unknown", imaging.sniff_format(b"<html>nope</html>"))

    def test_a_thumbnail_is_rejected_and_nothing_is_written(self) -> None:
        raw = make_image(self.tmp / "t.png", 286, 512).read_bytes()
        res = imaging.process_scene_image(raw, self.tmp / "out.jpg", "9:16", 540)
        self.assertFalse(res.ok)
        self.assertTrue(any("quá nhỏ" in i for i in res.issues), res.issues)
        self.assertFalse((self.tmp / "out.jpg").exists())

    def test_webp_saved_as_jpg_becomes_a_real_jpeg(self) -> None:
        raw = make_image(self.tmp / "w.webp", 720, 1280).read_bytes()
        res = imaging.process_scene_image(raw, self.tmp / "scene.jpg", "9:16", 540)
        self.assertTrue(res.ok, res.issues)
        self.assertEqual("jpeg", imaging.sniff_format((self.tmp / "scene.jpg").read_bytes()))
        self.assertEqual((720, 1280), (res.width, res.height))
        self.assertTrue(any("WEBP" in a for a in res.actions), res.actions)

    def test_a_sheet_of_three_copies_is_cut_to_the_first_one(self) -> None:
        raw = make_sheet(self.tmp / "sheet.png", 1380, 768, 3).read_bytes()
        res = imaging.process_scene_image(raw, self.tmp / "scene.jpg", "9:16", 400)
        self.assertTrue(res.ok, res.issues)
        self.assertLess(res.width, res.height)
        self.assertAlmostEqual(9 / 16, res.width / res.height, delta=0.01)
        self.assertTrue(any("ảnh ghép" in a for a in res.actions), res.actions)

    def test_a_real_landscape_photo_is_not_mistaken_for_a_sheet(self) -> None:
        raw = make_image(self.tmp / "land.png", 1280, 720).read_bytes()  # 16:9 has the ratio of three portraits side by side
        res = imaging.process_scene_image(raw, self.tmp / "scene.jpg", "9:16", 200)
        self.assertFalse(res.ok)
        self.assertTrue(any("tỉ lệ" in i for i in res.issues), res.issues)

    def test_small_aspect_error_is_repaired_by_a_centre_crop(self) -> None:
        raw = make_image(self.tmp / "near.png", 1100, 1920).read_bytes()  # 0.573 vs 0.5625
        res = imaging.process_scene_image(raw, self.tmp / "scene.jpg", "9:16", 540)
        self.assertTrue(res.ok, res.issues)
        self.assertAlmostEqual(9 / 16, res.width / res.height, delta=0.005)

    def test_audit_finds_duplicates_wrong_ratio_and_a_lying_extension(self) -> None:
        a = make_image(self.tmp / "s1.jpg", 720, 1280)
        shutil.copy(a, self.tmp / "s2.jpg")  # same file under two scenes
        make_image(self.tmp / "s3.jpg", 1280, 720)
        make_image(self.tmp / "s4.png", 720, 1280)
        shutil.copy(self.tmp / "s4.png", self.tmp / "s5.jpg")  # PNG bytes with a .jpg name
        issues = imaging.verify_scene_media({1: a, 2: self.tmp / "s2.jpg", 3: self.tmp / "s3.jpg", 5: self.tmp / "s5.jpg", 6: self.tmp / "nope.jpg"}, near_duplicates=False)
        codes = {(i["scene"], i["code"]) for i in issues}
        self.assertIn((1, "duplicate"), codes)
        self.assertIn((2, "duplicate"), codes)
        self.assertIn((3, "wrong_aspect"), codes)
        self.assertIn((5, "wrong_extension"), codes)
        self.assertIn((6, "missing"), codes)
        self.assertEqual([1, 2, 3, 6], imaging.scenes_with_errors(issues))

    def test_full_resolution_candidates_try_the_original_size_first(self) -> None:
        got = imaging.full_res_candidates("https://lh3.googleusercontent.com/abc=w286-h512-n")
        self.assertEqual(["https://lh3.googleusercontent.com/abc=s0", "https://lh3.googleusercontent.com/abc=w286-h512-n"], got)
        self.assertEqual(["https://x.test/asb/1"], imaging.full_res_candidates("https://x.test/asb/1"))
        self.assertEqual([], imaging.full_res_candidates("blob:null/xyz"))


class AdaptiveWaitTests(unittest.TestCase):
    def test_it_keeps_waiting_while_flow_is_still_rendering_up_to_the_ceiling(self) -> None:
        clock = FakeClock()
        dl = waits.AdaptiveDeadline(base=240, hard_max=900, idle_grace=45, clock=clock)
        clock.now += 239
        self.assertFalse(dl.expired(1))
        clock.now += 200  # past the base, Flow still shows a spinner
        self.assertFalse(dl.expired(1))
        clock.now += 500  # past the ceiling
        self.assertTrue(dl.expired(1))

    def test_with_nothing_rendering_it_ends_after_a_short_grace(self) -> None:
        clock = FakeClock()
        dl = waits.AdaptiveDeadline(base=100, hard_max=900, idle_grace=45, clock=clock)
        clock.now += 101
        self.assertFalse(dl.expired(0))  # starts the grace period
        clock.now += 30
        self.assertFalse(dl.expired(0))
        clock.now += 20
        self.assertTrue(dl.expired(0))

    def test_every_finished_clip_buys_more_time_and_the_run_learns_how_long_clips_take(self) -> None:
        clock = FakeClock()
        dl = waits.AdaptiveDeadline(base=100, hard_max=900, progress_bonus=60, clock=clock)
        dl.note_completed()
        self.assertEqual(160, dl.limit())
        self.assertEqual(240.0, waits.learned_base([], 240, 900))
        self.assertEqual(480.0 + 30, waits.learned_base([300.0], 240, 900))
        self.assertEqual(900.0, waits.learned_base([800.0], 240, 900))


class MatchingTests(unittest.TestCase):
    def test_default_is_one_scene_at_a_time(self) -> None:
        from vforge.config import defaults
        self.assertEqual(1, defaults.DEFAULTS["parallel_window"])
        self.assertEqual(1, matching.DEFAULT_PARALLEL_WINDOW)

    def test_with_scenes_in_flight_an_unreadable_operation_is_not_credited_to_the_last_one(self) -> None:
        sniffer = matching.FlowNetworkSniffer()
        sniffer.begin_wave(3)
        sniffer.register_scene(1, "alpha one")
        sniffer.register_scene(2, "beta two")
        sniffer.register_scene(3, "gamma three")
        sniffer.ingest_payload({"operations": [{"operation": {"name": "op-A"}}]}, request_post_data="", url="x/batchAsyncGenerateVideo")
        self.assertEqual({}, sniffer.op_to_scene_id)
        sniffer.begin_wave(1)
        sniffer.ingest_payload({"operations": [{"operation": {"name": "op-B"}}]}, request_post_data="", url="x/batchAsyncGenerateVideo")
        self.assertEqual({"op-B": 3}, sniffer.op_to_scene_id)

    def _scenes(self):
        return [
            {"id": 1, "video_prompt": "[CONSISTENCY LOCK: same] A woman opens the fridge and pulls out a green bottle slowly"},
            {"id": 2, "video_prompt": "[CONSISTENCY LOCK: same] Close up of hands tightening a drawstring on grey trousers"},
        ]

    def test_collect_matches_by_prompt_and_leaves_ambiguous_cards_alone(self) -> None:
        cards = [
            {"src": "u/fridge", "prompt_text": "A woman opens the fridge and pulls out a green bottle slowly"},
            {"src": "u/rope", "prompt_text": "Close up of hands tightening a drawstring on grey trousers"},
            {"src": "u/other", "prompt_text": "A dog runs on a beach"},
        ]
        self.assertEqual({1: "u/fridge", 2: "u/rope"}, matching.match_cards_for_collect(self._scenes(), cards))
        twins = [{"src": "u/a", "prompt_text": cards[0]["prompt_text"]}, {"src": "u/b", "prompt_text": cards[0]["prompt_text"]}]
        self.assertEqual({}, matching.match_cards_for_collect(self._scenes()[:1], twins))

    def test_collect_falls_back_to_the_first_frame_only_when_it_is_unambiguous(self) -> None:
        cards = [{"src": "u/a", "prompt_text": ""}, {"src": "u/b", "prompt_text": ""}]
        dist = {(1, "u/a"): 3, (1, "u/b"): 30, (2, "u/a"): 5, (2, "u/b"): 12}
        got = matching.match_cards_for_collect(self._scenes(), cards, frame_distance=lambda sc, c: dist[(sc["id"], c["src"])])
        self.assertEqual({1: "u/a"}, got)  # scene 2 has only `b` left and it is too far (12 > 10)
        close = {(1, "u/a"): 5, (1, "u/b"): 8}  # two cards about equally near: not clear, so not matched
        self.assertEqual({}, matching.match_cards_for_collect(self._scenes()[:1], cards, frame_distance=lambda sc, c: close[(sc["id"], c["src"])]))


class SceneMediaTests(unittest.TestCase):
    def test_images_clear_removes_every_copy_and_forgets_the_scene_image(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, clips=())
            sid, od = scenes[0]["id"], scenes[0]["scene_order"]
            sdir = sb.storage / f"proj_{pid}"
            files = [sdir / f"scene_{sid}_first_frame.jpg", sdir / ".png_cache" / f"scene_{sid}_first_frame_1.png",
                     sb.projects / slug / "03_assets" / "images" / f"scene_{od:02d}_first_frame.jpg"]
            for f in files:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(b"x" * 100)
            conn = db.get_db()
            conn.execute("UPDATE scenes SET first_frame_relpath = ?, image_model_used = 'Nano Banana', status = 'image_ready' WHERE id = ?", (files[0].relative_to(sb.root).as_posix(), sid))
            conn.commit()
            conn.close()
            code, data = vf("images-clear", slug, "--scenes", "1")
            self.assertEqual(0, code, data)
            self.assertEqual([1], data["cleared_scenes"])
            self.assertEqual([], [f for f in files if f.exists()])
            row = db.get_db().execute("SELECT first_frame_relpath, image_model_used, status FROM scenes WHERE id = ?", (sid,)).fetchone()
            self.assertEqual(("", "", "draft"), (row["first_frame_relpath"], row["image_model_used"], row["status"]))
            self.assertEqual(1, vf("images-clear", slug)[0])  # must name scenes (or --all)

    @unittest.skipUnless(FFMPEG, "ffmpeg required")
    def test_gen_reports_a_picture_given_to_two_scenes_instead_of_saying_done(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, clips=())
            shared = make_image(sb.storage / "shared.jpg", 720, 1280)
            seen: list = []

            def fake(**kw):
                seen.append(kw)
                conn = db.get_db()
                for sc in scenes:
                    dest = sb.storage / f"proj_{pid}" / f"scene_{sc['id']}_first_frame.jpg"
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(shared, dest)
                    conn.execute("UPDATE scenes SET first_frame_relpath = ? WHERE id = ?", (dest.relative_to(sb.root).as_posix(), sc["id"]))
                conn.commit()
                conn.close()

            with mock.patch.object(cli_common, "run_project_scenes_worker", fake):
                code, text = H.run_vf("gen", slug, "--step", "images", "--force-images", "--json")
            data = H.extract_json(text)
            self.assertEqual(2, code, data)
            self.assertFalse(data["ok"])
            self.assertEqual([1, 2, 3], data["suspect_scenes"])
            self.assertTrue(all(i["code"] == "duplicate" for i in data["media_issues"] if i["severity"] == "error"))
            self.assertTrue(seen[0]["force_images"])
            self.assertIn("images-clear", data["summary"])

    def test_gen_flag_combinations_are_checked(self) -> None:
        with H.sandbox() as sb:
            slug, _pid, _ = _make_project(sb, clips=())
            self.assertEqual(1, H.run_vf("gen", slug, "--step", "images", "--collect", "--json")[0])
            self.assertEqual(1, H.run_vf("gen", slug, "--step", "videos", "--force-images", "--json")[0])

    def test_flow_collect_reports_what_it_picked_up_and_what_is_still_missing(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, clips=())

            def fake(user_id, project_id, scene_ids, account_id=None, only_missing=True):
                conn = db.get_db()
                for n, sid in enumerate(scene_ids[:2]):  # Flow only had two of the three
                    clip = fx.make_clip(sb.storage / f"proj_{project_id}" / f"scene_{sid}_clip.mp4", 2.0 + n)
                    conn.execute("UPDATE scenes SET video_clip_relpath = ? WHERE id = ?", (clip.relative_to(sb.root).as_posix(), sid))
                conn.commit()
                conn.close()
                return scene_ids[:2]

            with mock.patch.object(cli_common, "run_collect_worker", fake):
                code, data = vf("flow-collect", slug)
            self.assertEqual(2, code, data)
            self.assertEqual([1, 2], data["collected_scenes"])
            self.assertEqual([3], data["missing_scenes"])


@unittest.skipUnless(FFMPEG, "ffmpeg required")
class RenderHelpersTests(unittest.TestCase):
    """The browser parts of the worker cannot run in a test; the decisions around them can."""

    class _Resp:
        def __init__(self, body: bytes, ok: bool = True) -> None:
            self._body, self.ok = body, ok

        def body(self) -> bytes:
            return self._body

    class _Context:
        def __init__(self, routes: dict) -> None:
            self.routes, self.asked = routes, []
            self.request = self

        def get(self, url, timeout=0):
            self.asked.append(url)
            body = self.routes.get(url)
            return RenderHelpersTests._Resp(body or b"", ok=body is not None)

    class _Tracker:
        def __init__(self) -> None:
            self.lines = []

        def log(self, msg) -> None:
            self.lines.append(msg)

        def asset_ready(self, scene_order, kind) -> None:
            self.lines.append(f"asset {scene_order} {kind}")

    def test_the_full_size_picture_is_asked_for_first_and_a_thumbnail_is_never_saved(self) -> None:
        from vforge.flow import render

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            big = make_image(tmp / "big.png", 1080, 1920).read_bytes()
            thumb = make_image(tmp / "thumb.png", 286, 512).read_bytes()
            ctx = self._Context({"https://img.test/a=s0": big, "https://img.test/a=w286-h512": thumb})
            res = render._download_scene_image(ctx, "https://img.test/a=w286-h512", tmp / "scene.jpg", "9:16", self._Tracker(), 1)
            self.assertTrue(res.ok, res.issues)
            self.assertEqual(["https://img.test/a=s0"], ctx.asked)
            self.assertEqual((1080, 1920), (res.width, res.height))
            only_thumb = self._Context({"https://img.test/b=w286-h512": thumb})
            res = render._download_scene_image(only_thumb, "https://img.test/b=w286-h512", tmp / "other.jpg", "9:16", self._Tracker(), 2)
            self.assertFalse(res.ok)
            self.assertFalse((tmp / "other.jpg").exists())
            self.assertEqual(["https://img.test/b=s0", "https://img.test/b=w286-h512"], only_thumb.asked)

    def test_collect_saves_a_clip_flow_finished_after_the_wait_and_leaves_unknown_cards(self) -> None:
        from vforge.flow import render

        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, clips=())
            conn = db.get_db()
            rows = [dict(r) for r in conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order", (pid,)).fetchall()]
            conn.close()
            mp4 = fx.make_clip(sb.root / "src.mp4", 2.0).read_bytes()
            cards = [
                {"src": "https://v.test/one.mp4", "card_index": 0, "prompt_text": rows[0]["video_prompt"]},
                {"src": "https://v.test/stranger.mp4", "card_index": 1, "prompt_text": "a dog runs on a beach"},
            ]
            ctx = self._Context({"https://v.test/one.mp4": mp4, "https://v.test/stranger.mp4": mp4})
            tracker = self._Tracker()
            with mock.patch.object(render, "_extract_all_video_urls_on_page", return_value=cards), \
                 mock.patch.object(imaging, "average_hash", return_value=None):
                got = render.collect_rendered_videos(object(), ctx, sb.storage / f"proj_{pid}", rows, tracker, model_text="Omni")
            self.assertEqual([rows[0]["id"]], got)
            self.assertNotIn("https://v.test/stranger.mp4", ctx.asked)
            saved = db.get_db().execute("SELECT video_clip_relpath, status FROM scenes WHERE id = ?", (rows[0]["id"],)).fetchone()
            self.assertTrue((sb.root / saved["video_clip_relpath"]).is_file())
            self.assertEqual("completed", saved["status"])

    def test_a_download_that_is_not_an_mp4_is_refused(self) -> None:
        from vforge.flow import render

        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, clips=())
            sc = dict(db.get_db().execute("SELECT * FROM scenes WHERE id = ?", (scenes[0]["id"],)).fetchone())
            ctx = self._Context({"https://v.test/x": b"<html>" + b"error " * 4000})
            self.assertFalse(render._save_completed_scene_video(ctx, sb.storage / f"proj_{pid}", sc, "https://v.test/x", False, 3, self._Tracker()))


class AutonomyAndWaiverTests(unittest.TestCase):
    def test_autonomy_defaults_normalise_and_are_read_only(self) -> None:
        self.assertEqual(1, autonomy.normalize(None)["max_retries"])
        got = autonomy.normalize({"max_retries": 99, "allow_reference_download": "yes", "fallback_voice_id": " v1 ", "junk": 1})
        self.assertEqual((5, True, "v1"), (got["max_retries"], got["allow_reference_download"], got["fallback_voice_id"]))
        with H.sandbox() as sb:
            self.assertFalse(autonomy.exists())
            code, data = vf("autonomy")
            self.assertEqual((0, False), (code, data["file_present"]))
            (sb.root / "autonomy.json").write_text(json.dumps({"skip_research_depth_gate": True, "max_retries": 2}), encoding="utf-8")
            code, data = vf("autonomy")
            self.assertEqual((True, True, 2), (data["file_present"], data["settings"]["skip_research_depth_gate"], data["settings"]["max_retries"]))

    def test_script_provided_waives_the_research_gate_and_records_why(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            write_plan(sb)
            vf("research-plan", "v1")
            self.assertEqual(1, vf("plan-validate", "v1", "--no-sync-db")[0])  # shallow research blocks
            self.assertEqual(1, vf("plan-validate", "v1", "--no-sync-db", "--script-provided")[0])  # a reason is required
            code, res = vf("plan-validate", "v1", "--no-sync-db", "--script-provided", "--reason", "Người dùng đưa đủ kịch bản và prompt")
            self.assertEqual(0, code, res)
            self.assertTrue(any("kịch bản có sẵn" in w for w in res["warnings"]))
            manifest = json.loads((sb.projects / "v1" / "project.json").read_text(encoding="utf-8"))
            self.assertEqual("Người dùng đưa đủ kịch bản và prompt", manifest["research_waiver"]["reason"])
            self.assertEqual(0, vf("plan-validate", "v1", "--no-sync-db")[0])  # the waiver stays on the video

    def test_the_persons_autonomy_file_can_skip_the_gate_too(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            write_plan(sb)
            vf("research-plan", "v1")
            (sb.root / "autonomy.json").write_text(json.dumps({"skip_research_depth_gate": True}), encoding="utf-8")
            code, res = vf("plan-validate", "v1", "--no-sync-db")
            self.assertEqual(0, code, res)
            self.assertTrue(any("autonomy.json" in w for w in res["warnings"]))

    def test_a_voice_the_account_cannot_use_falls_back_to_the_persons_substitute(self) -> None:
        with H.sandbox() as sb:
            (sb.root / "autonomy.json").write_text(json.dumps({"fallback_voice_id": "SUB123"}), encoding="utf-8")
            slug, pid, _ = _make_project(sb)
            from vforge.media import voice

            urls: list = []

            class Resp:
                def __init__(self, status): self.status_code, self.ok, self.content, self.text = status, status == 200, b"", "voice needs paid plan"

            def fake_post(url, **kw):
                urls.append(url)
                return Resp(402 if len(urls) == 1 else 500)  # 2nd call fails for another reason: we only look at the URLs

            with mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": "k"}), mock.patch("requests.post", fake_post):
                voice.run_elevenlabs_voice_worker(1, pid)
            self.assertTrue(urls[0].endswith("/pNInz6obpgDQGcFmaJgB"), urls)
            self.assertTrue(urls[1].endswith("/SUB123"), urls)


class PlanIdentityTests(unittest.TestCase):
    def test_a_plan_copied_from_another_video_does_not_overwrite_that_video(self) -> None:
        with H.sandbox() as sb:
            pid_a = new_video(sb, "a")
            new_video(sb, "b")
            write_plan(sb, "a")
            self.assertEqual(0, vf("plan-validate", "a")[0])
            before = db.get_db().execute("SELECT COUNT(*) FROM scenes WHERE project_id = ?", (pid_a,)).fetchone()[0]
            shutil.copy(sb.projects / "a" / "02_plan" / "plan.json", sb.projects / "b" / "02_plan" / "plan.json")  # carries project_id of `a`
            code, res = vf("plan-validate", "b")
            self.assertEqual(0, code, res)
            self.assertTrue(any("project_id" in w and "`a`" in w for w in res["warnings"]), res["warnings"])
            self.assertNotEqual(pid_a, res["db_project_id"])
            self.assertEqual(before, db.get_db().execute("SELECT COUNT(*) FROM scenes WHERE project_id = ?", (pid_a,)).fetchone()[0])

    def test_conflict_logic(self) -> None:
        class Conn:
            def execute(self, *_a): return self
            def fetchone(self): return {"id": 7, "slug": "other", "title": "t"}
        self.assertIsNone(plan_identity.conflict("a", {"db_project_id": 7}, {"project_id": 7}, Conn()))
        self.assertIsNone(plan_identity.conflict("a", {}, {}, Conn()))
        self.assertIn("#7", plan_identity.conflict("a", {"db_project_id": 3}, {"project_id": 7}, Conn())["message"])
        self.assertIn("`other`", plan_identity.conflict("a", {}, {"project_id": 7}, Conn())["message"])


class FlowAccountsTests(unittest.TestCase):
    def test_disable_enable_remove(self) -> None:
        from vforge.flow import accounts as fa

        with H.sandbox():
            first = vf("flow-accounts", "add", "--label", "A")[1]["account_id"]
            second = vf("flow-accounts", "add", "--label", "B")[1]["account_id"]
            conn = db.get_db()
            conn.execute("UPDATE flow_accounts SET cookie_count = 3, status = 'active'")
            conn.commit()
            conn.close()
            everyone = fa.list_flow_account_ids()
            self.assertEqual({first, second}, set(everyone) & {first, second})
            code, data = vf("flow-accounts", "disable", str(second))
            self.assertEqual(0, code, data)
            self.assertNotIn(second, fa.list_flow_account_ids())
            self.assertNotEqual(second, fa.get_active_flow_account_for_user(1, None)["id"])
            self.assertIsNone(fa.get_active_flow_account_for_user(1, second))
            self.assertEqual(0, vf("flow-accounts", "enable", str(second))[0])
            self.assertIn(second, fa.list_flow_account_ids())
            self.assertEqual(1, vf("flow-accounts", "remove", str(second))[0])  # needs --yes
            self.assertEqual(0, vf("flow-accounts", "remove", str(second), "--yes")[0])
            self.assertNotIn(second, fa.list_flow_account_ids())
            self.assertEqual(1, vf("flow-accounts", "disable", "999")[0])
            self.assertEqual(1, vf("flow-accounts", "disable")[0])


class PreflightTests(unittest.TestCase):
    def _run(self, replies: dict, *argv: str):
        def fake_get(url, headers):
            for needle, reply in replies.items():
                if url.endswith(needle):
                    return reply
            return 404, None, ""
        with mock.patch.object(preflight_cmd, "_http_get", fake_get), mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": "secret-key-value"}):
            return vf("preflight", *argv, "--skip-flow")

    def test_a_rejected_key_is_a_failure_even_though_flow_doctor_would_say_configured(self) -> None:
        with H.sandbox():
            code, data = self._run({"/user": (401, {"detail": "invalid"}, "")})
            self.assertEqual(1, code)
            self.assertIn("elevenlabs_key", data["blocking"])
            self.assertNotIn("secret-key-value", json.dumps(data))

    def test_voice_gender_is_checked_against_the_requirement(self) -> None:
        user = (200, {"subscription": {"character_count": 100, "character_limit": 10000}}, "")
        with H.sandbox():
            code, data = self._run({"/user": user, "/pNInz6obpgDQGcFmaJgB": (200, {"name": "Adam", "labels": {"gender": "male"}}, "")}, "--voice-gender", "male")
            self.assertEqual(0, code, data)
            code, data = self._run({"/user": user, "/pNInz6obpgDQGcFmaJgB": (200, {"name": "Adam", "labels": {"gender": "male"}}, "")}, "--voice-gender", "female")
            self.assertEqual(1, code)
            self.assertIn("voice", data["blocking"])

    def test_quota_a_missing_voice_and_the_plan_are_reported_together(self) -> None:
        with H.sandbox() as sb:
            slug, _pid, _ = _make_project(sb, clips=())
            code, data = self._run({"/user": (200, {"subscription": {"character_count": 9990, "character_limit": 10000}}, ""), "/pNInz6obpgDQGcFmaJgB": (404, None, "")}, slug)
            self.assertEqual(1, code)
            self.assertTrue({"elevenlabs_quota", "voice"} <= set(data["blocking"]), data["blocking"])
            self.assertTrue(any(c["name"] == "plan" and c["status"] == "ok" for c in data["checks"]))

    def test_offline_calls_nothing(self) -> None:
        with H.sandbox(), mock.patch.object(preflight_cmd, "_http_get", side_effect=AssertionError("no network in --offline")), mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": "k"}):
            code, data = vf("preflight", "--offline", "--skip-flow")
            self.assertEqual(0, code, data)


class TimingTests(unittest.TestCase):
    def test_events_are_recorded_summed_and_failures_counted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp)
            (pdir / "project.json").write_text(json.dumps({"slug": "x"}), encoding="utf-8")
            with timing.track(pdir, "gen:videos"):
                pass
            self.assertEqual(2, timing.run_timed(pdir, "edit", lambda: 2))
            with self.assertRaises(RuntimeError):
                with timing.track(pdir, "retry"):
                    raise RuntimeError("boom")
            s = timing.summary(pdir)
            by = {r["step"]: r for r in s["steps"]}
            self.assertEqual({"gen:videos", "edit", "retry"}, set(by))
            self.assertEqual((0, 1, 1), (by["gen:videos"]["failed"], by["edit"]["failed"], by["retry"]["failed"]))
            self.assertEqual([], s["open_steps"])
            self.assertEqual("x", json.loads((pdir / "project.json").read_text(encoding="utf-8"))["slug"])  # the rest of the manifest is kept

    def test_no_project_json_means_no_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(timing.begin(Path(tmp), "gen"))
            self.assertIsNone(timing.end(Path(tmp), "gen"))
            self.assertEqual(0, timing.summary(Path(tmp))["events"])

    def test_commands_that_build_a_video_time_themselves_and_vf_time_reports_it(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            write_plan(sb)
            self.assertEqual(0, vf("plan-validate", "v1", "--no-sync-db")[0])
            code, data = vf("time", "v1")
            self.assertEqual(0, code, data)
            self.assertIn("plan-validate", [r["step"] for r in data["steps"]])
            self.assertEqual(0, vf("time", "v1", "--reset")[1]["events"])


@unittest.skipUnless(FFMPEG, "ffmpeg required")
class ComposeAndChecklistTests(unittest.TestCase):
    def test_cues_follow_the_scenes_and_skip_the_voice_tags(self) -> None:
        scenes = [{"duration_sec": 4.0, "voiceover_vi": "[excited gasp] Quần này mặc êm cả ngày không hề nóng bức chút nào"}, {"duration_sec": 2.0, "voiceover_vi": "[cheerfully] Mua ngay"}]
        cues = mc.build_cues(scenes, max_chars=20)
        self.assertTrue(all("[" not in c.text for c in cues))
        self.assertAlmostEqual(4.0 - 0.04 + 0.0, [c for c in cues if c.start < 4][-1].end, delta=0.05)
        self.assertGreaterEqual(cues[-1].start, 4.0)
        self.assertIn("-->", mc.to_srt(cues))
        self.assertIn("Dialogue:", mc.to_ass(cues, 720, 1280, 0.66))

    def test_text_moves_out_of_the_way_of_a_printed_graphic(self) -> None:
        free = mc.choose_text_band([], prefer="bottom")
        self.assertEqual((0.66, False), (free["top"], free["overlaps"]))
        over_bottom = mc.choose_text_band([(0.2, 0.62, 0.6, 0.25)], prefer="bottom")  # print covers the usual subtitle band
        self.assertFalse(over_bottom["overlaps"])
        self.assertTrue(over_bottom["top"] + 0.14 <= 0.62 or over_bottom["top"] >= 0.87 or over_bottom["top"] + 0.14 <= 0.62, over_bottom)
        self.assertLess(over_bottom["top"], 0.62)
        blocked = mc.choose_text_band([(0.0, 0.1, 1.0, 0.72)], prefer="bottom")  # nothing is free in the safe zone
        self.assertTrue(blocked["overlaps"])
        with self.assertRaises(mc.ComposeError):
            mc.parse_box("0.2,0.4,2,0.3")

    def test_music_must_be_declared_commercial_or_generated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "assets" / "music"
            lib.mkdir(parents=True)
            (lib / "a.mp3").write_bytes(b"x")
            (lib / "library.json").write_text(json.dumps([
                {"name": "ok", "file": "a.mp3", "license": "CC0", "commercial_ok": True},
                {"name": "personal", "file": "a.mp3", "license": "CC-NC", "commercial_ok": False},
            ]), encoding="utf-8")
            self.assertEqual(lib / "a.mp3", mc.library_track(root, "ok"))
            for bad in ("personal", "missing"):
                with self.assertRaises(mc.ComposeError):
                    mc.library_track(root, bad)
            out = mc.synth_music(root / "pad.wav", 2.0, "warm")
            self.assertGreater(out.stat().st_size, 10000)

    def test_end_to_end_cover_subtitles_music_and_loudness(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, clips=(3.0, 3.5, 4.0))
            code, _ = vf("edit", slug)
            self.assertEqual(0, code)
            for i in (1, 2, 3):
                make_image(sb.projects / slug / "03_assets" / "images" / f"scene_{i:02d}_first_frame.jpg", 720, 1280)
            code, data = vf("compose", slug)
            self.assertEqual(1, code)  # nothing to do is an input error
            code, data = vf("compose", slug, "--cover", "--cover-text", "GIAM 50%", "--subtitles", "--music", "synth:calm", "--avoid-box", "0.2,0.6,0.6,0.2")
            self.assertEqual(0, code, data)
            out = sb.projects / slug / "04_edit" / "compose"
            self.assertEqual("jpeg", imaging.sniff_format((out / "cover.jpg").read_bytes()))
            self.assertEqual((720, 1280), imaging.image_size((out / "cover.jpg").read_bytes()))
            info = mc.probe_media(out / "final.mp4")
            self.assertEqual((720, 1280), (info["width"], info["height"]))
            self.assertTrue(info["has_audio"])
            self.assertTrue((out / "subtitles.srt").read_text(encoding="utf-8").strip())
            self.assertLess(data["text_band"]["top"], 0.6)  # kept off the region the agent marked
            code, data = vf("compose", slug, "--music", "somewhere/else.mp3")
            self.assertEqual(1, code)

    def test_checklist_builds_sheets_machine_checks_and_records_visual_answers(self) -> None:
        with H.sandbox() as sb:
            slug, pid, scenes = _make_project(sb, clips=(3.0, 3.5, 4.0))
            conn = db.get_db()
            for sc, source in zip(scenes, ("testsrc", "testsrc2", "mandelbrot")):  # three clips that really differ
                clip = sb.storage / f"proj_{pid}" / f"scene_{sc['id']}_clip.mp4"
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"{source}=size=720x1280:rate=24", "-t", str(3 + sc["scene_order"]), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(clip)], check=True, capture_output=True)
                img = make_image(sb.storage / f"proj_{pid}" / f"scene_{sc['id']}_first_frame.jpg", 720 + 2 * sc["scene_order"], 1280)
                conn.execute("UPDATE scenes SET first_frame_relpath = ? WHERE id = ?", (img.relative_to(sb.root).as_posix(), sc["id"]))
            conn.commit()
            conn.close()
            code, data = vf("checklist", slug, "--expect", "số dây rút = 2")
            self.assertEqual(0, code, data)
            self.assertTrue({"images", "clips", "reference_vs_frames"} <= set(data["sheets"]), data["sheets"])
            for path in data["sheets"].values():
                self.assertTrue(Path(path).stat().st_size > 1000)
            self.assertTrue(any("dây rút" in q["text"] for q in data["questions"]))
            self.assertTrue(all(q["status"] == "pending_visual_review" for q in data["questions"]))
            code, data = vf("checklist", slug, "--set", "q1=pass", "--set", "q2=fail")
            self.assertEqual(2, code)
            self.assertEqual(["q2"], data["failed"])
            self.assertEqual(1, vf("checklist", slug, "--set", "q1=maybe")[0])

    def test_color_overlap_ranks_but_is_not_a_verdict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            red = Path(tmp) / "r.png"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1", str(red)], check=True, capture_output=True)
            blue = Path(tmp) / "b.png"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64", "-frames:v", "1", str(blue)], check=True, capture_output=True)
            self.assertGreater(mk.color_similarity(red, red), 0.95)
            self.assertLess(mk.color_similarity(red, blue), 0.1)
        self.assertEqual(len(mk.DEFAULT_QUESTIONS) + 1, len(mk.questions({}, ["một điều nữa"])))


if __name__ == "__main__":
    unittest.main()
