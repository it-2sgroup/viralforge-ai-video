"""Imported first by the entrypoints (vf.py, viralforge.py, flow_web_studio.py), before any other project import.

It must not leave bytecode inside the repository: when a workspace is active the bytecode cache is redirected to
<workspace>/.cache/pycache; the entrypoints set sys.dont_write_bytecode before importing this file.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

TOOLKIT_ROOT = Path(__file__).resolve().parent


def configure(argv: list[str]) -> None:
    spec = importlib.util.spec_from_file_location("vf_paths_boot", TOOLKIT_ROOT / "flow_studio_app" / "paths.py")
    paths = importlib.util.module_from_spec(spec)
    sys.modules["vf_paths_boot"] = paths  # dataclasses need the module registered while it executes
    spec.loader.exec_module(paths)
    paths.apply_cli_workspace(argv)
    prefix = paths.pycache_prefix()
    if prefix:
        sys.pycache_prefix = prefix
        sys.dont_write_bytecode = False
    # else: no valid workspace (legacy mode, `workspace init`, or a mistyped path): write no bytecode at all rather
    # than leaving __pycache__ folders inside the repository.
