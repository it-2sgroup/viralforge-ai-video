"""Test package. Forces UTF-8 on stdout/stderr so emoji log lines never crash a test on a cp1252 Windows console."""
import os
import sys

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # stream without reconfigure (pytest capture, pythonw...) -> leave untouched
        pass

# Developer defaults for the test run: the operating commands' "toolkit must be clean" guard would otherwise block
# tests while the working tree has uncommitted changes, and the legacy-mode notice would only add noise.
os.environ.setdefault("VF_DEV", "1")
os.environ.setdefault("VF_QUIET_LEGACY", "1")
