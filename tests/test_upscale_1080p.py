"""720p -> 1080p Full HD upscaling & direct 1080p assembly tests (`vforge.media.upscale`, `vf upscale`, `vf edit --resolution 1080p`, Web Studio API)."""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

import vforge.core.database as db
import vforge.studio.server as srv
from vforge.media import assemble as media_assemble
from vforge.media import upscale as media_upscale
from tests.parity import fixtures as fx
from tests.parity import harness as H

ADMIN = {"id": 1, "role": "admin", "display_name": "Admin"}


def vf(*argv: str) -> tuple:
    code, out = H.run_vf(*argv, "--json")
    return code, H.extract_json(out)


def make_voiced_clip(path: Path, seconds: float = 2.0, size: str = "720x1280") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", f"testsrc=size={size}:rate=24:duration={seconds}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-shortest", str(path),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    return path


class UpscaleEngineAndCliTests(unittest.TestCase):
    def test_aspect_and_target_1080p_table(self) -> None:
        self.assertEqual((720, 1280), media_assemble.aspect_to_size("9:16", "720p"))
        self.assertEqual((1080, 1920), media_assemble.aspect_to_size("9:16", "1080p"))
        self.assertEqual((1920, 1080), media_assemble.aspect_to_size("16:9", "1080p"))
        self.assertEqual((1080, 1440), media_assemble.aspect_to_size("3:4", "1080p"))
        self.assertEqual((1440, 1080), media_assemble.aspect_to_size("4:3", "1080p"))
        self.assertEqual((1080, 1080), media_assemble.aspect_to_size("1:1", "1080p"))
        self.assertEqual((1080, 1920), media_upscale.target_1080p_size(720, 1280))
        self.assertEqual((1920, 1080), media_upscale.target_1080p_size(1280, 720))

    def test_check_flag_reports_ffmpeg_filters(self) -> None:
        with H.sandbox():
            code, res = vf("upscale", "--check")
            self.assertEqual(0, code, res)
            self.assertTrue(res["ffmpeg_available"])
            self.assertIn("crisp", res["presets_available"])
            self.assertIn("ultra", res["presets_available"])

    def test_standalone_file_upscale_720p_to_1080p_preserves_audio_and_blocks_outside_workspace(self) -> None:
        with H.sandbox() as sb:
            src_v = make_voiced_clip(sb.root / "downloads" / "sample_720p.mp4", seconds=1.5, size="720x1280")
            before = media_upscale.probe_video(src_v)
            self.assertEqual((720, 1280, True), (before["width"], before["height"], before["has_audio"]))

            code, res = vf("upscale", "--file", "downloads/sample_720p.mp4", "--preset", "crisp")
            self.assertEqual(0, code, res)
            out_v = sb.root / "downloads" / "sample_720p_1080p.mp4"
            self.assertTrue(out_v.is_file())
            after = media_upscale.probe_video(out_v)
            self.assertEqual((1080, 1920, True), (after["width"], after["height"], after["has_audio"]))

            # Landscape 1280x720 -> 1920x1080 with `ultra` preset
            src_h = fx.make_clip(sb.root / "downloads" / "horiz_720p.mp4", seconds=1.2, size="1280x720")
            dst_h = sb.root / "downloads" / "horiz_1080p.mp4"
            rep_h = media_upscale.upscale_video_file(src_h, dst_h, preset="ultra")
            self.assertEqual("1920x1080", rep_h["to_resolution"])

            # Path outside workspace is blocked
            bad_code, bad_res = vf("upscale", "--file", "../outside.mp4")
            self.assertEqual(1, bad_code)
            self.assertFalse(bad_res["ok"])

    def test_project_edit_1080p_and_vf_upscale_project_and_studio_endpoints(self) -> None:
        with H.sandbox() as sb:
            vf("new", "hd-demo")
            fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
            plan = fx.make_plan("reference/demo_ref.png", [2.0, 2.0])
            pdir = sb.projects / "hd-demo"
            (pdir / "02_plan" / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            self.assertEqual(0, vf("plan-validate", "hd-demo")[0])
            pid = int(json.loads((pdir / "project.json").read_text(encoding="utf-8"))["db_project_id"])

            conn = db.get_db()
            scenes = conn.execute("SELECT id, scene_order FROM scenes WHERE project_id = ? ORDER BY scene_order", (pid,)).fetchall()
            sdir = sb.storage / f"proj_{pid}"
            for sc in scenes:
                clip = fx.make_clip(sdir / f"scene_{sc['id']}_clip.mp4", seconds=3.5, size="720x1280")
                conn.execute("UPDATE scenes SET video_clip_relpath = ? WHERE id = ?", (clip.relative_to(sb.root).as_posix(), sc["id"]))
            conn.commit()
            conn.close()

            # 1. Default `vf edit` keeps 720x1280
            code720, _ = vf("edit", "hd-demo")
            self.assertEqual(0, code720)
            m_info_720 = media_upscale.probe_video(pdir / "04_edit" / "merged_master.mp4")
            self.assertEqual((720, 1280), (m_info_720["width"], m_info_720["height"]))

            # 2. `vf upscale <slug> --scenes 1 --preset fast` upgrades both scene #1 clip AND master to 1080x1920
            code_up, res_up = vf("upscale", "hd-demo", "--scenes", "1", "--preset", "fast")
            self.assertEqual(0, code_up, res_up)
            m_info_1080 = media_upscale.probe_video(pdir / "04_edit" / "merged_master_1080p.mp4")
            self.assertEqual((1080, 1920), (m_info_1080["width"], m_info_1080["height"]))
            sc1_info = media_upscale.probe_video(pdir / "03_assets" / "videos" / "scene_01_clip.mp4")
            self.assertEqual((1080, 1920), (sc1_info["width"], sc1_info["height"]))
            # Backup of original 720p clip is preserved in studio_storage
            self.assertTrue((sdir / f"scene_{scenes[0]['id']}_clip_720p.mp4").is_file())

            # 3. `vf edit <slug> --resolution 1080p` assembles directly in 1080x1920
            code_ed1080, res_ed1080 = vf("edit", "hd-demo", "--resolution", "1080p")
            self.assertEqual(0, code_ed1080, res_ed1080)
            self.assertEqual("1080p", res_ed1080["resolution"])
            direct_1080 = media_upscale.probe_video(pdir / "04_edit" / "merged_master.mp4")
            self.assertEqual((1080, 1920), (direct_1080["width"], direct_1080["height"]))

            # 4. Studio API single-scene upscale & project detail 1080p link
            sc2_id = int(scenes[1]["id"])
            api_sc = srv.api_upscale_scene(sc2_id, preset="fast", user=ADMIN)
            self.assertTrue(api_sc["ok"])
            self.assertEqual("1080x1920", api_sc["to_resolution"])
            detail = srv.api_get_project_detail(pid, user=ADMIN)["project"]
            self.assertIsNotNone(detail["merged_1080p_url"])
            self.assertTrue(any(p["key"] == "crisp" for p in detail["upscale_presets"]))


if __name__ == "__main__":
    unittest.main()
