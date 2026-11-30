"""Bridge from the Web Studio to an external video editor (OpenCut running on this machine).

The "Mở editor" button of a video opens OpenCut's `/studio-import` page (`integrations/opencut/`), which reads the
manifest built here, downloads the clips and lays them out on a fresh OpenCut project, one after another in scene
order. OpenCut keeps its projects in the browser, so nothing is written back to the Studio.

Settings live in `<workspace>/editor.json` (never in `.env`, which holds secrets):
    {"opencut_dir": "D:/tools/opencut-classic", "port": 3100, "mode": "build"}
`OPENCUT_DIR` / `OPENCUT_PORT` / `OPENCUT_MODE` environment variables override it. Without `opencut_dir` the button explains
the setup. `mode` is `build` (default: a production build, `next build` once and then `next start`: faster and steadier) or
`dev` (`next dev`, only for debugging OpenCut itself).
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import List, Optional

from vforge.config import defaults
from vforge.core import database as core_db

DEFAULT_PORT = 3100
START_TIMEOUT_SEC = 90
BUILD_TIMEOUT_SEC = 900
_BUILD_LOCK = threading.Lock()


def _settings() -> dict:
    data: dict = {}
    path = core_db.PROJECT_ROOT / "editor.json"
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    opencut_dir = os.environ.get("OPENCUT_DIR") or data.get("opencut_dir") or ""
    try:
        port = int(os.environ.get("OPENCUT_PORT") or data.get("port") or DEFAULT_PORT)
    except (TypeError, ValueError):
        port = DEFAULT_PORT
    mode = str(os.environ.get("OPENCUT_MODE") or data.get("mode") or "build").strip().lower()
    return {"opencut_dir": str(opencut_dir).strip(), "port": port, "mode": mode if mode in ("build", "dev") else "build"}


def origins() -> List[str]:
    """Browser origins of the editor: the only ones allowed to call the Studio API from another port (CORS)."""
    port = _settings()["port"]
    return [f"http://localhost:{port}", f"http://127.0.0.1:{port}"]


def _web_dir(opencut_dir: str) -> Path:
    return Path(opencut_dir) / "apps" / "web"


def _next_cli(opencut_dir: str) -> Optional[Path]:
    for rel in ("node_modules/next/dist/bin/next", "../../node_modules/next/dist/bin/next"):
        cli = (_web_dir(opencut_dir) / rel).resolve()
        if cli.is_file():
            return cli
    return None


def _build_marker(opencut_dir: str) -> Path:
    return _web_dir(opencut_dir) / ".next" / "BUILD_ID"


def _inputs_mtime(opencut_dir: str) -> float:
    """Newest change among the files we maintain inside OpenCut (the import page, the Next config)."""
    web = _web_dir(opencut_dir)
    times = [p.stat().st_mtime for p in (web / "src" / "app" / "studio-import" / "page.tsx", web / "next.config.ts") if p.is_file()]
    return max(times) if times else 0.0


def is_built(opencut_dir: str) -> bool:
    """A production build exists and is newer than the import page / config (otherwise it must be rebuilt)."""
    marker = _build_marker(opencut_dir)
    try:
        return marker.is_file() and marker.stat().st_mtime >= _inputs_mtime(opencut_dir)
    except OSError:
        return False


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.6):
            return True
    except OSError:
        return False


def status() -> dict:
    s = _settings()
    configured = bool(s["opencut_dir"])
    installed = configured and _web_dir(s["opencut_dir"]).is_dir() and _next_cli(s["opencut_dir"]) is not None
    running = _port_open(s["port"])
    built = bool(installed) and is_built(s["opencut_dir"])
    if not configured:
        hint = "Chưa cấu hình editor. Làm theo integrations/opencut/README.md rồi ghi `opencut_dir` vào editor.json của workspace."
    elif not installed:
        hint = f"Không thấy OpenCut đã cài trong `{s['opencut_dir']}` (thiếu apps/web/node_modules). Xem integrations/opencut/README.md."
    else:
        hint = ""
    return {
        "configured": configured,
        "installed": bool(installed),
        "running": running,
        "mode": s["mode"],
        "built": built,
        "building": _BUILD_LOCK.locked(),
        "needs_build": bool(installed) and s["mode"] == "build" and not built,
        "url": f"http://localhost:{s['port']}",
        "port": s["port"],
        "hint": hint,
    }


def _flags() -> int:
    if os.name != "nt":
        return 0
    return getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)


def build() -> dict:
    """Run `next build` of OpenCut (about a minute). Returns {"built": bool, "error": str}; only one build at a time."""
    st = status()
    if not st["configured"] or not st["installed"]:
        return {"built": False, "error": st["hint"]}
    node = shutil.which("node")
    if not node:
        return {"built": False, "error": "Không tìm thấy Node.js (lệnh `node`) trên máy."}
    if not _BUILD_LOCK.acquire(blocking=False):
        return {"built": False, "error": "Editor đang được build bởi một lần bấm khác; thử lại sau khoảng một phút."}
    try:
        s = _settings()
        log_dir = core_db.PROJECT_ROOT / "debug"
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / "opencut-build.log", "ab") as log:
            try:
                proc = subprocess.run(
                    [node, str(_next_cli(s["opencut_dir"])), "build"],
                    cwd=str(_web_dir(s["opencut_dir"])), stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                    timeout=BUILD_TIMEOUT_SEC, creationflags=_flags() if os.name == "nt" else 0,
                )
            except subprocess.TimeoutExpired:
                return {"built": False, "error": f"Build OpenCut quá {BUILD_TIMEOUT_SEC // 60} phút. Xem {log_dir / 'opencut-build.log'}."}
        if proc.returncode != 0 or not is_built(s["opencut_dir"]):
            return {"built": False, "error": f"Build OpenCut thất bại (mã {proc.returncode}). Xem {log_dir / 'opencut-build.log'}."}
        return {"built": True, "error": ""}
    finally:
        _BUILD_LOCK.release()


def start() -> dict:
    """Start OpenCut in the background (detached: it keeps running after the Studio restarts).

    Mode `build` (default): build first when there is no build or the import page changed, then `next start`.
    Mode `dev`: `next dev`."""
    st = status()
    if st["running"]:
        return {**st, "started": False}
    if not st["configured"] or not st["installed"]:
        return {**st, "started": False, "error": st["hint"]}
    s = _settings()
    node = shutil.which("node")
    if not node:
        return {**st, "started": False, "error": "Không tìm thấy Node.js (lệnh `node`) trên máy."}
    built_now = False
    if s["mode"] == "build" and not st["built"]:
        res = build()
        if not res["built"]:
            return {**status(), "started": False, "error": res["error"]}
        built_now = True
    cli = _next_cli(s["opencut_dir"])
    args = ["start", "-p", str(s["port"])] if s["mode"] == "build" else ["dev", "--turbopack", "-p", str(s["port"])]
    log_dir = core_db.PROJECT_ROOT / "debug"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / "opencut.log", "ab")
    try:
        subprocess.Popen(
            [node, str(cli), *args],
            cwd=str(_web_dir(s["opencut_dir"])),
            stdout=log,
            stderr=log,
            stdin=subprocess.DEVNULL,
            creationflags=_flags(),
            close_fds=True,
        )
    finally:
        log.close()  # the child keeps its own copy of the handle
    deadline = time.time() + START_TIMEOUT_SEC
    while time.time() < deadline:
        if _port_open(s["port"]):
            return {**status(), "started": True, "built_now": built_now}
        time.sleep(1.0)
    return {**status(), "started": False, "error": f"OpenCut chưa mở cổng {s['port']} sau {START_TIMEOUT_SEC} giây. Xem {log_dir / 'opencut.log'}."}


def _media_url(rel: str) -> str:
    return f"/media/{rel}"


def build_manifest(conn, project_id: int) -> Optional[dict]:
    """Ordered clips of one video for the editor, or None when the video does not exist.

    Prefers the speed-adjusted, trimmed shots (`studio_storage/proj_<id>/_trimmed/trim_NNN_<sceneid>_spd*.mp4`: the
    plan's exact durations at the project speed, i.e. what the master is built from); a scene without one falls back to
    its raw 8-second clip. `ready` = every scene has a clip."""
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not proj:
        return None
    scenes = [dict(r) for r in conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order ASC, id ASC", (project_id,)).fetchall()]
    root = core_db.PROJECT_ROOT
    trimmed_dir = core_db.MEDIA_STORAGE_DIR / f"proj_{project_id}" / "_trimmed"
    clips: List[dict] = []
    missing: List[int] = []
    for idx, sc in enumerate(scenes, 1):
        raw_rel = sc.get("video_clip_relpath") or ""
        raw_ok = bool(raw_rel) and (root / raw_rel).is_file()
        trimmed = None
        if trimmed_dir.is_dir():
            for cand in sorted(trimmed_dir.glob(f"trim_*_{sc['id']}_spd*.mp4")):
                if cand.is_file() and cand.stat().st_size > 0:
                    trimmed = cand
                    break
        if trimmed is not None:
            rel, kind = trimmed.relative_to(root).as_posix(), "trimmed"
        elif raw_ok:
            rel, kind = raw_rel, "raw"
        else:
            missing.append(idx)
            continue
        clips.append({
            "scene": idx,
            "name": f"scene_{idx:02d}.mp4",
            "url": _media_url(rel),
            "kind": kind,
            "duration_sec": round(float(sc.get("duration_sec") or 0), 2),
            "label": sc.get("phase_label") or f"SCENE-{idx:02d}",
        })
    return {
        "project_id": project_id,
        "title": proj["title"],
        "aspect_ratio": proj["aspect_ratio"] or "9:16",
        "speed_multiplier": defaults.speed(proj["speed_multiplier"]),
        "scene_total": len(scenes),
        "ready": bool(scenes) and not missing,
        "missing_scenes": missing,
        "clips": clips,
    }
