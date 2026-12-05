"""One CLI package. `vf.py` is a thin entrypoint, every command lives in vforge/cli, and the old lower-level commands
(and `viralforge.py`) are gone since 2.0.0."""
from __future__ import annotations

import unittest

from tests.test_workspace import run_cli
from tests.parity import harness as H

REPO = H.REPO

VF_COMMANDS = {
    "new", "campaign", "scene-model", "edit-request", "step", "status", "flow-doctor", "flow-login", "flow-rotate",
    "research-add", "research-plan", "source", "research-check", "brief-validate", "plan-validate", "gen", "edit",
    "upscale", "retry", "flow-accounts", "batch", "flow-cleanup", "plan-export", "new-workspace", "verify", "check-clean",
    "studio", "workspace", "preflight", "flow-collect", "images-clear", "autonomy", "compose", "checklist", "time", "sync",
}
REMOVED_COMMANDS = ("research-niche", "analyze-url", "generate", "postprod")


class EntrypointTests(unittest.TestCase):
    def test_entrypoints_are_thin_shims(self) -> None:
        for name in ("vf.py", "flow_web_studio.py"):
            text = (REPO / name).read_text(encoding="utf-8")
            self.assertLess(len(text.splitlines()), 60, name)
            self.assertNotIn("def cmd_", text, name)
            self.assertIn("vf_boot.configure", text, name)
        for gone in ("viralforge.py", "run_web_studio.bat", "vforge/cli/legacy.py"):
            self.assertFalse((REPO / gone).exists(), gone)

    def test_command_modules_stay_small(self) -> None:
        for path in sorted((REPO / "vforge" / "cli").rglob("*.py")):
            self.assertLess(len(path.read_text(encoding="utf-8").splitlines()), 400, path.name)

    def test_vf_lists_every_command_and_none_of_the_removed_ones(self) -> None:
        code, _data, out = run_cli("-h")
        self.assertEqual(0, code, out)
        for command in VF_COMMANDS:
            self.assertIn(command, out, command)
        usage = out.split("positional arguments")[0]
        for command in REMOVED_COMMANDS:
            self.assertNotIn(command, usage, command)


if __name__ == "__main__":
    unittest.main()
