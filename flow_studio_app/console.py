"""Console helpers: the CLIs and workers print emoji, which crashes on a cp1252 Windows console or a captured pipe."""
from __future__ import annotations

import sys


def ensure_utf8_streams() -> None:
    """Switch stdout/stderr to UTF-8 (errors replaced). Safe for streams that cannot be reconfigured."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def safe_print(line: str) -> None:
    """print() that never raises UnicodeEncodeError: unencodable characters are replaced."""
    try:
        print(line)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"
        print(line.encode(encoding, errors="replace").decode(encoding, errors="replace"))
