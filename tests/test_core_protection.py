"""Protection of the Core (2.0.0): central defaults, the workspace write guard, sealing / integrity check, the Claude
Code hook, `new-workspace` and `workspace upgrade`. No network, no browser; everything happens in temp folders."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vforge.config import defaults
from vforge.core import guard_hook, integrity, paths
from vforge.core import workspace as ws


def as_workspace(root: Path):
    """Pretend `root` is the active workspace."""
    return mock.patch.object(paths, "get_resolution", lambda: paths.Resolution(Path(root), "workspace", "env"))


class DefaultsTests(unittest.TestCase):
    def setUp(self) -> None:
        names = set(defaults.ENV_OVERRIDES.values())
        self._env = mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if k not in names}, clear=True)
        self._env.start()
        self.addCleanup(self._env.stop)

    def test_default_env_and_workspace_config_in_that_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with as_workspace(Path(tmp)):
                self.assertEqual(defaults.DEFAULTS["speed_multiplier"], defaults.get("speed_multiplier"))
                (Path(tmp) / "config.json").write_text(json.dumps({"speed_multiplier": 1.3, "market": "US"}), encoding="utf-8")
                self.assertEqual(1.3, defaults.get("speed_multiplier"))
                self.assertEqual("US", defaults.get("market"))
                with mock.patch.dict(os.environ, {"DEFAULT_SPEED_MULTIPLIER": "1.2"}):
                    self.assertEqual(1.2, defaults.get("speed_multiplier"))

    def test_speed_is_clamped_and_unknown_keys_fail_loudly(self) -> None:
        self.assertEqual(defaults.DEFAULTS["speed_max"], defaults.speed(9))
        self.assertEqual(defaults.DEFAULTS["speed_min"], defaults.speed(0.1))
        self.assertEqual(defaults.DEFAULTS["speed_multiplier"], defaults.speed(None))
        with self.assertRaises(KeyError):
            defaults.get("no_such_key")

    def test_no_business_constant_is_scattered_through_the_code(self) -> None:
        root = paths.TOOLKIT_ROOT / "vforge"
        offenders = []
        for path in root.rglob("*.py"):
            if path.parent.name == "config":
                continue
            text = path.read_text(encoding="utf-8")
            for needle in ("or 1.55", "default=1.55", "default=37.5", "pNInz6obpgDQGcFmaJgB"):
                if needle in text:
                    offenders.append(f"{path.relative_to(paths.TOOLKIT_ROOT)}: {needle}")
        self.assertEqual([], offenders)


class EnsureInWorkspaceTests(unittest.TestCase):
    def test_inside_is_allowed_outside_and_core_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other:
            root = Path(tmp)
            with as_workspace(root):
                self.assertEqual((root / "projects" / "a").resolve(), paths.ensure_in_workspace("projects/a"))
                with self.assertRaises(paths.WorkspaceError):
                    paths.ensure_in_workspace(Path(other) / "x.json")
                with self.assertRaises(paths.WorkspaceError):
                    paths.ensure_in_workspace("../escape.txt")
                with self.assertRaises(paths.WorkspaceError):
                    paths.ensure_in_workspace(paths.TOOLKIT_ROOT / "vf.py")

    def test_a_workspace_that_contains_the_core_is_invalid(self) -> None:
        res = paths._validate(paths.TOOLKIT_ROOT.parent, "env")
        self.assertEqual("invalid", res.mode)


class IntegrityTests(unittest.TestCase):
    def _core(self, base: Path) -> Path:
        core = base / "core"
        (core / "pkg").mkdir(parents=True)
        (core / "vf.py").write_text("print('vf')\n", encoding="utf-8")
        (core / "pkg" / "mod.py").write_text("X = 1\n", encoding="utf-8")
        return core

    def test_seal_then_detect_modified_missing_and_extra_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            core = self._core(Path(tmp))
            self.assertEqual(2, integrity.seal(core)["sealed"])
            self.assertTrue(integrity.check(core)["clean"])
            (core / "pkg" / "mod.py").write_text("X = 2\n", encoding="utf-8")
            (core / "vf.py").unlink()
            (core / "notes.txt").write_text("agent was here", encoding="utf-8")
            state = integrity.check(core)
            self.assertFalse(state["clean"])
            self.assertEqual(("installed", ["pkg/mod.py"], ["vf.py"], ["notes.txt"]),
                             (state["mode"], state["modified"], state["missing"], state["extra"]))

    def test_a_corrupt_seal_is_dirty_not_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            core = self._core(Path(tmp))
            (core / paths.INSTALL_FILE).write_text("{not json", encoding="utf-8")
            self.assertFalse(integrity.check(core)["clean"])

    def test_dev_checkout_allows_local_tooling_but_not_data_or_secrets(self) -> None:
        self.assertTrue(integrity._allowed_ignored(".claude/settings.local.json"))
        self.assertTrue(integrity._allowed_ignored("vforge/__pycache__/"))
        self.assertFalse(integrity._allowed_ignored(".env"))
        self.assertFalse(integrity._allowed_ignored("studio_storage/"))
        self.assertFalse(integrity._allowed_ignored("flow_cookies.txt"))


class GuardHookTests(unittest.TestCase):
    CORE = paths.TOOLKIT_ROOT

    def decide(self, tool: str, **tool_input) -> str:
        return guard_hook.decide({"tool_name": tool, "tool_input": tool_input}, self.CORE)

    def test_file_tools_cannot_touch_the_core(self) -> None:
        self.assertTrue(self.decide("Edit", file_path=str(self.CORE / "vforge" / "cli" / "main.py")))
        self.assertTrue(self.decide("Write", file_path=str(self.CORE / "new.txt").replace("\\", "/")))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual("", self.decide("Write", file_path=str(Path(tmp) / "projects" / "a" / "plan.json")))

    def test_shell_writes_into_the_core_are_blocked_reads_are_not(self) -> None:
        core = str(self.CORE)
        posix = core.replace("\\", "/")
        self.assertTrue(self.decide("Bash", command=f"sed -i 's/a/b/' {posix}/vf.py"))
        self.assertTrue(self.decide("PowerShell", command=f"Set-Content '{core}\\vf.py' 'x'"))
        self.assertTrue(self.decide("Bash", command=f"git -C {posix} checkout -- ."))
        self.assertTrue(self.decide("Bash", command=f"echo x > {posix}/notes.txt"))
        self.assertEqual("", self.decide("Bash", command=f"cat {posix}/AGENTS.md 2>/dev/null"))
        self.assertEqual("", self.decide("Bash", command="ls projects && cat projects/a/02_plan/plan.json"))
        if len(posix) > 1 and posix[1] == ":":  # Git Bash spelling of a Windows drive
            self.assertTrue(self.decide("Bash", command=f"rm -rf /{posix[0].lower()}{posix[2:]}/vforge"))

    def test_switching_guards_off_or_printing_secrets_is_blocked(self) -> None:
        self.assertTrue(self.decide("Bash", command="VF_DEV=1 ./vf gen demo"))
        self.assertTrue(self.decide("PowerShell", command="$env:VF_ALLOW_LEGACY='1'; .\\vf gen demo"))
        self.assertTrue(self.decide("Bash", command="cat .env"))
        self.assertTrue(self.decide("PowerShell", command="Get-Content flow_cookies.txt"))
        self.assertEqual("", self.decide("Bash", command="./vf workspace doctor --json"))

    def test_only_a_command_that_really_reads_a_secret_or_writes_the_core_is_blocked(self) -> None:
        """2.3.0: the NAME of a secret in prose, a search pattern or `.env.example`, and a Core folder that is only listed or
        read, used to block normal work."""
        core = str(self.CORE).replace("\\", "/")
        allowed = [
            'git commit -m "fix type of .env handling"',
            'echo "cat .env"',
            "grep -n VF_DEV docs/DEVELOPMENT.md",
            'grep -n ".env" README.md',
            "cat .env.example",
            "cat flow_cookies.example.txt",
            f"ls {core}/docs",
            f'grep -rn "copy" {core}/vforge',
            f"cat {core}/vforge/core/paths.py",
            f"cp {core}/AGENTS.md ./AGENTS.copy",
            f"git -C {core} log --oneline",
            "cat autonomy.json",
        ]
        for command in allowed:
            self.assertEqual("", self.decide("Bash", command=command), command)
        blocked = [
            "cat .env",
            "grep -f .env notes.txt",
            "cp .env /tmp/leak",
            "sqlite3 flow_studio.db 'select * from flow_accounts'",
            "cat < .env",
            "echo $(cat .env)",
            "bash -c 'cat flow_cookies.txt'",
            "python -c \"print(open('.env').read())\"",
            "export VF_DEV=1",
            f"cp notes.txt {core}/docs/",
            f"tar -xf a.tgz -C {core}",
            f"pip install --target {core} somepkg",
            f"python -c \"open('{core}/x.py','w').write('1')\"",
        ]
        for command in blocked:
            self.assertTrue(self.decide("Bash", command=command), command)
        self.assertTrue(self.decide("PowerShell", command="Get-Content .env"))
        self.assertEqual("", self.decide("PowerShell", command="Get-Content .env.example"))

    def test_a_working_folder_inside_the_core_and_home_shortcuts_are_understood(self) -> None:
        core = str(self.CORE).replace("\\", "/")
        self.assertTrue(self.decide("Bash", command=f"cd {core} && rm -rf vforge"))
        self.assertTrue(self.decide("Bash", command=f"cd {core} && git checkout ."))
        self.assertTrue(self.decide("Bash", command=f"cd {core} && echo x > notes.txt"))
        self.assertEqual("", self.decide("Bash", command=f"cd {core} && ls && cat AGENTS.md"))
        self.assertEqual("", self.decide("Bash", command=f"cd {core} && cd .. && rm -rf build"))  # that is not the Core any more
        home_core = Path.home() / ".viralforge" / "core"
        self.assertTrue(guard_hook.decide({"tool_name": "Bash", "tool_input": {"command": "rm -rf ${HOME}/.viralforge/core/vforge"}}, home_core))
        self.assertTrue(guard_hook.decide({"tool_name": "Bash", "tool_input": {"command": "rm -rf ~/.viralforge/core/vforge"}}, home_core))
        self.assertEqual("", guard_hook.decide({"tool_name": "Bash", "tool_input": {"command": "ls ~/.viralforge/core/vforge"}}, home_core))

    def test_the_agent_cannot_write_the_persons_autonomy_file(self) -> None:
        self.assertTrue(self.decide("Write", file_path="/home/me/ws/autonomy.json"))
        self.assertTrue(self.decide("Edit", file_path="C:\\ws\\autonomy.json"))
        self.assertTrue(self.decide("Bash", command="echo '{}' > autonomy.json"))
        self.assertTrue(self.decide("Bash", command="sed -i s/false/true/ autonomy.json"))
        self.assertTrue(self.decide("PowerShell", command="Set-Content autonomy.json '{}'"))
        self.assertEqual("", self.decide("Bash", command="cat autonomy.json && ./vf autonomy --json"))


class WorkspaceLifecycleTests(unittest.TestCase):
    def test_new_workspace_validates_the_name_and_uses_the_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(paths.WorkspaceError):
                ws.new_workspace("../evil", root=tmp)
            info = ws.new_workspace("client-a", root=tmp)
            target = Path(tmp) / "client-a"
            self.assertEqual(str(target.resolve()), info["workspace"])
            for name in ("vf.cmd", "vf.ps1", "vf", "config.json", ".claude/settings.json", "AGENTS.md"):
                self.assertTrue((target / name).is_file(), name)
            self.assertEqual(paths.LAYOUT_VERSION, json.loads((target / "workspace.json").read_text(encoding="utf-8"))["layout_version"])
            with self.assertRaises(paths.WorkspaceError):
                ws.new_workspace("client-a", root=tmp)

    def test_upgrade_refreshes_generated_files_backs_them_up_and_keeps_user_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "w"
            ws.init_workspace(target)
            (target / "vf.cmd").write_text("@echo old launcher\r\n", encoding="utf-8")
            (target / "config.json").write_text('{"market": "US"}', encoding="utf-8")
            (target / ".env").write_text("ELEVENLABS_API_KEY=secret-value\n", encoding="utf-8")
            marker = json.loads((target / "workspace.json").read_text(encoding="utf-8"))
            marker["layout_version"] = 1
            (target / "workspace.json").write_text(json.dumps(marker), encoding="utf-8")
            info = ws.upgrade_workspace(target)
            self.assertIn("vf.cmd", info["refreshed"])
            self.assertEqual(1, info["previous_layout_version"])
            self.assertIn("old launcher", (Path(info["backup_dir"]) / "vf.cmd").read_text(encoding="utf-8"))
            self.assertIn(str(paths.TOOLKIT_ROOT), (target / "vf.cmd").read_text(encoding="utf-8"))
            self.assertEqual('{"market": "US"}', (target / "config.json").read_text(encoding="utf-8"))
            self.assertIn("secret-value", (target / ".env").read_text(encoding="utf-8"))
            self.assertEqual(paths.LAYOUT_VERSION, json.loads((target / "workspace.json").read_text(encoding="utf-8"))["layout_version"])

    def test_the_example_copied_into_a_workspace_is_writable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "w"
            ws.init_workspace(target, with_example=True)
            manifest = target / "projects" / "demo-product" / "project.json"
            self.assertTrue(os.access(manifest, os.W_OK))


if __name__ == "__main__":
    unittest.main()
