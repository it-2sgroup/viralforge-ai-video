"""Documentation must not point at files that no longer exist, nor mention the removed legacy pipeline."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests.parity import harness as H

REPO = H.REPO
DOCS = ["AGENTS.md", "README.md", "README.vi.md", "CLAUDE.md", "docs/ARCHITECTURE.md", "docs/DEVELOPMENT.md",
        "docs/SETUP.md", "docs/RESEARCH.md", "docs/PROMPT_TEMPLATES.md", "docs/ROADMAP.md", "examples/demo-product/README.md",
        ".claude/skills/viralforge-video/SKILL.md", ".agents/skills/viralforge-video/SKILL.md"]
TEMPLATES = sorted(str(p.relative_to(REPO)).replace("\\", "/") for p in (REPO / "templates" / "workspace").glob("*.tmpl"))
PREFIXES = ("vforge/", "examples/", "schemas/", "tests/", "docs/", "templates/")
ROOT_FILES = ("vf.py", "flow_web_studio.py", "vf_boot.py", "setup.ps1", "setup.sh", "setup.bat", "viralforge.py", "run_web_studio.bat",
              "requirements.txt", "VERSION", "CHANGELOG.md", "AGENTS.md", "CLAUDE.md", "LICENSE", ".env.example", "flow_cookies.example.txt")
REMOVED = ("cleanup_flow_cloud", "flow_auto", "viral_cloner", "generate_elevenlabs_voice_and_mux", "AGENT_GUIDE",
           "prepare_fixed_model", "clear_studio_media", "ANALYSIS-AND-ROADMAP", "work_saiza", "flow_studio_app",
           "viralforge.py", "run_web_studio.bat", "research-niche", "analyze-url", "--allow-dirty", "cleanup_tool", "cloud_cleanup")
# Absolute paths of one machine never belong in the docs; examples use <workspace>, <thư-mục>, ~/...
MACHINE_PATHS = ("D:\\project", "D:/project", "C:\\Users", "/Users/", "/home/")


def read(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


class DocsTests(unittest.TestCase):
    def test_every_repo_path_mentioned_in_the_docs_exists(self) -> None:
        missing = []
        for rel in DOCS + TEMPLATES:
            for span in re.findall(r"`([^`\n]+)`", read(rel)):
                token = span.strip().replace("\\", "/")
                if any(ch in token for ch in "<>*{}$ ") or token.endswith("/") and token.startswith(PREFIXES) is False:
                    continue
                candidate = token.rstrip("/")
                if candidate.startswith(PREFIXES) or candidate in ROOT_FILES:
                    if not (REPO / candidate).exists():
                        missing.append(f"{rel}: {candidate}")
        self.assertEqual([], missing)

    def test_docs_do_not_mention_the_removed_legacy_files(self) -> None:
        offenders = []
        for rel in DOCS + TEMPLATES:
            text = read(rel)
            offenders += [f"{rel}: {name}" for name in REMOVED if name in text]
        self.assertEqual([], offenders)

    def test_docs_hold_no_machine_specific_absolute_path(self) -> None:
        offenders = []
        for rel in DOCS + TEMPLATES:
            text = read(rel)
            offenders += [f"{rel}: {needle}" for needle in MACHINE_PATHS if needle in text]
        self.assertEqual([], offenders)

    def test_agents_md_commands_are_real_vf_commands(self) -> None:
        import subprocess
        import sys

        text = read("AGENTS.md")
        used = set(re.findall(r"^\s*vf ([a-z][a-z-]*)", text, flags=re.M))
        res = subprocess.run([sys.executable, str(REPO / "vf.py"), "-h"], capture_output=True, text=True, encoding="utf-8", cwd=str(REPO))
        known = set(re.findall(r"[{,]([a-z][a-z-]+)", res.stdout.split("positional arguments:")[0] + res.stdout))
        self.assertTrue(used, "no `vf <command>` example found in AGENTS.md")
        self.assertEqual([], sorted(c for c in used if c not in known), "AGENTS.md uses commands that `vf -h` does not list")

    def test_readmes_have_the_same_sections(self) -> None:
        en = re.findall(r"^## ", read("README.md"), flags=re.M)
        vi = re.findall(r"^## ", read("README.vi.md"), flags=re.M)
        self.assertEqual(len(en), len(vi))


if __name__ == "__main__":
    unittest.main()
