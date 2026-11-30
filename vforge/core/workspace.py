"""Workspace lifecycle: `init` / `new-workspace` (create), `upgrade` (refresh generated files), `doctor` and `verify`
(inspect) and `migrate` (copy data out of an old in-repo layout).

A workspace is a folder OUTSIDE the toolkit repository that holds every piece of runtime data. Its relative layout is
identical to the old in-repo layout (projects/, reference/, studio_storage/, flow_studio.db, .env, ...), so the paths
stored in the database keep working after a migration without any rewriting.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

from vforge.core import integrity, paths

TEMPLATE_DIR = paths.TOOLKIT_ROOT / "templates" / "workspace"
WORKSPACE_DIRS = ["projects", "reference", "niches", "studio_storage", "downloads", "debug", "issues", "edit_requests",
                  "backups", "tools", ".cache"]
# Generated from templates; `workspace upgrade` regenerates them (backing up the old copy) when the Core moves or changes.
RENDERED_FILES = {
    "AGENTS.md.tmpl": "AGENTS.md",
    "CLAUDE.md.tmpl": "CLAUDE.md",
    "claude-settings.json.tmpl": ".claude/settings.json",
    "vf.cmd.tmpl": "vf.cmd",
    "vf.ps1.tmpl": "vf.ps1",
    "vf.sh.tmpl": "vf",
    "gitignore.tmpl": ".gitignore",
}
# Created once from a template and then owned by the user: never overwritten.
USER_FILES = {"config.json.tmpl": "config.json"}
OPTIONAL_ENV_KEYS = ["ELEVENLABS_API_KEY"]  # only the voice step needs it
ENV_WORKSPACES = "VF_WORKSPACES"  # parent folder of the workspaces made by `vf new-workspace`
REQUIRED_MODULES = ["fastapi", "uvicorn", "pydantic", "multipart", "requests", "playwright", "numpy"]
OPTIONAL_MODULES = {"cv2": "research-add (opencv-python)", "yt_dlp": "research-add (yt-dlp)",
                    "faster_whisper": "research-add (faster-whisper)"}
MIN_PYTHON = (3, 10)


def _posix(path: Path) -> str:
    return str(path).replace("\\", "/")


def claude_deny_pattern(path: Path) -> str:
    """Claude Code permission path pattern for 'everything under <path>': `//` marks an absolute path and Windows
    drive letters are written POSIX-style in lower case (`D:\\x` -> `//d/x/**`)."""
    text = _posix(Path(path).resolve())
    if len(text) > 1 and text[1] == ":":
        text = "/" + text[0].lower() + text[2:]
    return "/" + text.rstrip("/") + "/**"


def _render(template: str, workspace: Path) -> str:
    toolkit = paths.TOOLKIT_ROOT
    values = {
        "{{TOOLKIT}}": str(toolkit),
        "{{TOOLKIT_POSIX}}": _posix(toolkit),
        "{{TOOLKIT_DENY}}": claude_deny_pattern(toolkit),
        "{{WORKSPACE}}": str(workspace),
        "{{WORKSPACE_POSIX}}": _posix(workspace),
        "{{PYTHON}}": sys.executable,
        "{{PYTHON_POSIX}}": _posix(Path(sys.executable)),
        "{{VERSION}}": paths.toolkit_version(),
    }
    for key, val in values.items():
        template = template.replace(key, val)
    return template


# ----------------------------------------------------------------------------------------------------- init
def init_workspace(target: str | Path, set_default: bool = False, with_example: bool = False) -> dict:
    target = Path(target).expanduser().resolve()
    toolkit = paths.TOOLKIT_ROOT.resolve()
    if target == toolkit or paths.is_inside(target, toolkit):
        raise paths.WorkspaceError(f"Workspace `{target}` nằm trong thư mục toolkit. Hãy chọn một thư mục NGOÀI repo.")
    if paths.is_inside(toolkit, target):
        raise paths.WorkspaceError(f"Workspace `{target}` chứa cả thư mục toolkit `{toolkit}`. Hãy chọn một thư mục riêng, không phải thư mục cha của repo.")

    marker_path = target / paths.MARKER
    existing: dict = {}
    if marker_path.is_file():
        try:
            existing = json.loads(marker_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise paths.WorkspaceError(f"`{marker_path}` hỏng: {exc}") from exc
        if int(existing.get("layout_version", 0)) > paths.LAYOUT_VERSION:
            raise paths.WorkspaceError("Workspace này dùng layout mới hơn toolkit; hãy cập nhật toolkit trước.")

    created: List[str] = []
    kept: List[str] = []
    target.mkdir(parents=True, exist_ok=True)
    for name in WORKSPACE_DIRS:
        folder = target / name
        if not folder.exists():
            folder.mkdir(parents=True)
            created.append(name + "/")

    _write_marker(target, existing)
    (created if not existing else kept).append(paths.MARKER)

    for tmpl_name, dest_rel in {**RENDERED_FILES, **USER_FILES}.items():
        dest = target / dest_rel
        if dest.exists():
            kept.append(dest_rel)  # never overwrite what the user may have edited (`workspace upgrade` refreshes)
            continue
        _write_rendered(tmpl_name, dest, target)
        created.append(dest_rel)

    env_dest = target / ".env"
    if env_dest.exists():
        kept.append(".env")
    else:
        example = paths.TOOLKIT_ROOT / ".env.example"
        env_dest.write_text(example.read_text(encoding="utf-8") if example.is_file() else "", encoding="utf-8")
        created.append(".env")
    cookies_dest = target / "flow_cookies.txt"
    if cookies_dest.exists():
        kept.append("flow_cookies.txt")
    else:
        cookies_dest.write_text("", encoding="utf-8")
        created.append("flow_cookies.txt")

    if with_example:
        example = paths.TOOLKIT_ROOT / "examples" / "demo-product"
        project_dest = target / "projects" / "demo-product"
        if project_dest.exists():
            kept.append("projects/demo-product/")
        else:
            # copyfile, not copy2: the Core is read-only and its file attributes must not follow into the workspace
            shutil.copytree(example / "project", project_dest, copy_function=shutil.copyfile)
            for sub in ("01_research/refs/keyframes", "03_assets/images", "03_assets/videos", "03_assets/voice", "04_edit/clips"):
                (project_dest / sub).mkdir(parents=True, exist_ok=True)
            sources_file = project_dest / "01_research" / "sources.jsonl"
            if not sources_file.exists():  # the example ships its own evidence ledger
                sources_file.write_text("", encoding="utf-8")
            created.append("projects/demo-product/")
        image_dest = target / "reference" / "demo_product_front.png"
        if image_dest.exists():
            kept.append("reference/demo_product_front.png")
        else:
            shutil.copyfile(example / "reference" / "demo_product_front.png", image_dest)
            created.append("reference/demo_product_front.png")

    pointer_written = ""
    if set_default:
        pointer = paths.pointer_file()
        pointer.parent.mkdir(parents=True, exist_ok=True)
        pointer.write_text(str(target) + "\n", encoding="utf-8")
        pointer_written = str(pointer)

    return {
        "workspace": str(target),
        "created": created,
        "kept": kept,
        "default_pointer": pointer_written,
        "next_steps": [
            f"Điền khoá vào `{env_dest}` (không dán khoá vào chat).",
            f"Mở agent trong thư mục: cd \"{target}\"",
            "Trong workspace dùng lệnh ngắn: .\\vf status <slug> (Windows) hoặc ./vf status <slug> (macOS/Linux)",
        ],
    }


def _write_marker(target: Path, existing: dict) -> None:
    marker = {
        "layout_version": paths.LAYOUT_VERSION,
        "created_at": existing.get("created_at") or time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "toolkit_path": str(paths.TOOLKIT_ROOT.resolve()),
        "toolkit_version": paths.toolkit_version(),
        "python": sys.executable,
    }
    (target / paths.MARKER).write_text(json.dumps(marker, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_rendered(tmpl_name: str, dest: Path, workspace: Path) -> None:
    text = _render((TEMPLATE_DIR / tmpl_name).read_text(encoding="utf-8"), workspace)
    dest.parent.mkdir(parents=True, exist_ok=True)
    newline = "\r\n" if dest.suffix == ".cmd" else "\n"
    with open(dest, "w", encoding="utf-8", newline=newline) as fh:
        fh.write(text)
    if tmpl_name == "vf.sh.tmpl" and os.name != "nt":
        dest.chmod(dest.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def workspaces_root(root: str = "") -> Path:
    """Parent folder of named workspaces: --root, else $VF_WORKSPACES, else ~/viralforge-workspaces."""
    text = (root or os.environ.get(ENV_WORKSPACES) or "").strip()
    return Path(text).expanduser() if text else Path.home() / "viralforge-workspaces"


def new_workspace(name: str, root: str = "", set_default: bool = False, with_example: bool = False) -> dict:
    """`vf new-workspace <name>`: a workspace at <workspaces root>/<name> (name: letters, digits, '-', '_')."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name or ""):
        raise paths.WorkspaceError(f"Tên workspace không hợp lệ: `{name}` (chỉ chữ, số, '-' và '_', tối đa 64 ký tự).")
    target = workspaces_root(root) / name
    if (target / paths.MARKER).is_file():
        raise paths.WorkspaceError(f"Workspace `{target}` đã tồn tại. Dùng `vf workspace upgrade \"{target}\"` để làm mới.")
    return init_workspace(target, set_default=set_default, with_example=with_example)


# ---------------------------------------------------------------------------------------------------- upgrade
def upgrade_workspace(target: str | Path = "") -> dict:
    """Regenerate the template files (launchers, agent rules, Claude settings) for the current Core; the previous
    copies go to backups/templates-<time>/. Data, .env, cookies and config.json are never touched."""
    target = Path(target).expanduser().resolve() if target else paths.require_workspace()
    if not (target / paths.MARKER).is_file():
        raise paths.WorkspaceError(f"`{target}` chưa phải workspace (thiếu `{paths.MARKER}`).")
    toolkit = paths.TOOLKIT_ROOT.resolve()
    if target == toolkit or paths.is_inside(target, toolkit) or paths.is_inside(toolkit, target):
        raise paths.WorkspaceError(f"Workspace `{target}` và Core `{toolkit}` không được lồng nhau.")
    try:
        existing = paths.read_marker(target)
    except (OSError, ValueError) as exc:
        raise paths.WorkspaceError(f"`{target / paths.MARKER}` hỏng: {exc}") from exc
    if int(existing.get("layout_version", 0)) > paths.LAYOUT_VERSION:
        raise paths.WorkspaceError("Workspace này dùng layout mới hơn Core; hãy cập nhật Core trước.")
    backup_dir = target / "backups" / time.strftime("templates-%Y%m%d-%H%M%S")
    created, refreshed, unchanged, backed_up = [], [], [], []
    for name in WORKSPACE_DIRS:
        if not (target / name).exists():
            (target / name).mkdir(parents=True)
            created.append(name + "/")
    for tmpl_name, dest_rel in RENDERED_FILES.items():
        dest = target / dest_rel
        old = dest.read_bytes() if dest.is_file() else None
        _write_rendered(tmpl_name, dest, target)
        if old is None:
            created.append(dest_rel)
        elif old == dest.read_bytes():
            unchanged.append(dest_rel)
        else:
            keep = backup_dir / dest_rel
            keep.parent.mkdir(parents=True, exist_ok=True)
            keep.write_bytes(old)
            backed_up.append(dest_rel)
            refreshed.append(dest_rel)
    for tmpl_name, dest_rel in USER_FILES.items():
        if not (target / dest_rel).exists():
            _write_rendered(tmpl_name, target / dest_rel, target)
            created.append(dest_rel)
    _write_marker(target, existing)
    return {
        "workspace": str(target), "core": str(toolkit), "layout_version": paths.LAYOUT_VERSION,
        "previous_layout_version": int(existing.get("layout_version", 0)), "previous_core": existing.get("toolkit_path", ""),
        "created": created, "refreshed": refreshed, "unchanged": unchanged,
        "backup_dir": str(backup_dir) if backed_up else "",
    }


# ---------------------------------------------------------------------------------------------------- doctor
def _env_key_state(env_path: Path) -> Dict[str, object]:
    names: List[str] = []
    if env_path.is_file():
        for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip().strip('"').strip("'")
            placeholder = value.lower().startswith("your_") or "your_project_id" in value.lower()
            if key.strip() and value and not placeholder:
                names.append(key.strip())
    return {"file": env_path.is_file(), "keys_set": sorted(names), "missing_keys": [k for k in OPTIONAL_ENV_KEYS if k not in names]}


def _find_chrome() -> Optional[str]:
    from vforge.core.browsers import find_chrome_or_edge

    found = find_chrome_or_edge()
    return found[0] if found else None


def doctor() -> dict:
    res = paths.get_resolution()
    root = res.path
    state = integrity.check()
    kit = paths.kit_root()
    problems: List[str] = []
    warnings: List[str] = []

    if res.mode == "invalid":
        problems.append(res.problem)
    elif res.mode == "legacy":
        warnings.append("Chưa cấu hình workspace (đang ở chế độ cũ, dữ liệu ghi cạnh code). Chạy `vf workspace init <thư-mục>`.")

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg:
        problems.append("Thiếu `ffmpeg` trong PATH.")
    if not ffprobe:
        problems.append("Thiếu `ffprobe` trong PATH.")
    chrome = _find_chrome()
    if not chrome:
        warnings.append("Không thấy Chrome hoặc Edge cài sẵn (Playwright dùng channel chrome/msedge để chạy Google Flow).")
    dirty = state["modified"] + state["missing"] + state["extra"]
    if state["clean"] is False:
        warnings.append(f"Core có {len(dirty)} tệp khác bản gốc (chi tiết: vf check-clean); lệnh vận hành sẽ bị chặn.")
    elif state["clean"] is None:
        warnings.append("Không kiểm tra được Core (thiếu git, chưa cài bằng setup); lệnh vận hành sẽ bị chặn.")
    marker_layout = 0
    if res.mode == "workspace":
        try:
            marker_layout = int(paths.read_marker(root).get("layout_version", 0))
        except (OSError, ValueError):
            marker_layout = 0
        if marker_layout < paths.LAYOUT_VERSION:
            warnings.append(f"Workspace dùng layout {marker_layout}; chạy `vf workspace upgrade` để làm mới launcher và luật cho agent.")
    if not (kit / "skill").exists():
        warnings.append(f"Chưa có `short-video-kit` tại `{kit}`: bỏ qua phân tích nhịp cắt và biên dịch `project.json`.")

    env_state = _env_key_state(root / ".env")
    if res.mode != "invalid" and not env_state["file"]:
        warnings.append("Chưa có file `.env` trong workspace.")
    if env_state["missing_keys"]:
        warnings.append("Chưa đặt: " + ", ".join(env_state["missing_keys"]) + " (cần cho bước tạo giọng đọc).")

    cookies = root / "flow_cookies.txt"
    db_path = root / "flow_studio.db"
    accounts: Dict[str, object] = {"count": 0, "with_cookies": 0}
    if db_path.is_file():
        try:
            conn = sqlite3.connect(f"file:{_posix(db_path)}?mode=ro", uri=True)
            try:
                row = conn.execute("SELECT COUNT(*), COALESCE(SUM(cookie_count > 0), 0) FROM flow_accounts").fetchone()
                accounts = {"count": int(row[0]), "with_cookies": int(row[1])}
            finally:
                conn.close()
        except sqlite3.Error:
            warnings.append("Không đọc được bảng flow_accounts trong flow_studio.db.")

    exit_code = 0
    if res.mode == "invalid":
        exit_code = 1
    elif not ffmpeg or not ffprobe:
        exit_code = 2
    return {
        "ok": not problems,
        "exit_code": exit_code,
        "workspace_path": str(root),
        "mode": res.mode,
        "source": res.source,
        "layout_version": paths.LAYOUT_VERSION,
        "toolkit_path": str(paths.TOOLKIT_ROOT),
        "toolkit_version": paths.toolkit_version(),
        "toolkit_mode": state["mode"],
        "toolkit_clean": state["clean"],
        "toolkit_dirty_files": dirty[:20],
        "workspace_layout_version": marker_layout,
        "python": sys.executable,
        "ffmpeg": bool(ffmpeg),
        "ffprobe": bool(ffprobe),
        "chrome_or_edge": chrome,
        "svk_present": (kit / "skill").exists(),
        "svk_path": str(kit),
        "env": env_state,
        "cookies_file_present": cookies.is_file() and cookies.stat().st_size > 0,
        "db_present": db_path.is_file(),
        "flow_accounts": accounts,
        "problems": problems,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------------------------------- verify
def verify() -> dict:
    """`vf verify`: everything `doctor` checks, plus the Python version and the packages, in one go/no-go answer."""
    info = doctor()
    problems: List[str] = list(info["problems"])
    warnings: List[str] = list(info["warnings"])
    py_ok = sys.version_info[:2] >= MIN_PYTHON
    if not py_ok:
        problems.append(f"Cần Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ (đang chạy {sys.version.split()[0]}).")
    missing = [m for m in REQUIRED_MODULES if importlib.util.find_spec(m) is None]
    if missing:
        problems.append("Thiếu thư viện Python: " + ", ".join(missing) + " (chạy lại setup).")
    optional_missing = {m: why for m, why in OPTIONAL_MODULES.items() if importlib.util.find_spec(m) is None}
    for why in optional_missing.values():
        warnings.append(f"Chưa cài thư viện tuỳ chọn cho {why}.")
    if info["mode"] != "workspace":
        problems.append("Chưa có workspace hợp lệ: vf new-workspace <tên>  (hoặc đặt VF_WORKSPACE).")
    if info["toolkit_clean"] is not True:
        problems.append("Core không sạch hoặc không kiểm tra được (chi tiết: vf check-clean).")
    info.update({
        "python_version": sys.version.split()[0], "python_ok": py_ok, "missing_packages": missing,
        "missing_optional_packages": sorted(optional_missing), "problems": problems, "warnings": warnings,
        "ok": not problems, "core_installed": paths.is_installed_core(), "core_home_default": str(paths.default_core_home()),
    })
    info["exit_code"] = 0 if not problems else 1
    return info


# --------------------------------------------------------------------------------------------------- migrate
def tree_stats(path: Path) -> tuple[int, int]:
    files = total = 0
    for dirpath, _dirs, names in os.walk(path):
        for name in names:
            try:
                total += (Path(dirpath) / name).stat().st_size
                files += 1
            except OSError:
                continue
    return files, total


def tree_digest(path: Path) -> str:
    h = hashlib.sha256()
    for dirpath, dirs, names in os.walk(path):
        dirs.sort()
        for name in sorted(names):
            file_path = Path(dirpath) / name
            h.update(file_path.relative_to(path).as_posix().encode("utf-8"))
            with open(file_path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
    return h.hexdigest()


def _copy_dir(src: Path, dst: Path, merge: bool) -> dict:
    copied = skipped = 0
    for dirpath, _dirs, names in os.walk(src):
        rel = Path(dirpath).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for name in names:
            target = dst / rel / name
            if target.exists():
                skipped += 1
                continue
            shutil.copy2(Path(dirpath) / name, target)
            copied += 1
    return {"copied": copied, "skipped_existing": skipped}


def _backup_db(src_db: Path, dst_db: Path) -> dict:
    """Consistent copy through the SQLite backup API (safe even while the Studio is running / WAL files exist)."""
    tables: Dict[str, List[int]] = {}
    src = sqlite3.connect(f"file:{_posix(src_db)}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(str(dst_db))
        try:
            src.backup(dst)
            names = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            for name in names:
                tables[name] = [
                    src.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0],
                    dst.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0],
                ]
        finally:
            dst.close()
    finally:
        src.close()
    return {"row_counts": tables, "rows_match": all(a == b for a, b in tables.values())}


def _is_untouched_template(dest_file: Path, name: str) -> bool:
    """`workspace init` creates an empty flow_cookies.txt and a .env copied from .env.example. Until the user has put
    real values there those files are placeholders that a migration may replace."""
    try:
        if name == "flow_cookies.txt":
            return dest_file.stat().st_size == 0
        if name == ".env":
            example = paths.TOOLKIT_ROOT / ".env.example"
            return example.is_file() and dest_file.read_text(encoding="utf-8") == example.read_text(encoding="utf-8")
    except OSError:
        return False
    return False


def plan_migration(src: Path, include_chrome_profile: bool) -> List[dict]:
    items: List[dict] = []
    for name in ("projects", "reference", "downloads", "SAVED_GOOGLE_FLOW_MEDIA"):
        if (src / name).is_dir():
            items.append({"name": name, "kind": "dir"})
    for folder in sorted(src.glob("work_*")):
        if folder.is_dir():
            items.append({"name": folder.name, "kind": "dir"})
    storage = src / "studio_storage"
    if storage.is_dir():
        for child in sorted(storage.iterdir()):
            if child.name.startswith(".flow_browser"):
                continue  # lock files are never copied
            if child.name.startswith("chrome_flow_profile") and not include_chrome_profile:
                continue
            if child.is_dir():
                items.append({"name": f"studio_storage/{child.name}", "kind": "dir"})
            elif child.is_file():
                items.append({"name": f"studio_storage/{child.name}", "kind": "file"})
    for name in (".env", "flow_cookies.txt"):
        if (src / name).is_file():
            items.append({"name": name, "kind": "file"})
    if (src / "flow_studio.db").is_file():
        items.append({"name": "flow_studio.db", "kind": "db"})
    return items


def migrate(
    src_repo: str | Path,
    dest: str | Path,
    dry_run: bool = False,
    merge: bool = False,
    include_chrome_profile: bool = False,
    sha256: bool = False,
) -> dict:
    """COPY (never move) the data of an old in-repo layout into a workspace. The source is only read."""
    src = Path(src_repo).expanduser().resolve()
    dest = Path(dest).expanduser().resolve()
    if not src.is_dir():
        raise paths.WorkspaceError(f"Không thấy thư mục nguồn `{src}`.")
    if dest == src or paths.is_inside(dest, src):
        raise paths.WorkspaceError("Workspace đích không được trùng hoặc nằm trong thư mục nguồn.")
    if not (dest / paths.MARKER).is_file():
        raise paths.WorkspaceError(f"`{dest}` chưa phải workspace. Chạy trước: python vf.py workspace init \"{dest}\"")

    items = plan_migration(src, include_chrome_profile)
    problems: List[str] = []
    totals = {"files": 0, "bytes": 0}
    for item in items:
        s = src / item["name"]
        d = dest / item["name"]
        if item["kind"] == "dir":
            item["files"], item["bytes"] = tree_stats(s)
        else:
            item["files"], item["bytes"] = 1, s.stat().st_size
        totals["files"] += item["files"]
        totals["bytes"] += item["bytes"]
        exists = d.exists() and (any(d.iterdir()) if d.is_dir() else True)
        if exists and item["kind"] == "file" and _is_untouched_template(d, item["name"]):
            exists = False
            item["replaces_init_placeholder"] = True
        item["dest_exists"] = bool(exists)
        if exists and not merge and not dry_run:
            problems.append(f"`{item['name']}` đã có trong workspace đích (dùng --merge để chỉ bổ sung file còn thiếu).")
    result = {
        "dry_run": dry_run, "source": str(src), "dest": str(dest), "items": items, "totals": totals,
        "chrome_profile_included": include_chrome_profile, "problems": problems, "verified": None,
    }
    if dry_run or problems:
        result["ok"] = not problems
        return result

    verified = True
    for item in items:
        s, d = src / item["name"], dest / item["name"]
        d.parent.mkdir(parents=True, exist_ok=True)
        if item["kind"] == "dir":
            item.update(_copy_dir(s, d, merge))
            if not merge:
                same_stats = tree_stats(d) == (item["files"], item["bytes"])
                item["stats_match"] = same_stats
                verified &= same_stats
                if sha256:
                    item["sha256_match"] = tree_digest(s) == tree_digest(d)
                    verified &= item["sha256_match"]
        elif item["kind"] == "file":
            if d.exists() and merge and not item.get("replaces_init_placeholder"):
                item["skipped_existing"] = 1
            else:
                shutil.copy2(s, d)
                item["stats_match"] = d.stat().st_size == s.stat().st_size
                verified &= item["stats_match"]
        elif item["kind"] == "db":
            if d.exists() and merge:
                item["skipped_existing"] = 1
            else:
                info = _backup_db(s, d)
                item.update(info)
                verified &= info["rows_match"]
    result["verified"] = bool(verified)
    result["ok"] = bool(verified)
    return result
