"""Workspace: path resolution, `init`, `doctor`, `migrate`, the toolkit-clean guard and the end-to-end guarantee that
operating commands write into the workspace and never into the repository."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vforge.core import paths
from vforge.core import workspace as ws
from tests.parity import fixtures as fx
from tests.parity import harness as H
from tests.parity.test_repo_stays_clean import snapshot

REPO = H.REPO


def run_cli(*args: str, env: dict | None = None, cwd: Path | None = None) -> tuple[int, dict | None, str]:
    full_env = {k: v for k, v in os.environ.items() if k not in ("VF_WORKSPACE",)}
    full_env.update({"PYTHONUTF8": "1", "COLUMNS": "100"})
    full_env.update(env or {})
    res = subprocess.run(
        [sys.executable, str(REPO / "vf.py"), *args], cwd=str(cwd or REPO), env=full_env,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    data = None
    try:
        data = H.extract_json(res.stdout)
    except ValueError:
        pass
    return res.returncode, data, res.stdout + res.stderr


def make_workspace(base: Path, name: str = "ws") -> Path:
    target = base / name
    ws.init_workspace(target)
    return target


class ResolutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.env_clean = {k: v for k, v in os.environ.items() if k != "VF_WORKSPACE"}

    def _resolve(self, cwd: Path, pointer: Path | None = None, env: dict | None = None):
        with mock.patch.dict(os.environ, {**self.env_clean, **(env or {})}, clear=True), \
             mock.patch.object(paths, "pointer_file", lambda: pointer or (self.base / "no-pointer")):
            return paths.resolve(cwd)

    def test_nothing_configured_is_legacy_mode_on_the_repo(self) -> None:
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        res = self._resolve(elsewhere)
        self.assertEqual(("legacy", "legacy"), (res.mode, res.source))
        self.assertEqual(paths.TOOLKIT_ROOT, res.path)

    def test_env_beats_cwd_marker_which_beats_pointer(self) -> None:
        a, b, c = make_workspace(self.base, "a"), make_workspace(self.base, "b"), make_workspace(self.base, "c")
        pointer = self.base / "pointer"
        pointer.write_text(str(c), encoding="utf-8")
        inside_b = b / "projects"
        self.assertEqual((a, "env"), (self._resolve(inside_b, pointer, {"VF_WORKSPACE": str(a)}).path, "env"))
        res = self._resolve(inside_b, pointer)
        self.assertEqual((b.resolve(), "cwd"), (res.path, res.source))
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        res = self._resolve(elsewhere, pointer)
        self.assertEqual((c.resolve(), "pointer"), (res.path, res.source))

    def test_invalid_workspaces_are_reported_not_silently_accepted(self) -> None:
        empty = self.base / "empty"
        empty.mkdir()
        res = self._resolve(self.base, env={"VF_WORKSPACE": str(empty)})
        self.assertEqual("invalid", res.mode)
        self.assertIn("workspace init", res.problem)
        res = self._resolve(self.base, env={"VF_WORKSPACE": str(REPO / "projects")})
        self.assertEqual("invalid", res.mode)
        self.assertIn("toolkit", res.problem)
        newer = make_workspace(self.base, "newer")
        marker = json.loads((newer / paths.MARKER).read_text(encoding="utf-8"))
        marker["layout_version"] = paths.LAYOUT_VERSION + 5
        (newer / paths.MARKER).write_text(json.dumps(marker), encoding="utf-8")
        self.assertEqual("invalid", self._resolve(self.base, env={"VF_WORKSPACE": str(newer)}).mode)

    def test_cli_argument_is_exported_as_environment_variable(self) -> None:
        with mock.patch.dict(os.environ, self.env_clean, clear=True):
            self.assertEqual("X", paths.apply_cli_workspace(["status", "--workspace", "X"]))
            self.assertEqual("X", os.environ["VF_WORKSPACE"])
            self.assertEqual("Y", paths.apply_cli_workspace(["--workspace=Y", "status"]))
            self.assertIsNone(paths.apply_cli_workspace(["status", "--", "--workspace", "Z"]))
        paths.reset_cache()


class InitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_init_creates_layout_templates_and_secrets_placeholders(self) -> None:
        target = self.base / "ws"
        info = ws.init_workspace(target)
        for d in ("projects", "reference", "studio_storage", "downloads", "debug", "issues", "tools", ".cache"):
            self.assertTrue((target / d).is_dir(), d)
        marker = json.loads((target / paths.MARKER).read_text(encoding="utf-8"))
        self.assertEqual(paths.LAYOUT_VERSION, marker["layout_version"])
        self.assertEqual(str(paths.TOOLKIT_ROOT), marker["toolkit_path"])
        agents = (target / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn(str(paths.TOOLKIT_ROOT), agents)
        self.assertIn("Không sửa", agents)
        self.assertNotIn("{{", agents)
        vf_cmd = (target / "vf.cmd").read_text(encoding="utf-8")
        self.assertIn(f'VF_WORKSPACE={target.resolve()}', vf_cmd)
        self.assertIn(str(paths.TOOLKIT_ROOT / "vf.py") if False else "vf.py", vf_cmd)
        settings = json.loads((target / ".claude" / "settings.json").read_text(encoding="utf-8"))
        deny = settings["permissions"]["deny"]
        self.assertIn(f"Edit({ws.claude_deny_pattern(paths.TOOLKIT_ROOT)})", deny)
        self.assertIn(f"Write({ws.claude_deny_pattern(paths.TOOLKIT_ROOT)})", deny)
        self.assertIn("Read(./.env)", deny)
        hook = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        self.assertIn("guard-hook", hook)
        self.assertIn("@", (target / "CLAUDE.md").read_text(encoding="utf-8"))
        self.assertEqual("", (target / "flow_cookies.txt").read_text(encoding="utf-8"))
        self.assertIn("created", info)

    def test_init_is_idempotent_and_never_overwrites_user_edits(self) -> None:
        target = self.base / "ws"
        ws.init_workspace(target)
        (target / "AGENTS.md").write_text("my edits", encoding="utf-8")
        (target / ".env").write_text("ELEVENLABS_API_KEY=abc\n", encoding="utf-8")
        (target / "projects" / "p1").mkdir()
        info = ws.init_workspace(target)
        self.assertEqual("my edits", (target / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertEqual("ELEVENLABS_API_KEY=abc\n", (target / ".env").read_text(encoding="utf-8"))
        self.assertTrue((target / "projects" / "p1").is_dir())
        self.assertIn("AGENTS.md", info["kept"])

    def test_init_refuses_places_that_would_mix_data_and_code(self) -> None:
        with self.assertRaises(paths.WorkspaceError):
            ws.init_workspace(paths.TOOLKIT_ROOT / "my-workspace")
        with self.assertRaises(paths.WorkspaceError):
            ws.init_workspace(paths.TOOLKIT_ROOT)
        with self.assertRaises(paths.WorkspaceError):
            ws.init_workspace(paths.TOOLKIT_ROOT.parent)  # contains the toolkit
        self.assertFalse((paths.TOOLKIT_ROOT / "my-workspace").exists())

    def test_set_default_writes_the_pointer_only_when_asked(self) -> None:
        pointer = self.base / "home" / ".viralforge" / "workspace"
        with mock.patch.object(paths, "pointer_file", lambda: pointer):
            ws.init_workspace(self.base / "w1")
            self.assertFalse(pointer.exists())
            ws.init_workspace(self.base / "w2", set_default=True)
            self.assertEqual(str((self.base / "w2").resolve()), pointer.read_text(encoding="utf-8").strip())

    def test_claude_deny_pattern_uses_the_documented_absolute_syntax(self) -> None:
        if os.name == "nt":
            self.assertEqual("//d/project/x/**", ws.claude_deny_pattern(Path("D:/project/x")))
        else:
            self.assertEqual("//tmp/x/**", ws.claude_deny_pattern(Path("/tmp/x")))


class DoctorTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _with(self, resolution: paths.Resolution):
        return mock.patch.object(paths, "_CACHE", resolution)

    def test_doctor_never_exposes_secret_values_and_names_missing_keys(self) -> None:
        target = make_workspace(self.base)
        (target / ".env").write_text("FLOW_VIDEO_MODEL=Omni 1.2 Flash\nELEVENLABS_API_KEY=sk-super-secret-123\n", encoding="utf-8")
        (target / "flow_cookies.txt").write_text('[{"name":"SID","value":"cookie-secret-456"}]', encoding="utf-8")
        with self._with(paths.Resolution(target.resolve(), "workspace", "env")):
            info = ws.doctor()
        dumped = json.dumps(info)
        self.assertNotIn("sk-super-secret-123", dumped)
        self.assertNotIn("cookie-secret-456", dumped)
        self.assertIn("ELEVENLABS_API_KEY", info["env"]["keys_set"])
        self.assertEqual([], info["env"]["missing_keys"])
        self.assertTrue(info["cookies_file_present"])
        self.assertEqual("workspace", info["mode"])

    def test_placeholder_values_from_env_example_count_as_missing(self) -> None:
        target = make_workspace(self.base)  # .env copied from .env.example (placeholders)
        with self._with(paths.Resolution(target.resolve(), "workspace", "env")):
            info = ws.doctor()
        self.assertIn("ELEVENLABS_API_KEY", info["env"]["missing_keys"])

    def test_invalid_workspace_is_a_problem_with_exit_code_1(self) -> None:
        bad = paths.Resolution(self.base, "invalid", "env", "không phải workspace")
        with self._with(bad):
            info = ws.doctor()
        self.assertFalse(info["ok"])
        self.assertEqual(1, info["exit_code"])
        self.assertIn("không phải workspace", info["problems"][0])


class ToolkitGuardTests(unittest.TestCase):
    """One gate in `vf` main(): every operating command refuses to run while the Core is not exactly as installed."""

    def setUp(self) -> None:
        from vforge.core import integrity

        self.integrity = integrity
        self._env = mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if k != "VF_DEV"}, clear=True)
        self._env.start()
        self.addCleanup(self._env.stop)

    def _state(self, clean, mode="dev", files=()):
        state = {"mode": mode, "clean": clean, "modified": list(files), "missing": [], "extra": [], "core": "x"}
        return mock.patch.object(self.integrity, "check", lambda root=None: state)

    def test_dirty_toolkit_blocks_operating_commands(self) -> None:
        with self._state(False, files=["vforge/flow/worker.py"]):
            blocked = self.integrity.operating_block("gen")
        self.assertFalse(blocked["ok"])
        self.assertIn("worker.py", blocked["modified"][0])
        with self._state(False, mode="installed", files=["vf.py"]):
            self.assertIn("Core đã cài", self.integrity.operating_block("new")["summary"])

    def test_unknown_state_fails_closed(self) -> None:
        with self._state(None):
            self.assertIsNotNone(self.integrity.operating_block("gen"))

    def test_clean_exempt_or_developer_is_allowed(self) -> None:
        with self._state(True):
            self.assertIsNone(self.integrity.operating_block("gen"))
        with self._state(False, files=["x.py"]):
            for command in ("check-clean", "verify", "workspace", "new-workspace", "guard-hook"):
                self.assertIsNone(self.integrity.operating_block(command), command)
            with mock.patch.dict(os.environ, {"VF_DEV": "1"}):
                self.assertIsNone(self.integrity.operating_block("gen"))

    def test_an_installed_core_ignores_the_developer_switches(self) -> None:
        with mock.patch.object(paths, "is_installed_core", lambda: True), \
                mock.patch.dict(os.environ, {"VF_DEV": "1", "VF_ALLOW_LEGACY": "1"}):
            self.assertFalse(paths.dev_mode())
            self.assertFalse(paths.legacy_allowed())
            with self._state(False, mode="installed", files=["vf.py"]):
                self.assertIsNotNone(self.integrity.operating_block("gen"))


def _fake_old_repo(base: Path) -> Path:
    src = base / "old_repo"
    (src / "projects" / "p1" / "02_plan").mkdir(parents=True)
    (src / "projects" / "p1" / "02_plan" / "plan.json").write_text('{"scenes": []}', encoding="utf-8")
    (src / "reference").mkdir()
    fx.make_ref_png(src / "reference" / "ref.png")
    (src / "work_demo").mkdir()
    (src / "work_demo" / "a.txt").write_text("a", encoding="utf-8")
    (src / "studio_storage" / "proj_1").mkdir(parents=True)
    (src / "studio_storage" / "proj_1" / "scene_1_clip.mp4").write_bytes(os.urandom(2048))
    (src / "studio_storage" / "chrome_flow_profile" / "Default").mkdir(parents=True)
    (src / "studio_storage" / "chrome_flow_profile" / "Default" / "Cookies").write_bytes(b"profile")
    (src / "studio_storage" / ".flow_browser.lock").write_text("{}", encoding="utf-8")
    (src / ".env").write_text("ELEVENLABS_API_KEY=sk-secret-from-old-repo\n", encoding="utf-8")
    (src / "flow_cookies.txt").write_text("cookie-data", encoding="utf-8")
    conn = sqlite3.connect(src / "flow_studio.db")
    conn.execute("CREATE TABLE projects (id INTEGER PRIMARY KEY, title TEXT)")
    conn.execute("CREATE TABLE scenes (id INTEGER PRIMARY KEY, video_clip_relpath TEXT)")
    conn.executemany("INSERT INTO projects (title) VALUES (?)", [("A",), ("B",)])
    conn.execute("INSERT INTO scenes (video_clip_relpath) VALUES ('studio_storage/proj_1/scene_1_clip.mp4')")
    conn.commit()
    conn.close()
    return src


def _tree(path: Path) -> dict:
    return {p.relative_to(path).as_posix(): p.stat().st_size for p in path.rglob("*") if p.is_file()}


class MigrateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.src = _fake_old_repo(self.base)
        self.dest = make_workspace(self.base, "ws")

    def test_dry_run_lists_what_would_be_copied_and_copies_nothing(self) -> None:
        before = _tree(self.dest)
        info = ws.migrate(self.src, self.dest, dry_run=True)
        self.assertTrue(info["ok"])
        names = {i["name"] for i in info["items"]}
        self.assertIn("projects", names)
        self.assertIn("work_demo", names)
        self.assertIn("studio_storage/proj_1", names)
        self.assertIn("flow_studio.db", names)
        self.assertIn(".env", names)
        self.assertNotIn("studio_storage/chrome_flow_profile", names)  # login profile excluded by default
        self.assertNotIn("studio_storage/.flow_browser.lock", names)  # lock files never copied
        self.assertEqual(before, _tree(self.dest))

    def test_copy_is_complete_verified_and_leaves_the_source_untouched(self) -> None:
        src_before = _tree(self.src)
        info = ws.migrate(self.src, self.dest, sha256=True)
        self.assertTrue(info["ok"], info)
        self.assertTrue(info["verified"])
        self.assertEqual(src_before, _tree(self.src))  # copy, never move
        for rel in ("projects/p1/02_plan/plan.json", "reference/ref.png", "work_demo/a.txt",
                    "studio_storage/proj_1/scene_1_clip.mp4", ".env", "flow_cookies.txt"):
            self.assertEqual((self.src / rel).read_bytes(), (self.dest / rel).read_bytes(), rel)
        self.assertFalse((self.dest / "studio_storage" / "chrome_flow_profile").exists())
        conn = sqlite3.connect(self.dest / "flow_studio.db")
        self.assertEqual(2, conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0])
        rel = conn.execute("SELECT video_clip_relpath FROM scenes").fetchone()[0]
        conn.close()
        self.assertTrue((self.dest / rel).is_file(), "relative paths stored in the DB must resolve inside the workspace")
        self.assertNotIn("sk-secret-from-old-repo", json.dumps(info))

    def test_second_run_without_merge_refuses_to_overwrite(self) -> None:
        ws.migrate(self.src, self.dest)
        info = ws.migrate(self.src, self.dest)
        self.assertFalse(info["ok"])
        self.assertTrue(info["problems"])

    def test_merge_only_adds_missing_files(self) -> None:
        ws.migrate(self.src, self.dest)
        (self.dest / "projects" / "p1" / "02_plan" / "plan.json").write_text("EDITED IN WORKSPACE", encoding="utf-8")
        (self.src / "projects" / "p1" / "new.txt").write_text("new", encoding="utf-8")
        info = ws.migrate(self.src, self.dest, merge=True)
        self.assertTrue(info["ok"], info)
        self.assertEqual("EDITED IN WORKSPACE", (self.dest / "projects" / "p1" / "02_plan" / "plan.json").read_text(encoding="utf-8"))
        self.assertEqual("new", (self.dest / "projects" / "p1" / "new.txt").read_text(encoding="utf-8"))

    def test_chrome_profile_is_copied_only_on_request(self) -> None:
        ws.migrate(self.src, self.dest, include_chrome_profile=True)
        self.assertEqual(b"profile", (self.dest / "studio_storage" / "chrome_flow_profile" / "Default" / "Cookies").read_bytes())

    def test_unsafe_or_uninitialised_destinations_are_rejected(self) -> None:
        with self.assertRaises(paths.WorkspaceError):
            ws.migrate(self.src, self.src / "inside")
        with self.assertRaises(paths.WorkspaceError):
            ws.migrate(self.src, self.base / "not-a-workspace")


class RefusesWithoutAWorkspaceTests(unittest.TestCase):
    def test_the_test_run_never_sees_the_developers_real_workspace_pointer(self) -> None:
        self.assertIn("vf-test-home", str(paths.pointer_file()))
        self.assertFalse(paths.pointer_file().exists())

    def test_no_workspace_means_no_data_and_no_writes_into_the_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            before = snapshot(REPO)
            code, data, out = run_cli("new", "x", "--json", env={"VF_ALLOW_LEGACY": ""}, cwd=Path(tmp))
            self.assertEqual(1, code, out)
            self.assertFalse(data["ok"])
            self.assertIn("workspace init", data["summary"])
            self.assertEqual(before, snapshot(REPO))
            code, data, out = run_cli("status", "x", "--json", env={"VF_ALLOW_LEGACY": ""}, cwd=Path(tmp))
            self.assertEqual(1, code, out)

    def test_studio_launcher_prints_a_clear_message_instead_of_a_traceback(self) -> None:
        env = {k: v for k, v in os.environ.items() if k not in ("VF_WORKSPACE", "VF_ALLOW_LEGACY")}
        env["PYTHONUTF8"] = "1"
        with tempfile.TemporaryDirectory() as tmp:
            res = subprocess.run([sys.executable, str(REPO / "flow_web_studio.py"), "--port", "8799"], cwd=tmp, env=env,
                                 capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(1, res.returncode)
        self.assertIn("workspace init", res.stderr)
        self.assertNotIn("Traceback", res.stderr)


class EndToEndTests(unittest.TestCase):
    """Real `python vf.py` processes: data goes to the workspace, the repository tree stays byte-identical."""

    def test_operating_commands_write_only_into_the_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            wsdir = base / "ws"
            repo_before = snapshot(REPO)
            pyc_before = {str(p): p.stat().st_mtime_ns for p in REPO.rglob("*.pyc")}

            code, data, out = run_cli("workspace", "init", str(wsdir), "--json")
            self.assertEqual(0, code, out)
            env = {"VF_WORKSPACE": str(wsdir)}

            code, data, out = run_cli("new", "demo", "--title", "Demo", "--scenes", "3", "--json", env=env)
            self.assertEqual(0, code, out)
            self.assertTrue((wsdir / "projects" / "demo" / "project.json").is_file())
            self.assertTrue((wsdir / "flow_studio.db").is_file())

            fx.make_ref_png(wsdir / "reference" / "demo_ref.png")
            plan = fx.make_plan("reference/demo_ref.png")
            (wsdir / "projects" / "demo" / "02_plan" / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            code, data, out = run_cli("plan-validate", "demo", "--json", env=env)
            self.assertEqual(0, code, out)
            self.assertGreater(data["db_project_id"], 0)

            code, data, out = run_cli("status", "demo", "--json", env=env)
            self.assertEqual(0, code, out)
            self.assertEqual(3, data["stages"]["02_plan"]["scene_count"])

            code, data, out = run_cli("workspace", "doctor", "--json", env=env)
            self.assertEqual(0, code, out)
            self.assertEqual("workspace", data["mode"])

            self.assertEqual(repo_before, snapshot(REPO), "the repository tree changed while operating")
            pyc_after = {str(p): p.stat().st_mtime_ns for p in REPO.rglob("*.pyc")}
            self.assertEqual(pyc_before, pyc_after, "bytecode was written into the repository")
            self.assertTrue(any((wsdir / ".cache" / "pycache").rglob("*.pyc")), "bytecode should go to <workspace>/.cache")

    def test_workspace_flag_and_working_directory_marker_select_the_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wsdir = make_workspace(Path(tmp))
            code, data, out = run_cli("--workspace", str(wsdir), "status", "nope", "--json")
            self.assertEqual(1, code, out)
            self.assertFalse(data["ok"])
            code, data, out = run_cli("new", "viacwd", "--json", cwd=wsdir)  # no env, no flag: marker found in cwd
            self.assertEqual(0, code, out)
            self.assertTrue((wsdir / "projects" / "viacwd").is_dir())

    def test_uninitialised_or_in_repo_workspace_is_a_clear_input_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "empty"
            empty.mkdir()
            code, data, out = run_cli("--workspace", str(empty), "new", "x", "--json")
            self.assertEqual(1, code, out)
            self.assertIn("workspace init", data["summary"])
            self.assertEqual([], list(empty.iterdir()), "nothing may be created in an uninitialised folder")
        code, data, out = run_cli("--workspace", str(REPO / "projects"), "new", "x", "--json")
        self.assertEqual(1, code, out)
        self.assertIn("toolkit", data["summary"])


if __name__ == "__main__":
    unittest.main()
