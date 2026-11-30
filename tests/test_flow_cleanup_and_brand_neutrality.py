"""Phase 3: `flow-cleanup` safety, the generic packaging rule of plan-validate, and no brand data left in the code."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from vforge.flow import cleanup as flow_cleanup
from tests.parity import fixtures as fx
from tests.parity import harness as H

REPO = H.REPO


class FlowCleanupTests(unittest.TestCase):
    def _run(self, result: dict | None = None):
        with H.sandbox(), mock.patch.object(flow_cleanup, "run_cli_cleanup", return_value=result) as run:
            code, text = H.run_vf("flow-cleanup", "--yes", "--json")
            return code, H.extract_json(text), run

    def test_without_yes_nothing_runs_and_the_exit_code_is_an_input_error(self) -> None:
        with H.sandbox(), mock.patch.object(flow_cleanup, "run_cli_cleanup", side_effect=AssertionError("must not run")) as run:
            code, text = H.run_vf("flow-cleanup", "--json")
            data = H.extract_json(text)
            self.assertEqual(1, code)
            self.assertFalse(data["ok"])
            self.assertIn("--yes", data["summary"])
            run.assert_not_called()

    def test_with_yes_it_runs_once_and_reports_the_backup_folder(self) -> None:
        code, data, run = self._run({"ok": True, "reason": "done", "summary": "xong", "backup_dir": "B"})
        self.assertEqual(0, code, data)
        run.assert_called_once_with()
        self.assertEqual((True, "B", "flow-cleanup"), (data["ok"], data["backup_dir"], data["command"]))

    def test_an_expired_session_is_reported_as_a_failure_not_as_ok(self) -> None:
        code, data, _ = self._run({"ok": False, "reason": "session_expired", "summary": "Phiên hết hạn", "backup_dir": ""})
        self.assertEqual(2, code)
        self.assertFalse(data["ok"])
        self.assertIn("hết hạn", data["summary"])

    def test_no_specific_project_is_an_input_error(self) -> None:
        code, data, _ = self._run({"ok": False, "reason": "not_a_project", "summary": "x", "backup_dir": ""})
        self.assertEqual((1, False), (code, data["ok"]))

    def test_one_cleanup_module_with_no_side_effects_and_no_cookie_writes(self) -> None:
        source = (REPO / "vforge" / "flow" / "cleanup.py").read_text(encoding="utf-8")
        self.assertNotIn("UPDATE flow_accounts", source)
        self.assertNotIn("ORDER BY id DESC", source)
        self.assertNotIn("async_playwright", source)
        for gone in ("cleanup_tool.py", "cloud_cleanup.py"):
            self.assertFalse((REPO / "vforge" / "flow" / gone).exists(), gone)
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

    def test_no_rule_without_a_declaration_in_the_brief(self) -> None:
        # 2.0.0: no product-specific default token; the brief declares which images show only the inner product
        self.assertEqual([], self._warnings(None))

    def test_declared_inner_only_images_are_flagged(self) -> None:
        warnings = self._warnings({"sheet_only_refs": ["sheets_ref"]})
        self.assertEqual(1, len(warnings), warnings)
        self.assertIn("ảnh có mặt trước bao bì thật", warnings[0])

    def test_brief_can_name_the_sheet_only_images_and_the_real_packaging_image(self) -> None:
        warnings = self._warnings({"sheet_only_refs": ["sheets_ref"], "packaging_ref_images": ["reference/pouch_front.png"]})
        self.assertIn("`reference/pouch_front.png`", warnings[0])
        self.assertEqual([], self._warnings({"sheet_only_refs": ["something_else"]}))


class NoBrandDataInCodeTests(unittest.TestCase):
    def test_source_files_do_not_hard_code_brand_data(self) -> None:
        offenders = []
        for rel in ("vf.py", "vforge/core/database.py", "vforge/studio/server.py",
                    "vforge/flow/worker.py", "vforge/flow/common.py", "vforge/flow/cleanup.py", "vforge/flow/ui_labels.py",
                    "vforge/flow/campaign_project.py", "vforge/flow/matching.py"):
            text = (REPO / rel).read_text(encoding="utf-8").lower()
            offenders += [f"{rel}: {brand}" for brand in ("saiza", "papacart", "max-kleen", "work_saiza", "zensip") if brand in text]
        self.assertEqual([], offenders)

    def test_fresh_database_has_no_demo_projects(self) -> None:
        import vforge.core.database as db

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
