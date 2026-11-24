"""Where data lives (workspace) versus where the code lives (toolkit = this repository).

Rules
- Everything the tools create at run time (projects, DB, cookies, .env, Chrome profiles, debug images, backups) is
  under the *workspace*, a folder OUTSIDE the toolkit repository. The repository stays clean while videos are made.
- The workspace is found, in order: `--workspace <dir>` (applied through the VF_WORKSPACE variable), the VF_WORKSPACE
  variable, a `workspace.json` in the current folder or one of its parents, the one-line file `~/.viralforge/workspace`.
- Without a workspace the tools refuse to touch data (they print how to create one). The old "data next to the code"
  mode survives only for developers and the test-suite, behind VF_ALLOW_LEGACY=1.

This module is standard-library only: the entrypoints load it by file path before importing the package, so that no
bytecode is written into the repository (see vf_boot.py).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

TOOLKIT_ROOT = Path(__file__).resolve().parents[2]  # <repo>/vforge/core/paths.py -> <repo>
MARKER = "workspace.json"
LAYOUT_VERSION = 1
ENV_WORKSPACE = "VF_WORKSPACE"
ENV_KIT = "SVK_ROOT"
ENV_ALLOW_LEGACY = "VF_ALLOW_LEGACY"
ENV_DEV = "VF_DEV"


class WorkspaceError(Exception):
    """The workspace is missing or invalid; the message tells the user how to fix it."""


@dataclass(frozen=True)
class Resolution:
    path: Path
    mode: str  # "workspace" | "legacy" | "invalid"
    source: str  # "env" | "cwd" | "pointer" | "legacy"
    problem: str = ""


def pointer_file() -> Path:
    return Path.home() / ".viralforge" / "workspace"


def is_inside(child: Path, parent: Path) -> bool:
    try:
        Path(child).resolve().relative_to(Path(parent).resolve())
        return True
    except (ValueError, OSError):
        return False


def apply_cli_workspace(argv: List[str]) -> Optional[str]:
    """Honour `--workspace <dir>` / `--workspace=<dir>` found in argv by exporting VF_WORKSPACE (must run before the
    data modules are imported, because they read their paths at import time)."""
    value: Optional[str] = None
    for i, arg in enumerate(argv):
        if arg == "--":
            break
        if arg == "--workspace" and i + 1 < len(argv):
            value = argv[i + 1]
        elif arg.startswith("--workspace="):
            value = arg.split("=", 1)[1]
    if value:
        os.environ[ENV_WORKSPACE] = value
        reset_cache()
    return value


def safe_join(root: Path, rel) -> Optional[Path]:
    """`root / rel` for a relative path coming from the database or a plan; None when it is empty, absolute, has a
    drive letter, or climbs out of `root` (`..`, symlinks)."""
    if rel is None:
        return None
    text = str(rel).strip().replace("\\", "/")
    if not text or text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        return None
    root_resolved = Path(root).resolve()
    try:
        target = (root_resolved / text).resolve()
    except OSError:
        return None
    return target if is_inside(target, root_resolved) else None


def find_marker_upwards(start: Path) -> Optional[Path]:
    start = Path(start).resolve()
    for folder in [start, *start.parents]:
        if (folder / MARKER).is_file():
            return folder
    return None


def read_marker(workspace: Path) -> dict:
    return json.loads((Path(workspace) / MARKER).read_text(encoding="utf-8"))


def _validate(candidate: Path, source: str) -> Resolution:
    candidate = Path(candidate).expanduser()
    try:
        candidate = candidate.resolve()
    except OSError:
        pass
    if candidate == TOOLKIT_ROOT.resolve() or is_inside(candidate, TOOLKIT_ROOT):
        return Resolution(candidate, "invalid", source, f"Workspace `{candidate}` nằm trong thư mục toolkit. Hãy dùng một thư mục NGOÀI repo.")
    if not (candidate / MARKER).is_file():
        return Resolution(
            candidate, "invalid", source,
            f"`{candidate}` chưa phải workspace (thiếu `{MARKER}`). Chạy: python vf.py workspace init \"{candidate}\"",
        )
    try:
        marker = read_marker(candidate)
    except (OSError, ValueError) as exc:
        return Resolution(candidate, "invalid", source, f"`{candidate / MARKER}` hỏng: {exc}")
    if int(marker.get("layout_version", 0)) > LAYOUT_VERSION:
        return Resolution(candidate, "invalid", source, f"Workspace dùng layout_version {marker.get('layout_version')} mới hơn toolkit ({LAYOUT_VERSION}); hãy cập nhật toolkit.")
    return Resolution(candidate, "workspace", source)


_CACHE: Optional[Resolution] = None


def reset_cache() -> None:
    global _CACHE
    _CACHE = None


def resolve(cwd: Optional[Path] = None) -> Resolution:
    env = (os.environ.get(ENV_WORKSPACE) or "").strip()
    if env:
        return _validate(Path(env), "env")
    found = find_marker_upwards(cwd or Path.cwd())
    if found is not None:
        return _validate(found, "cwd")
    pointer = pointer_file()
    if pointer.is_file():
        text = pointer.read_text(encoding="utf-8").strip()
        if text:
            return _validate(Path(text), "pointer")
    return Resolution(TOOLKIT_ROOT, "legacy", "legacy")


def get_resolution() -> Resolution:
    global _CACHE
    if _CACHE is None:
        _CACHE = resolve()
    return _CACHE


def data_root() -> Path:
    """Root folder of all runtime data (workspace, or the toolkit itself in legacy mode)."""
    return get_resolution().path


def legacy_allowed() -> bool:
    return os.environ.get(ENV_ALLOW_LEGACY, "").strip() in ("1", "true", "yes")


def require_workspace() -> Path:
    """Call before touching data. Raises WorkspaceError when there is no valid workspace (legacy mode only with
    VF_ALLOW_LEGACY=1, for developers and tests)."""
    res = get_resolution()
    if res.mode == "invalid":
        raise WorkspaceError(res.problem)
    if res.mode == "legacy" and not legacy_allowed():
        raise WorkspaceError(
            "Chưa cấu hình workspace nên không có chỗ để ghi dữ liệu (repo toolkit luôn được giữ sạch). "
            "Tạo workspace NGOÀI repo: python vf.py workspace init <thư-mục>  rồi đặt biến VF_WORKSPACE, "
            "dùng --workspace <thư-mục>, hoặc chạy lệnh từ trong thư mục workspace. "
            "Dữ liệu cũ nằm trong repo: python vf.py workspace migrate --from <thư-mục-repo> --to <workspace> --dry-run."
        )
    return res.path


def kit_root() -> Path:
    """Location of the separately cloned `short-video-kit`."""
    env = (os.environ.get(ENV_KIT) or "").strip()
    if env:
        return Path(env).expanduser()
    res = get_resolution()
    if res.mode == "workspace":
        return res.path / "tools" / "short-video-kit"
    return TOOLKIT_ROOT / "short-video-kit"


def debug_dir() -> Path:
    return data_root() / "debug"


def debug_path(name: str) -> str:
    """Path (str) of a debug artefact inside <data>/debug, creating the folder."""
    target = debug_dir() / name
    target.parent.mkdir(parents=True, exist_ok=True)
    return str(target)


def pycache_prefix() -> Optional[str]:
    res = get_resolution()
    return str(res.path / ".cache" / "pycache") if res.mode == "workspace" else None


def toolkit_version() -> str:
    version_file = TOOLKIT_ROOT / "VERSION"
    try:
        return version_file.read_text(encoding="utf-8").strip() or "unversioned"
    except OSError:
        return "unversioned"


def toolkit_state() -> dict:
    """`clean` is True/False for a git checkout (tracked files only), None when it cannot be determined."""
    try:
        res = subprocess.run(
            ["git", "-C", str(TOOLKIT_ROOT), "status", "--porcelain", "--untracked-files=no"],
            capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return {"git": False, "clean": None, "dirty_files": []}
    if res.returncode != 0:
        return {"git": False, "clean": None, "dirty_files": []}
    dirty = [line[3:] for line in res.stdout.splitlines() if line.strip()]
    return {"git": True, "clean": not dirty, "dirty_files": dirty}


def dev_mode() -> bool:
    return os.environ.get(ENV_DEV, "").strip() in ("1", "true", "yes")
