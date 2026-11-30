#!/usr/bin/env python3
"""vf.py - unified agent-driven CLI (entrypoint). All logic lives in the `vforge` package (vforge/cli).

Run `python vf.py -h` for the commands; data lives in the workspace (see `python vf.py workspace init`).
"""
import sys

sys.dont_write_bytecode = True  # until vf_boot has pointed the bytecode cache at the workspace

from pathlib import Path

TOOLKIT_ROOT = Path(__file__).resolve().parent  # the code (this repository); data lives in the workspace
sys.path.insert(0, str(TOOLKIT_ROOT))

import vf_boot  # noqa: E402

vf_boot.configure(sys.argv)  # honours --workspace / VF_WORKSPACE, keeps bytecode out of the repo

if sys.argv[1:2] == ["guard-hook"]:  # Claude Code hook: answer fast, without importing the whole package
    from vforge.core import guard_hook  # noqa: E402

    sys.exit(guard_hook.main(TOOLKIT_ROOT))

from vforge.core.console import ensure_utf8_streams  # noqa: E402

ensure_utf8_streams()

from vforge.cli.main import main  # noqa: E402

if __name__ == "__main__":
    main()
