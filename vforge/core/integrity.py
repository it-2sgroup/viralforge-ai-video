"""Is the Core exactly what was installed? (`vf check-clean`, and the guard every operating command passes first).

Two kinds of Core:
- an *installed* Core (setup clones a tagged version into $VF_HOME, seals it and makes it read-only): `.vf-install.json`
  holds the SHA-256 of every file. The check needs no git, and any modified, missing or extra file makes it dirty.
  Nothing lifts the guard there; the only way to change an installed Core is `setup --update`.
- a *development checkout* (no `.vf-install.json`): git decides. Modified or untracked files, and ignored files that do
  not belong in a repository (data, secrets, media), make it dirty. VF_DEV=1 lets a developer run commands anyway.
  Without git the state is unknown and operating commands refuse to run (fail closed) unless VF_DEV=1.

Standard library only.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional

from vforge.core import paths

SKIP_DIRS = {".git"}
# Ignored files a development checkout may hold without being "dirty" (tooling, caches, local agent settings).
DEV_ALLOWED_IGNORED = [
    ".claude/settings.local.json",
    ".venv/*", "venv/*", "*/__pycache__/*", "__pycache__/*", "*.pyc",
    ".pytest_cache/*", ".mypy_cache/*", ".ruff_cache/*", ".vscode/*", ".idea/*",
]
# Commands that only inspect or repair the installation itself; they run whatever the state of the Core.
EXEMPT_COMMANDS = {"check-clean", "verify", "workspace", "new-workspace", "guard-hook"}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _walk(root: Path) -> List[str]:
    out: List[str] = []
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            rel = (Path(dirpath) / name).relative_to(root).as_posix()
            if rel != paths.INSTALL_FILE:
                out.append(rel)
    return out


def _git(root: Path, *args: str) -> Optional[subprocess.CompletedProcess]:
    try:
        res = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return res if res.returncode == 0 else None


def _commit(root: Path) -> str:
    res = _git(root, "rev-parse", "HEAD")
    return res.stdout.strip() if res else ""


def seal(root: Optional[Path] = None) -> dict:
    """Record the SHA-256 of every file of the Core (run by setup right after installing, before making it read-only)."""
    root = Path(root or paths.TOOLKIT_ROOT)
    files = {rel: _sha256(root / rel) for rel in _walk(root)}
    manifest = {
        "version": paths.toolkit_version(),
        "commit": _commit(root),
        "sealed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "files": files,
    }
    (root / paths.INSTALL_FILE).write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"sealed": len(files), "version": manifest["version"], "commit": manifest["commit"]}


def _check_installed(root: Path) -> dict:
    try:
        manifest = json.loads((root / paths.INSTALL_FILE).read_text(encoding="utf-8"))
        expected: Dict[str, str] = dict(manifest.get("files") or {})
    except (OSError, ValueError) as exc:
        return {"mode": "installed", "clean": False, "problem": f"`{paths.INSTALL_FILE}` hỏng: {exc}",
                "modified": [], "missing": [], "extra": []}
    present = set(_walk(root))
    modified = sorted(rel for rel in present & set(expected) if _sha256(root / rel) != expected[rel])
    missing = sorted(set(expected) - present)
    extra = sorted(present - set(expected))
    return {
        "mode": "installed", "clean": not (modified or missing or extra), "version": manifest.get("version", ""),
        "commit": manifest.get("commit", ""), "sealed_at": manifest.get("sealed_at", ""),
        "modified": modified, "missing": missing, "extra": extra,
    }


def _allowed_ignored(rel: str) -> bool:
    rel = rel.rstrip("/")
    return any(fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(rel + "/x", pat) for pat in DEV_ALLOWED_IGNORED)


def _check_dev(root: Path) -> dict:
    res = _git(root, "status", "--porcelain=v1", "--ignored", "--untracked-files=all")
    if res is None:
        return {"mode": "dev", "clean": None, "problem": "Không xác định được trạng thái (thiếu git hoặc không phải repo git).",
                "modified": [], "missing": [], "extra": []}
    modified, missing, extra = [], [], []
    for line in res.stdout.splitlines():
        if len(line) < 4:
            continue
        code, rel = line[:2], line[3:].strip().strip('"')
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1]
        if code == "!!":
            if not _allowed_ignored(rel):
                extra.append(rel)
        elif code == "??":
            extra.append(rel)
        elif "D" in code:
            missing.append(rel)
        else:
            modified.append(rel)
    return {"mode": "dev", "clean": not (modified or missing or extra), "commit": _commit(root),
            "modified": sorted(modified), "missing": sorted(missing), "extra": sorted(extra)}


def check(root: Optional[Path] = None) -> dict:
    root = Path(root or paths.TOOLKIT_ROOT)
    result = _check_installed(root) if (root / paths.INSTALL_FILE).is_file() else _check_dev(root)
    result["core"] = str(root)
    result["version_file"] = paths.toolkit_version()
    return result


def operating_block(command: str) -> Optional[dict]:
    """None when `command` may run; otherwise the error payload explaining why the Core is not trusted."""
    if command in EXEMPT_COMMANDS:
        return None
    if paths.dev_mode():  # development checkout + VF_DEV=1 (an installed Core ignores VF_DEV)
        return None
    state = check()
    if state["clean"]:
        return None
    if state["mode"] == "installed":
        summary = ("Core đã cài bị thay đổi (khác bản đã niêm phong) nên mọi lệnh vận hành bị chặn. "
                   "Không sửa Core khi làm video; khôi phục bằng cách chạy lại setup.ps1 / setup.sh.")
    elif state["clean"] is None:
        summary = ("Không kiểm tra được Core (thiếu git) nên lệnh vận hành bị chặn. "
                   "Hãy dùng Core đã cài bằng setup, hoặc (chỉ cho người phát triển) đặt VF_DEV=1.")
    else:
        summary = ("Repo phát triển đang có thay đổi chưa commit hoặc tệp lạ nên lệnh vận hành bị chặn "
                   "(agent làm video không được sửa Core). Người phát triển: đặt VF_DEV=1. Chi tiết: vf check-clean.")
    return {
        "ok": False, "command": command, "summary": summary, "core_mode": state["mode"],
        "modified": state["modified"][:10], "missing": state["missing"][:10], "extra": state["extra"][:10],
    }
