"""Test package. Forces UTF-8 on stdout/stderr so emoji log lines never crash a test on a cp1252 Windows console."""
import sys

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # stream without reconfigure (pytest capture, pythonw...) -> leave untouched
        pass
