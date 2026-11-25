"""The edit plan `vf edit` exports for short-video-kit: the current kit format, and (when the kit is available on this
machine, via SVK_ROOT) that the kit really compiles and checks it."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from vforge.cli import svk_plan as sp


def scene(order, dur=2.5, phase="SCENE", trans="pushCut", cam="push 1.00>1.10", desc="Mô tả", vo="", ost=""):
    return {"scene_order": order, "duration_sec": dur, "phase_label": phase, "transition_type": trans, "camera_move": cam,
            "description_vi": desc, "voiceover_vi": vo, "on_screen_text": ost}


class MappingTests(unittest.TestCase):
    def test_beat_types_come_from_the_label_then_from_the_position(self) -> None:
        self.assertEqual("HOOK", sp.beat_type("HOOK", 3, 9))
        self.assertEqual("PROBLEM", sp.beat_type("Pain point", 2, 9))
        self.assertEqual("REVEAL", sp.beat_type("PROOF", 5, 9))
        self.assertEqual("CTA-CLOSE", sp.beat_type("CTA", 8, 9))
        self.assertEqual(("HOOK", "DEMO", "CTA-CLOSE"), (sp.beat_type("SCENE-01", 1, 9), sp.beat_type("SCENE-05", 5, 9), sp.beat_type("SCENE-09", 9, 9)))

    def test_transitions_the_kit_does_not_know_become_a_plain_cut(self) -> None:
        self.assertEqual("–", sp.transition("pushCut", 1))
        self.assertEqual("pushCut", sp.transition("pushCut", 2))
        self.assertEqual("wipe right +flash", sp.transition("wipe right +flash", 3))
        self.assertEqual("cut", sp.transition("spin-around", 4))
        self.assertEqual("cut", sp.transition("", 4))

    def test_only_camera_moves_the_kit_parses_are_passed_on(self) -> None:
        for ok in ("push 1.00>1.12", "pull 1.2>1.0", "pan left 6%", "pan right", "hold", "hold 1.1"):
            self.assertEqual(ok, sp.camera(ok))
        for bad in ("pan left>right slow", "track forward low", "handheld slight", ""):
            self.assertEqual("", sp.camera(bad))

    def test_cells_never_contain_pipes_or_line_breaks(self) -> None:
        self.assertEqual("a / b c", sp.cell("a | b\nc"))


class PlanTests(unittest.TestCase):
    def plan(self, **kw):
        scenes = [scene(1, phase="HOOK", ost="Bài kiểm tra"), scene(2), scene(3, phase="CTA", ost="Mua ngay", vo="Chốt đơn")]
        args = dict(title="Video | thử", scenes=scenes, clip_names=["shot_01.mp4", "shot_02.mp4", "shot_03.mp4"], speed=1.55, has_voice=False, raw_clips=[False, False, False])
        args.update(kw)
        return sp.build_edit_plan(**args)

    def test_header_tables_and_columns_of_the_current_kit_format(self) -> None:
        md = self.plan()
        self.assertIn("**Playbook:** product-demo", md)
        self.assertIn("## Scenes", md)
        self.assertIn("| # | Start | End | Source | In | Type | Transition | Camera | Speed | Shot | Audio |", md)
        self.assertIn("| # | Start | End | Component | Zone | Tone | Content |", md)
        self.assertNotIn("Shot List", md)  # the old format the kit no longer reads
        self.assertIn("# Edit Plan — Video / thử", md)

    def test_scenes_tile_the_timeline_with_the_planned_durations(self) -> None:
        md = self.plan()
        self.assertIn("| 1 | 0.00 | 2.50 | shot_01.mp4 | 0.0 | HOOK | – |", md)
        self.assertIn("| 2 | 2.50 | 5.00 | shot_02.mp4 | 0.0 | DEMO | pushCut |", md)
        self.assertIn("| 3 | 5.00 | 7.50 | shot_03.mp4 | 0.0 | CTA-CLOSE | pushCut |", md)
        self.assertIn("**Target runtime:** 7.5s", md)

    def test_finished_shots_get_no_speed_and_raw_clips_get_the_project_speed(self) -> None:
        self.assertNotIn("1.55x", self.plan())
        md = self.plan(raw_clips=[False, True, False])
        row2 = next(r for r in md.splitlines() if r.startswith("| 2 |"))
        self.assertIn("| 1.55x |", row2)
        self.assertNotIn("1.55x", next(r for r in md.splitlines() if r.startswith("| 1 |")))

    def test_audio_column_follows_the_voice(self) -> None:
        none = self.plan(has_voice=False)
        self.assertNotIn("| VO |", none)
        voiced = self.plan(has_voice=True)
        self.assertIn("| VO |", next(r for r in voiced.splitlines() if r.startswith("| 3 |")))
        self.assertNotIn("| VO |", next(r for r in voiced.splitlines() if r.startswith("| 2 |")))  # no line, no VO

    def test_on_screen_text_becomes_title_overlays_in_zones_and_tones(self) -> None:
        md = self.plan()
        self.assertIn("| 1 | 0.00 | 2.40 | title | top | – | style=outline; lines=Bài kiểm tra |", md)
        self.assertIn("| 2 | 5.00 | 7.40 | title | lower | cta | style=outline; lines=Mua ngay |", md)

    def test_no_text_no_overlay_rows_and_the_voice_script_lists_spoken_scenes(self) -> None:
        md = self.plan(scenes=[scene(1), scene(2, vo="Một câu")], clip_names=["shot_01.mp4", "shot_02.mp4"], raw_clips=[False, False])
        overlays = md.split("## Overlays")[1].split("## Voiceover script")[0]
        self.assertNotIn("title", overlays)
        self.assertIn("| 2 | Một câu |", md)


KIT = Path(os.environ.get("SVK_ROOT", "")) if os.environ.get("SVK_ROOT") else None


@unittest.skipUnless(KIT and (KIT / "skill" / "short-video-editing" / "scripts" / "plan_to_project.py").is_file(), "short-video-kit not available (set SVK_ROOT)")
class RealKitTests(unittest.TestCase):
    def test_the_kit_compiles_and_accepts_an_exported_plan(self) -> None:
        scripts = KIT / "skill" / "short-video-editing" / "scripts"
        scenes = [scene(i, dur=3.0, phase="HOOK" if i == 1 else ("CTA" if i == 9 else "DEMO"), cam="push 1.00>1.10" if i % 2 else "track left slow", ost="Chữ" if i in (1, 9) else "", vo="câu " + str(i)) for i in range(1, 10)]
        md = sp.build_edit_plan("Kit thử", scenes, [f"shot_{i:02d}.mp4" for i in range(1, 10)], 1.55, False, [False] * 9)
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "edit-plan.md"
            plan.write_text(md, encoding="utf-8")
            out = Path(tmp) / "project.json"
            res = subprocess.run(
                [sys.executable, str(scripts / "plan_to_project.py"), str(plan), "--out", str(out), "--platform", "tiktok", "--playbook", sp.PLAYBOOK, "--auto-camera"],
                capture_output=True, text=True,
            )
            self.assertEqual(0, res.returncode, res.stderr or res.stdout)
            self.assertTrue(out.is_file())
            chk = subprocess.run([sys.executable, str(scripts / "pacing_checker.py"), str(plan)], capture_output=True, text=True)
            self.assertNotIn("FAIL", chk.stdout + chk.stderr, chk.stdout)


if __name__ == "__main__":
    unittest.main()
