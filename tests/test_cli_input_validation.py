"""C-05: input handling of the CLI: unsafe slugs, corrupt JSON files, switchable DB sync, truthful thresholds."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from vforge.cli.commands import research as research_cmd
from tests.parity import fixtures as fx
from tests.parity import harness as H


def _project_with_plan(sb, slug="fx", plan=None):
    H.run_vf("new", slug, "--title", "FX", "--json")
    fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
    pdir = sb.projects / slug
    (pdir / "02_plan" / "plan.json").write_text(json.dumps(plan or fx.make_plan("reference/demo_ref.png")), encoding="utf-8")
    return pdir


class SlugSafetyTests(unittest.TestCase):
    def test_status_rejects_path_traversal_and_does_not_look_outside_projects(self) -> None:
        with H.sandbox() as sb:
            (sb.root / "evil").mkdir()
            for bad in ("../evil", "..", "a/b", "a\\b", "C:evil", " "):
                code, text = H.run_vf("status", bad, "--json")
                self.assertEqual(1, code, bad)
                self.assertFalse(H.extract_json(text)["ok"], bad)

    def test_new_with_a_slug_that_normalises_to_nothing_is_an_input_error(self) -> None:
        with H.sandbox() as sb:
            code, text = H.run_vf("new", "///", "--json")
            self.assertEqual(1, code)
            self.assertEqual([], [p for p in sb.projects.iterdir()])

    def test_research_add_uses_the_same_slug_normalisation_as_new(self) -> None:
        with H.sandbox() as sb, mock.patch.object(research_cmd, "analyze_references", lambda a: None):
            code, _ = H.run_vf("research-add", "My Project", "--urls", "x", "--json")
            self.assertEqual(0, code)
            self.assertTrue((sb.projects / "my-project" / "01_research" / "refs").is_dir())
            self.assertFalse((sb.projects / "my project").exists())

    def test_research_add_traversal_slug_stays_inside_projects(self) -> None:
        with H.sandbox() as sb, mock.patch.object(research_cmd, "analyze_references", lambda a: None):
            H.run_vf("research-add", "../evil", "--urls", "x", "--json")
            self.assertFalse((sb.root / "evil").exists())
            self.assertTrue((sb.projects / "evil").is_dir())


class CorruptJsonTests(unittest.TestCase):
    def test_corrupt_plan_json_is_an_input_error_not_a_traceback(self) -> None:
        with H.sandbox() as sb:
            pdir = _project_with_plan(sb)
            (pdir / "02_plan" / "plan.json").write_text("{bad json", encoding="utf-8")
            code, text = H.run_vf("plan-validate", "fx", "--json")
            data = H.extract_json(text)
            self.assertEqual(1, code)
            self.assertFalse(data["ok"])
            self.assertIn("plan.json", data["summary"])

    def test_corrupt_brief_and_manifest_are_input_errors(self) -> None:
        with H.sandbox() as sb:
            pdir = _project_with_plan(sb)
            (pdir / "01_research" / "brief.json").write_text("not json", encoding="utf-8")
            code, text = H.run_vf("brief-validate", "fx", "--json")
            self.assertEqual(1, code)
            self.assertIn("brief.json", H.extract_json(text)["summary"])
            (pdir / "project.json").write_text("[", encoding="utf-8")
            code, text = H.run_vf("status", "fx", "--json")
            self.assertEqual(1, code)
            self.assertIn("project.json", H.extract_json(text)["summary"])


class PlanValidateTests(unittest.TestCase):
    def test_no_sync_db_flag_skips_the_database(self) -> None:
        with H.sandbox() as sb:
            pdir = _project_with_plan(sb)
            code, text = H.run_vf("plan-validate", "fx", "--no-sync-db", "--json")
            data = H.extract_json(text)
            self.assertEqual(0, code, data)
            self.assertEqual(0, data["db_project_id"])  # nothing was synced by this command
            import vforge.core.database as db
            conn = db.get_db()
            try:  # `vf new` registers the video (0 scenes); --no-sync-db must not add the plan's scenes
                self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0])
            finally:
                conn.close()

    def test_sync_db_is_still_the_default(self) -> None:
        with H.sandbox() as sb:
            _project_with_plan(sb)
            code, text = H.run_vf("plan-validate", "fx", "--json")
            self.assertGreater(H.extract_json(text)["db_project_id"], 0)

    def test_duration_check_enforces_the_configured_six_second_cap(self) -> None:
        with H.sandbox() as sb:
            plan = fx.make_plan("reference/demo_ref.png", [9.0, 2.0, 2.0])
            _project_with_plan(sb, plan=plan)
            code, text = H.run_vf("plan-validate", "fx", "--json")
            data = H.extract_json(text)
            self.assertEqual(1, code)
            errors = " ".join(data["errors"])
            self.assertIn("1.5", errors)
            self.assertIn("6.0", errors)
            self.assertNotIn("8.0", errors)


if __name__ == "__main__":
    unittest.main()
