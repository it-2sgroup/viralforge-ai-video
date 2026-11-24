"""Test package. Forces UTF-8 on stdout/stderr so emoji log lines never crash a test on a cp1252 Windows console."""
import atexit
import os
import shutil
import sys
import tempfile

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # stream without reconfigure (pytest capture, pythonw...) -> leave untouched
        pass

# Developer defaults for the test run: the operating commands' "toolkit must be clean" guard would otherwise block
# tests while the working tree has uncommitted changes, and the unit tests use the legacy (data next to the code) resolution, redirected to temp folders.
os.environ.setdefault("VF_DEV", "1")
os.environ.setdefault("VF_ALLOW_LEGACY", "1")  # the sandbox harness patches the data paths; real workspaces are tested via subprocesses

# Hermetic home: `~/.viralforge/workspace` (the workspace pointer) must never leak into tests. A developer who runs
# `workspace init --set-default` would otherwise make the "no workspace" tests find (and write into) the real workspace.
_TEST_HOME = tempfile.mkdtemp(prefix="vf-test-home-")
os.environ["USERPROFILE"] = _TEST_HOME
os.environ["HOME"] = _TEST_HOME
atexit.register(shutil.rmtree, _TEST_HOME, ignore_errors=True)
