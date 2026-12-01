"""v2.1.0 feature suite:
1. Max 6.0s scene duration across defaults, genre templates, CLI plan-validate, Studio API, and Flow duration controls.
2. Up to 5 reference images in Ingredients mode across CLI, Studio API, and Flow renderer.
3. Start -> End frames (`video_input_mode='frames'`) across CLI, Studio API, PNG normalization, and Flow renderer.
4. Nano Banana Pro image model fix (`flow-menu-item` without `.model-select-option`, env override, per-scene selection).
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException

import vforge.core.database as db
import vforge.studio.server as srv
from vforge.config import defaults
from vforge.flow import image_models as im
from vforge.flow import render as flow_render
from vforge.flow import ui as flow_ui
from vforge.flow import video_models as vm
from vforge.studio import genre_templates
from tests.parity import fixtures as fx
from tests.parity import harness as H
from tests.test_video_models import FakeSettingsPage

ADMIN = {"id": 1, "role": "admin", "display_name": "Admin"}


def vf(*argv: str) -> tuple:
    code, out = H.run_vf(*argv, "--json")
    return code, H.extract_json(out)


class MaxSixSecondDurationTests(unittest.TestCase):
    def test_defaults_clamp_and_flow_seconds_never_exceed_six(self) -> None:
        self.assertEqual(6.0, defaults.get("max_scene_duration_sec"))
        self.assertEqual(6, defaults.get("flow_video_duration_sec"))
        self.assertEqual(1.5, defaults.clamp_scene_duration(0.5))
        self.assertEqual(4.0, defaults.clamp_scene_duration(4.0))
        self.assertEqual(6.0, defaults.clamp_scene_duration(6.0))
        self.assertEqual(6.0, defaults.clamp_scene_duration(8.0))
        self.assertEqual(4, defaults.flow_video_seconds(2.0))  # ceil(2.0 * 1.55) = 4s
        self.assertEqual(4, defaults.flow_video_seconds(3.5, speed_multiplier=1.0))
        self.assertEqual(6, defaults.flow_video_seconds(3.5))  # ceil(3.5 * 1.55) = 6s
        self.assertEqual(6, defaults.flow_video_seconds(6.0))  # capped at 6s, never 8s
        self.assertEqual(6, defaults.flow_video_seconds(8.0))

    def test_genre_templates_clamp_long_per_scene_averages_to_six_seconds(self) -> None:
        scenes = genre_templates.build_dynamic_scenes(
            topic="Demo Bottle",
            genre="product-demo",
            scene_count=2,
            target_duration=24.0,
        )
        self.assertEqual(2, len(scenes))
        for sc in scenes:
            self.assertLessEqual(sc["duration_sec"], 6.0)
            self.assertGreaterEqual(sc["duration_sec"], 1.5)

    def test_studio_add_and_update_scene_clamp_duration_to_six_seconds(self) -> None:
        with H.sandbox() as sb:
            vf("new", "dur-cap")
            fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
            (sb.projects / "dur-cap" / "02_plan" / "plan.json").write_text(
                json.dumps(fx.make_plan("reference/demo_ref.png")), encoding="utf-8"
            )
            self.assertEqual(0, vf("plan-validate", "dur-cap")[0])
            pid = int(json.loads((sb.projects / "dur-cap" / "project.json").read_text(encoding="utf-8"))["db_project_id"])

            srv.api_add_scene(pid, srv.AddSceneReq(phase_label="EXTRA", duration_sec=9.5), user=ADMIN)
            detail = srv.api_get_project_detail(pid, user=ADMIN)["project"]
            added = detail["scenes"][-1]
            self.assertEqual(6.0, added["duration_sec"])

            srv.api_update_scene(added["id"], srv.UpdateSceneReq(duration_sec=10.0), user=ADMIN)
            detail2 = srv.api_get_project_detail(pid, user=ADMIN)["project"]
            self.assertEqual(6.0, detail2["scenes"][-1]["duration_sec"])


class FiveReferenceImagesTests(unittest.TestCase):
    def test_plan_validate_and_renderer_accept_five_refs_and_reject_six(self) -> None:
        self.assertEqual(5, defaults.get("max_ref_images"))
        with H.sandbox() as sb:
            vf("new", "refs5")
            rels = []
            for idx in range(1, 7):
                rel = f"reference/ref_{idx}.png"
                fx.make_ref_png(sb.root / rel)
                rels.append(rel)

            # 5 refs -> valid
            plan5 = fx.make_plan("|".join(rels[:5]))
            (sb.projects / "refs5" / "02_plan" / "plan.json").write_text(json.dumps(plan5), encoding="utf-8")
            code, res = vf("plan-validate", "refs5")
            self.assertEqual(0, code, res)

            resolved = flow_render._resolve_scene_ref_images("|".join(rels[:6]), None)
            self.assertEqual(5, len(resolved))

            # 6 refs -> rejected by plan-validate and Studio API
            plan6 = fx.make_plan("|".join(rels[:6]))
            (sb.projects / "refs5" / "02_plan" / "plan.json").write_text(json.dumps(plan6), encoding="utf-8")
            code6, res6 = vf("plan-validate", "refs5", "--no-sync-db")
            self.assertEqual(1, code6)
            self.assertTrue(any("5 ảnh" in e for e in res6["errors"]), res6)

            pid = int(json.loads((sb.projects / "refs5" / "project.json").read_text(encoding="utf-8"))["db_project_id"])
            sid = srv.api_get_project_detail(pid, user=ADMIN)["project"]["scenes"][0]["id"]
            self.assertTrue(srv.api_update_scene(sid, srv.UpdateSceneReq(ref_image_relpath="|".join(rels[:5])), user=ADMIN)["ok"])
            with self.assertRaises(HTTPException) as ctx:
                srv.api_update_scene(sid, srv.UpdateSceneReq(ref_image_relpath="|".join(rels[:6])), user=ADMIN)
            self.assertEqual(400, ctx.exception.status_code)


class StartEndFramesModeTests(unittest.TestCase):
    def test_uses_frames_mode_rules_and_veo3_batch_routing(self) -> None:
        self.assertFalse(vm.uses_frames_mode({}))
        self.assertTrue(vm.uses_frames_mode({"video_input_mode": "frames"}))
        self.assertFalse(vm.uses_frames_mode({"video_input_mode": "ingredients", "end_frame_relpath": "reference/end.png"}))
        self.assertTrue(vm.uses_frames_mode({"end_frame_relpath": "reference/end.png"}))
        self.assertTrue(vm.uses_frames_mode({"end_image_prompt": "[CONSISTENCY LOCK: x] end state"}))
        # _group_video_batches routes Veo 3 Quality + attached image in auto mode to Frames so Flow does not disable chips
        batches = flow_render._group_video_batches(
            [{"scene_order": 1, "duration_sec": 4.0, "key_scene": True, "ref_image_relpath": "reference/a.png"}],
            proj_speed=1.55,
        )
        self.assertEqual([("veo3-quality", True, 6)], [(mk, fm, ds) for mk, fm, ds, _ in batches])

    def test_ensure_clean_rgb_png_converts_non_png_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_png = fx.make_ref_png(root / "clean.png")
            # Already genuine PNG -> kept as-is
            self.assertEqual(src_png, flow_ui.ensure_clean_rgb_png(src_png, root / ".png_cache"))

            # Fake `.jpg` holding PNG/WebP-like bytes (not starting with PNG signature if we prepend RIFF or rename)
            # Use ffmpeg via fixtures or PIL to write a real JPEG/WebP named `.jpg`, then convert to clean PNG
            from PIL import Image

            webp_as_jpg = root / "scene_1_first_frame.jpg"
            Image.new("RGB", (32, 32), (40, 120, 200)).save(webp_as_jpg, format="WEBP")
            self.assertEqual(b"RIFF", webp_as_jpg.read_bytes()[:4])

            converted = flow_ui.ensure_clean_rgb_png(webp_as_jpg, root / ".png_cache")
            self.assertEqual(".png", converted.suffix)
            self.assertEqual(b"\x89PNG\r\n\x1a\n", converted.read_bytes()[:8])

    def test_cli_and_studio_round_trip_for_frames_mode(self) -> None:
        with H.sandbox() as sb:
            vf("new", "frames-demo")
            fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
            fx.make_ref_png(sb.root / "reference" / "start_f.png")
            fx.make_ref_png(sb.root / "reference" / "end_f.png")
            (sb.projects / "frames-demo" / "02_plan" / "plan.json").write_text(
                json.dumps(fx.make_plan("reference/demo_ref.png")), encoding="utf-8"
            )
            self.assertEqual(0, vf("plan-validate", "frames-demo")[0])

            code, res = vf(
                "scene-model", "frames-demo",
                "--scenes", "2",
                "--input-mode", "frames",
                "--start-frame", "reference/start_f.png",
                "--end-frame", "reference/end_f.png",
                "--end-image-prompt", fx.LOCK + "End state after dissolving completely in clear water.",
                "--image-model", "nano-banana-pro",
            )
            self.assertEqual(0, code, res)
            sc2 = res["scenes"][1]
            self.assertEqual("frames", sc2["video_input_mode"])
            self.assertTrue(sc2["uses_frames_mode"])
            self.assertEqual("nano-banana-pro", sc2["image_model"])

            pid = int(json.loads((sb.projects / "frames-demo" / "project.json").read_text(encoding="utf-8"))["db_project_id"])
            detail = srv.api_get_project_detail(pid, user=ADMIN)["project"]
            api_sc2 = detail["scenes"][1]
            self.assertEqual("frames", api_sc2["video_input_mode"])
            self.assertTrue(api_sc2["uses_frames_mode"])
            self.assertIn("/media/reference/start_f.png", api_sc2["start_frame_url"])
            self.assertIn("/media/reference/end_f.png", api_sc2["end_frame_url"])
            self.assertEqual("nano-banana-pro", api_sc2["image_model_effective"])

            # Renderer frame pair resolver picks explicit start + end frames
            s_path, e_path = flow_render._resolve_frames_pair(api_sc2, [], True, None)
            self.assertEqual((sb.root / "reference" / "start_f.png").resolve(), s_path.resolve())
            self.assertEqual((sb.root / "reference" / "end_f.png").resolve(), e_path.resolve())

            # Plan export preserves frames & image_model fields
            self.assertEqual(0, vf("plan-export", "frames-demo")[0])
            exported = json.loads((sb.projects / "frames-demo" / "02_plan" / "plan.from-db.json").read_text(encoding="utf-8"))
            self.assertEqual("frames", exported["scenes"][1]["video_input_mode"])
            self.assertEqual("reference/end_f.png", exported["scenes"][1]["end_frame_relpath"])
            self.assertEqual("nano-banana-pro", exported["scenes"][1]["image_model"])


class NanoBananaProTests(unittest.TestCase):
    IMAGE_OPTIONS = ["🍌 Nano Banana Pro", "🍌 Nano Banana 2 Lite", "🍌 Nano Banana 2.1"]

    def test_image_menu_selector_does_not_require_model_select_option_class(self) -> None:
        # Root cause fix: Flow's image menu items are `<flow-menu-item>` with empty class!
        self.assertEqual("flow-menu-item", flow_ui.MODEL_MENU_ITEM)
        page = FakeSettingsPage("🍌 Nano Banana 2.1", self.IMAGE_OPTIONS, mode="menu")
        shown = flow_ui._configure_flow_settings_dynamic(
            page,
            media_type="image",
            fixed_model_name=im.label("nano-banana-pro"),
            model_pattern=im.option_pattern("nano-banana-pro"),
        )
        self.assertEqual("🍌 Nano Banana Pro", shown)
        self.assertTrue(im.text_matches("nano-banana-pro", shown))
        self.assertFalse(im.text_matches("nano-banana-2.1", shown))

    def test_env_and_scene_resolution_for_nano_banana_pro(self) -> None:
        self.assertEqual("nano-banana-2.1", im.resolve({}))
        with mock.patch.dict(os.environ, {"FLOW_IMAGE_MODEL": "Nano Banana Pro"}):
            self.assertEqual("nano-banana-pro", im.resolve({}))
            # Per-scene explicit override still wins over workspace/env default
            self.assertEqual("nano-banana-lite", im.resolve({"image_model": "nano-banana-lite"}))

        groups = im.group_scenes([
            {"scene_order": 1, "image_model": "nano-banana-pro"},
            {"scene_order": 2},
            {"scene_order": 3, "image_model": "Nano Banana Pro"},
        ])
        self.assertEqual([("nano-banana-2.1", [2]), ("nano-banana-pro", [1, 3])], [(k, [s["scene_order"] for s in lst]) for k, lst in groups])


if __name__ == "__main__":
    unittest.main()
