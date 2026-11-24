#!/usr/bin/env python3
"""viralforge.py - lower-level pipeline CLI (research-niche, analyze-url, plan, generate, postprod).

Kept for existing instructions; the same commands are also available as `python vf.py <command>`.
"""
import sys

sys.dont_write_bytecode = True  # until vf_boot has pointed the bytecode cache at the workspace

from pathlib import Path

TOOLKIT_ROOT = Path(__file__).resolve().parent  # the code (this repository); data lives in the workspace
sys.path.insert(0, str(TOOLKIT_ROOT))

import vf_boot  # noqa: E402

vf_boot.configure(sys.argv)  # honours --workspace / VF_WORKSPACE, keeps bytecode out of the repo

from vforge.core.console import ensure_utf8_streams  # noqa: E402

ensure_utf8_streams()

from vforge.cli.legacy import legacy_main  # noqa: E402

if __name__ == "__main__":
    legacy_main()
