"""Bridge from the Web Studio to an external video editor (OpenCut running on this machine).

The "Mở editor" button of a video opens OpenCut's `/studio-import` page (`integrations/opencut/`), which reads the
manifest built here, downloads the clips and lays them out on a fresh OpenCut project, one after another in scene
order. OpenCut keeps its projects in the browser, so nothing is written back to the Studio.

Settings live in `<workspace>/editor.json` (never in `.env`, which holds secrets):
    {"opencut_dir": "D:/tools/opencut-classic", "port": 3100}
`OPENCUT_DIR` / `OPENCUT_PORT` environment variables override it. Without `opencut_dir` the button explains the setup.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import List, Optional

from vforge.core import database as core_db

DEFAULT_PORT = 3100
START_TIMEOUT_SEC = 90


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
    return {"opencut_dir": str(opencut_dir).strip(), "port": port}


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
        "url": f"http://localhost:{s['port']}",
        "port": s["port"],
        "hint": hint,
    }


def start() -> dict:
    """Start OpenCut's dev server in the background (detached: it keeps running after the Studio restarts)."""
    st = status()
    if st["running"]:
        return {**st, "started": False}
    if not st["configured"] or not st["installed"]:
        return {**st, "started": False, "error": st["hint"]}
    s = _settings()
    node = shutil.which("node")
    if not node:
        return {**st, "started": False, "error": "Không tìm thấy Node.js (lệnh `node`) trên máy."}
    cli = _next_cli(s["opencut_dir"])
    log_dir = core_db.PROJECT_ROOT / "debug"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / "opencut.log", "ab")
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.Popen(
            [node, str(cli), "dev", "--turbopack", "-p", str(s["port"])],
            cwd=str(_web_dir(s["opencut_dir"])),
            stdout=log,
            stderr=log,
            stdin=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )
    finally:
        log.close()  # the child keeps its own copy of the handle
    deadline = time.time() + START_TIMEOUT_SEC
    while time.time() < deadline:
        if _port_open(s["port"]):
            return {**status(), "started": True}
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
        "speed_multiplier": float(proj["speed_multiplier"] or 1.55),
        "scene_total": len(scenes),
        "ready": bool(scenes) and not missing,
        "missing_scenes": missing,
        "clips": clips,
    }
