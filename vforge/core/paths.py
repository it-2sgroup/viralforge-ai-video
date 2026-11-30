"""Where data lives (workspace) versus where the code lives (toolkit = this repository).

Rules
- Everything the tools create at run time (projects, DB, cookies, .env, Chrome profiles, debug images, backups) is
  under the *workspace*, a folder OUTSIDE the toolkit repository. The repository stays clean while videos are made.
- The workspace is found, in order: `--workspace <dir>` (applied through the VF_WORKSPACE variable), the VF_WORKSPACE
  variable, a `workspace.json` in the current folder or one of its parents, the one-line file `~/.viralforge/workspace`.
- Without a workspace the tools refuse to touch data (they print how to create one). The old "data next to the code"
  mode survives only for the test-suite of a development checkout, behind VF_ALLOW_LEGACY=1; an installed Core
  (one that carries `.vf-install.json`, see integrity.py) ignores that variable.
- Anything that writes a file chosen by a user or read from the database goes through `ensure_in_workspace`.

This module is standard-library only: the entrypoints load it by file path before importing the package, so that no
bytecode is written into the repository (see vf_boot.py).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

TOOLKIT_ROOT = Path(__file__).resolve().parents[2]  # <repo>/vforge/core/paths.py -> <repo>
MARKER = "workspace.json"
LAYOUT_VERSION = 2
INSTALL_FILE = ".vf-install.json"  # written by setup into an installed (read-only) Core
ENV_WORKSPACE = "VF_WORKSPACE"
ENV_HOME = "VF_HOME"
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


def user_dir() -> Path:
    """Per-user folder of the toolkit (default Core location, venv, default-workspace pointer)."""
    return Path.home() / ".viralforge"


def pointer_file() -> Path:
    return user_dir() / "workspace"


def default_core_home() -> Path:
    """Where setup installs the read-only Core: $VF_HOME, else ~/.viralforge/core."""
    env = (os.environ.get(ENV_HOME) or "").strip()
    return Path(env).expanduser() if env else user_dir() / "core"


def is_installed_core() -> bool:
    """True for a Core installed by setup (read-only, sealed); False for a development checkout."""
    return (TOOLKIT_ROOT / INSTALL_FILE).is_file()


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
    if is_inside(TOOLKIT_ROOT, candidate):
        return Resolution(candidate, "invalid", source, f"Workspace `{candidate}` chứa cả thư mục toolkit `{TOOLKIT_ROOT}`. Hãy dùng một thư mục riêng.")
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
    """Legacy mode (data next to the code) exists only for the test-suite of a development checkout."""
    if is_installed_core():
        return False
    return os.environ.get(ENV_ALLOW_LEGACY, "").strip() in ("1", "true", "yes")


def require_workspace() -> Path:
    """Call before touching data. Raises WorkspaceError when there is no valid workspace (legacy mode only with
    VF_ALLOW_LEGACY=1, for developers and tests)."""
    res = get_resolution()
    if res.mode == "invalid":
        raise WorkspaceError(res.problem)
    if res.mode == "legacy" and not legacy_allowed():
        raise WorkspaceError(
            "Chưa cấu hình workspace nên không có chỗ để ghi dữ liệu (Core luôn được giữ sạch). "
            "Tạo workspace NGOÀI Core: vf new-workspace <tên>  (hoặc vf workspace init <thư-mục>) rồi đặt biến VF_WORKSPACE, "
            "dùng --workspace <thư-mục>, hoặc chạy lệnh từ trong thư mục workspace. "
            "Dữ liệu cũ nằm trong repo: python vf.py workspace migrate --from <thư-mục-repo> --to <workspace> --dry-run."
        )
    return res.path


def ensure_in_workspace(target, root: Optional[Path] = None) -> Path:
    """Resolve `target` (relative paths are taken from `root`, default the workspace) and refuse it unless it lies
    inside the workspace and outside the Core. Every write of a user-chosen or database-provided path goes through
    here. In legacy mode (test-suite of a development checkout) only the containment in `root` is checked."""
    res = get_resolution()
    base = Path(root) if root is not None else require_workspace()
    p = Path(target).expanduser()
    if not p.is_absolute():
        p = base / p
    try:
        p = p.resolve()
    except OSError:
        pass
    if res.mode == "legacy" and legacy_allowed():
        if root is not None and not is_inside(p, base):
            raise WorkspaceError(f"Đường dẫn `{p}` nằm ngoài `{base}`.")
        return p
    if is_inside(p, TOOLKIT_ROOT):
        raise WorkspaceError(f"Không được ghi vào Core: `{p}`. Mọi tệp kết quả phải nằm trong workspace.")
    if not is_inside(p, base):
        raise WorkspaceError(f"Đường dẫn `{p}` nằm ngoài workspace `{base}`. Mọi tệp kết quả phải nằm trong workspace.")
    return p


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


def pycache_prefix() -> Optional[str]:
    res = get_resolution()
    return str(res.path / ".cache" / "pycache") if res.mode == "workspace" else None


def toolkit_version() -> str:
    version_file = TOOLKIT_ROOT / "VERSION"
    try:
        return version_file.read_text(encoding="utf-8").strip() or "unversioned"
    except OSError:
        return "unversioned"


def dev_mode() -> bool:
    """VF_DEV=1 marks a developer session; an installed Core ignores it."""
    if is_installed_core():
        return False
    return os.environ.get(ENV_DEV, "").strip() in ("1", "true", "yes")
