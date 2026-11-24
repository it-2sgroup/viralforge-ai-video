"""Phase 3: `flow-cleanup` safety, the generic packaging rule of plan-validate, and no brand data left in the code."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from flow_studio_app import flow_cleanup_tool
from tests.parity import fixtures as fx
from tests.parity import harness as H

REPO = H.REPO


class FlowCleanupTests(unittest.TestCase):
    def test_without_yes_nothing_runs_and_the_exit_code_is_an_input_error(self) -> None:
        with H.sandbox(), mock.patch.object(flow_cleanup_tool, "run", side_effect=AssertionError("must not run")) as run:
            code, text = H.run_vf("flow-cleanup", "--json")
            data = H.extract_json(text)
            self.assertEqual(1, code)
            self.assertFalse(data["ok"])
            self.assertIn("--yes", data["summary"])
            run.assert_not_called()

    def test_with_yes_it_runs_once(self) -> None:
        with H.sandbox(), mock.patch.object(flow_cleanup_tool, "run") as run:
            code, text = H.run_vf("flow-cleanup", "--yes", "--json")
            self.assertEqual(0, code, text)
            run.assert_called_once_with()

    def test_importing_the_tool_has_no_side_effects_and_never_writes_cookies_to_the_db(self) -> None:
        source = (REPO / "flow_studio_app" / "flow_cleanup_tool.py").read_text(encoding="utf-8")
        self.assertNotIn("UPDATE flow_accounts", source)
        self.assertNotIn("CLOUD_BACKUP_DIR.mkdir(parents=True, exist_ok=True)\n\n\nfrom", source)
        self.assertFalse((REPO / "cleanup_flow_cloud.py").exists())


class PackagingRuleTests(unittest.TestCase):
    def _warnings(self, brief_patch: dict | None) -> list[str]:
        with H.sandbox() as sb:
            H.run_vf("new", "fx", "--title", "FX", "--json")
            pdir = sb.projects / "fx"
            fx.make_ref_png(sb.root / "reference" / "bottle_sheets_ref.png")
            plan = fx.make_plan("reference/bottle_sheets_ref.png")
            plan["scenes"][0]["video_prompt"] += " The character holds the blue pouch packaging."
            (pdir / "02_plan" / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            if brief_patch is not None:
                brief_path = pdir / "01_research" / "brief.json"
                brief = json.loads(brief_path.read_text(encoding="utf-8"))
                brief.update(brief_patch)
                brief_path.write_text(json.dumps(brief), encoding="utf-8")
            code, text = H.run_vf("plan-validate", "fx", "--no-sync-db", "--json")
            return [w for w in H.extract_json(text)["warnings"] if "bao bì" in w]

    def test_default_rule_still_flags_sheets_only_reference_images(self) -> None:
        warnings = self._warnings(None)
        self.assertEqual(1, len(warnings), warnings)
        self.assertIn("ảnh có mặt trước bao bì thật", warnings[0])
        self.assertNotIn("saiza", warnings[0].lower())

    def test_brief_can_name_the_sheet_only_images_and_the_real_packaging_image(self) -> None:
        warnings = self._warnings({"packaging_ref_images": ["reference/pouch_front.png"]})
        self.assertIn("`reference/pouch_front.png`", warnings[0])
        self.assertEqual([], self._warnings({"sheet_only_refs": ["something_else"]}))


class NoBrandDataInCodeTests(unittest.TestCase):
    def test_source_files_do_not_hard_code_brand_data(self) -> None:
        offenders = []
        for rel in ("vf.py", "viralforge.py", "flow_studio_app/database.py", "flow_studio_app/server.py",
                    "flow_studio_app/flow_worker.py", "flow_studio_app/flow_common.py"):
            text = (REPO / rel).read_text(encoding="utf-8").lower()
            offenders += [f"{rel}: {brand}" for brand in ("saiza", "papacart", "max-kleen", "work_saiza") if brand in text]
        self.assertEqual([], offenders)

    def test_fresh_database_has_no_demo_projects(self) -> None:
        import flow_studio_app.database as db

        with H.sandbox():
            conn = db.get_db()
            try:
                self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0])
                self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0])
            finally:
                conn.close()

    def test_removed_dead_modules_are_really_gone(self) -> None:
        for rel in ("viral_cloner.py", "flow_auto.py", "clear_studio_media.py", "prepare_fixed_model_project5.py",
                    "generate_elevenlabs_voice_and_mux.py", "viral_cloner/flow_studio_engine.py", "viral_cloner/web_ui.html",
                    "viral_cloner/generator.py", "viral_cloner/motif_synthesizer.py", "viral_cloner/flow_generator.py"):
            self.assertFalse((REPO / rel).exists(), rel)


if __name__ == "__main__":
    unittest.main()
