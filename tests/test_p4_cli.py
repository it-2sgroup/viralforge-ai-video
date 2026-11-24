"""Phase 4: one CLI package. `vf.py` / `viralforge.py` are thin entrypoints, every command lives in vforge/cli, and the
lower-level commands are reachable from both entrypoints with identical behaviour."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.test_workspace import make_workspace, run_cli
from tests.parity import harness as H

REPO = H.REPO

VF_COMMANDS = {
    "new", "status", "flow-doctor", "flow-login", "flow-rotate", "research-add", "brief-validate", "plan-validate", "gen",
    "edit", "retry", "flow-accounts", "batch", "flow-cleanup", "workspace",
    "research-niche", "analyze-url", "plan", "generate", "postprod",
}


class EntrypointTests(unittest.TestCase):
    def test_entrypoints_are_thin_shims(self) -> None:
        for name in ("vf.py", "viralforge.py"):
            text = (REPO / name).read_text(encoding="utf-8")
            self.assertLess(len(text.splitlines()), 40, name)
            self.assertNotIn("def cmd_", text, name)
            self.assertIn("vf_boot.configure", text, name)

    def test_command_modules_stay_small(self) -> None:
        for path in sorted((REPO / "vforge" / "cli").rglob("*.py")):
            self.assertLess(len(path.read_text(encoding="utf-8").splitlines()), 400, path.name)

    def test_vf_lists_every_command_including_the_lower_level_ones(self) -> None:
        code, _data, out = run_cli("-h")
        self.assertEqual(0, code, out)
        for command in VF_COMMANDS:
            self.assertIn(command, out, command)

    def test_viralforge_py_still_exposes_its_five_commands(self) -> None:
        env = {**os.environ, "PYTHONUTF8": "1"}
        res = subprocess.run([sys.executable, str(REPO / "viralforge.py"), "-h"], capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(REPO))
        self.assertEqual(0, res.returncode, res.stderr)
        for command in ("research-niche", "analyze-url", "plan", "generate", "postprod"):
            self.assertIn(command, res.stdout)


class LegacyAliasTests(unittest.TestCase):
    def test_research_niche_gives_identical_files_from_vf_and_from_viralforge_py(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            wsdir = make_workspace(base)
            env = {"VF_WORKSPACE": str(wsdir), "PYTHONUTF8": "1"}
            full_env = {**{k: v for k, v in os.environ.items() if k != "VF_WORKSPACE"}, **env}
            out_a, out_b = base / "a", base / "b"
            idea = "review bình giữ nhiệt"
            res_a = subprocess.run([sys.executable, str(REPO / "vf.py"), "research-niche", "--idea", idea, "--out", str(out_a)],
                                   capture_output=True, text=True, encoding="utf-8", env=full_env, cwd=str(REPO))
            res_b = subprocess.run([sys.executable, str(REPO / "viralforge.py"), "research-niche", "--idea", idea, "--out", str(out_b)],
                                   capture_output=True, text=True, encoding="utf-8", env=full_env, cwd=str(REPO))
            self.assertEqual(0, res_a.returncode, res_a.stderr)
            self.assertEqual(0, res_b.returncode, res_b.stderr)
            files_a = sorted(p.name for p in out_a.rglob("*") if p.is_file())
            self.assertTrue(files_a, "research-niche wrote nothing")
            self.assertEqual(files_a, sorted(p.name for p in out_b.rglob("*") if p.is_file()))
            for name in files_a:
                if name.endswith(".json"):
                    self.assertEqual(
                        json.loads((out_a / name).read_text(encoding="utf-8")),
                        json.loads((out_b / name).read_text(encoding="utf-8")),
                        name,
                    )
            profile = json.loads((out_a / "01_idea_research.json").read_text(encoding="utf-8"))
            self.assertIn("Bình giữ nhiệt Demo", profile["product_name_vi"])  # niche came from examples/niches


if __name__ == "__main__":
    unittest.main()
