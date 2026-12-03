"""Regression tests for Image -> Video input priority:
Once Step 1 (`Tạo ảnh`) generates `first_frame_relpath`, Step 2 (`Tạo video`) and `Retry video` MUST feed that
generated AI scene image into Google Flow rather than falling back to the raw product reference image (`ref_image_relpath`),
and downloading a completed video clip MUST NOT overwrite the generated AI scene image with a 0.2s video frame."""
from __future__ import annotations

import json
import unittest
from unittest import mock

import vforge.core.database as db
from vforge.flow import render as flow_render
from vforge.flow import tracker as flow_tracker
from tests.parity import fixtures as fx
from tests.parity import harness as H


class ImageToVideoPriorityTests(unittest.TestCase):
    def test_video_ingredients_mode_prefers_generated_ai_first_frame_over_raw_product_ref(self) -> None:
        with H.sandbox() as sb:
            raw_ref = fx.make_ref_png(sb.root / "reference" / "raw_product.png")
            ai_img = fx.make_ref_png(sb.storage / "proj_1" / "scene_1_first_frame.jpg")

            # Case 1: AI image was generated in Step 1 (`image_ready` / `image_model_used` set) AND raw_ref also exists
            sc_with_ai = {
                "id": 1,
                "scene_order": 1,
                "ref_image_relpath": "reference/raw_product.png",
                "first_frame_relpath": "studio_storage/proj_1/scene_1_first_frame.jpg",
                "image_model_used": "🍌 Nano Banana Pro",
                "video_clip_relpath": "",
                "status": "image_ready",
            }
            imgs, kind = flow_render._resolve_video_ingredient_images(sc_with_ai, [raw_ref], use_first_frame=True, default_ref_path=None)
            self.assertEqual("ai_first_frame", kind)
            self.assertEqual([ai_img.resolve()], [p.resolve() for p in imgs])

            # Even after a video clip was already created once, retrying with `use_first_frame=True` still picks the AI image!
            sc_after_video = dict(sc_with_ai, video_clip_relpath="studio_storage/proj_1/scene_1_clip.mp4", status="completed")
            imgs2, kind2 = flow_render._resolve_video_ingredient_images(sc_after_video, [raw_ref], use_first_frame=True, default_ref_path=None)
            self.assertEqual("ai_first_frame", kind2)
            self.assertEqual([ai_img.resolve()], [p.resolve() for p in imgs2])

            # Case 2: User explicitly unchecks `use_first_frame` -> uses raw product reference image
            imgs_off, kind_off = flow_render._resolve_video_ingredient_images(sc_with_ai, [raw_ref], use_first_frame=False, default_ref_path=None)
            self.assertEqual("raw_ref_images", kind_off)
            self.assertEqual([raw_ref.resolve()], [p.resolve() for p in imgs_off])

            # Case 3: Step 1 Images was NEVER run (`image_model_used == ''`, `video_clip_relpath` already set -> 0.2s video thumb)
            # Retrying video must use the clean `raw_ref`, NOT feed a 0.2s screenshot of the defective video!
            sc_thumb_only = {
                "id": 1,
                "scene_order": 1,
                "ref_image_relpath": "reference/raw_product.png",
                "first_frame_relpath": "studio_storage/proj_1/scene_1_first_frame.jpg",
                "image_model_used": "",
                "video_clip_relpath": "studio_storage/proj_1/scene_1_clip.mp4",
                "status": "completed",
            }
            imgs_thumb, kind_thumb = flow_render._resolve_video_ingredient_images(sc_thumb_only, [raw_ref], use_first_frame=True, default_ref_path=None)
            self.assertEqual("raw_ref_images", kind_thumb)
            self.assertEqual([raw_ref.resolve()], [p.resolve() for p in imgs_thumb])

    def test_saving_completed_video_never_overwrites_real_ai_first_frame(self) -> None:
        with H.sandbox() as sb:
            H.run_vf("new", "keep-ai", "--json")
            fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
            pdir = sb.projects / "keep-ai"
            (pdir / "02_plan" / "plan.json").write_text(json.dumps(fx.make_plan("reference/demo_ref.png", [3.0])), encoding="utf-8")
            H.run_vf("plan-validate", "keep-ai", "--json")
            pid = int(json.loads((pdir / "project.json").read_text(encoding="utf-8"))["db_project_id"])

            conn = db.get_db()
            sc_row = dict(conn.execute("SELECT * FROM scenes WHERE project_id = ?", (pid,)).fetchone())
            sid = int(sc_row["id"])
            proj_dir = sb.storage / f"proj_{pid}"
            ai_img = fx.make_ref_png(proj_dir / f"scene_{sid}_first_frame.jpg")
            original_ai_bytes = ai_img.read_bytes()
            rel_ff = ai_img.relative_to(sb.root).as_posix()
            conn.execute(
                "UPDATE scenes SET first_frame_relpath = ?, image_model_used = '🍌 Nano Banana Pro', status = 'image_ready' WHERE id = ?",
                (rel_ff, sid),
            )
            conn.commit()
            sc_updated = dict(conn.execute("SELECT * FROM scenes WHERE id = ?", (sid,)).fetchone())
            conn.close()

            sample_mp4 = fx.make_clip(sb.root / "downloads" / "fake_flow.mp4", seconds=2.0)
            mp4_bytes = sample_mp4.read_bytes()

            class FakeResp:
                ok = True

                def body(self):
                    return mp4_bytes

            class FakeCtx:
                class request:
                    @staticmethod
                    def get(_url, timeout=60000):
                        return FakeResp()

            tr = flow_tracker.UserJobTracker()
            with mock.patch("sys.stdout"):
                ok = flow_render._save_completed_scene_video(
                    FakeCtx(),
                    proj_dir,
                    sc_updated,
                    "https://example.com/v.mp4",
                    force_regenerate=True,
                    total_scenes_in_run=1,
                    tracker=tr,
                )
            self.assertTrue(ok)
            # Even with force_regenerate=True and total_scenes_in_run=1, the AI image bytes remain untouched!
            self.assertEqual(original_ai_bytes, ai_img.read_bytes())

    def test_studio_retry_single_scene_respects_first_frame_toggle(self) -> None:
        studio_js = (H.REPO / "vforge/studio/static/js/studio.js").read_text(encoding="utf-8")
        body = studio_js[studio_js.index("async function retrySingleScene"):]
        body = body[:body.index("async function generateScenes")]
        self.assertNotIn("use_first_frame: false", body)
        self.assertIn("useFirstFrameToggle", body)


if __name__ == "__main__":
    unittest.main()
