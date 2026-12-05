"""Live sync: a picture or clip is visible everywhere the moment it is saved, not at the end of the step.

Before 2.4.0 a finished picture / clip reached `projects/<slug>/03_assets/` only when the whole `gen` step ended, the master
was re-encoded synchronously after every clip (blocking the next scene), and the Web Studio only noticed work started from
ITS OWN process (a `vf gen` run by an agent never refreshed the open video page). Three pieces fix that:

- `mirror_scene_asset`: copy ONE scene's picture / clip to the project folder (atomically) and update `state.json`.
- `media_state`: a cheap signature of every scene's media (files + DB status + master) that the Studio polls once a second;
  whatever process changed something, the signature changes and the page reloads that video.
- `LiveAssembler`: re-assembles the master video in the background, coalescing requests, so it never blocks rendering.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

from vforge.core import database as core_db

_STATE_LOCK = threading.Lock()


def _project_dir(conn, project_id: int) -> Optional[Path]:
    row = conn.execute("SELECT slug FROM projects WHERE id = ?", (int(project_id),)).fetchone()
    slug = (row["slug"] if row else "") or ""
    if not slug:
        return None
    pdir = Path(core_db.PROJECT_ROOT) / "projects" / slug
    return pdir if pdir.is_dir() else None


def _atomic_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _update_state(pdir: Path, scene_order: int, scene_id: int, **flags: bool) -> None:
    path = pdir / "03_assets" / "state.json"
    with _STATE_LOCK:
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
            records = records if isinstance(records, list) else []
        except (OSError, ValueError):
            records = []
        rec = next((r for r in records if isinstance(r, dict) and int(r.get("scene_order", 0)) == int(scene_order)), None)
        if rec is None:
            rec = {"scene_order": int(scene_order), "scene_id": int(scene_id), "image_ready": False, "video_ready": False, "voice_ready": False}
            records.append(rec)
            records.sort(key=lambda r: int(r.get("scene_order", 0)))
        rec.update(flags)
        tmp = path.with_name(path.name + ".part")
        tmp.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)


def mirror_scene_asset(project_id: int, scene_id: int, kind: str = "all") -> Dict[str, Any]:
    """Copy scene `scene_id`'s saved picture (`kind` = image), end frame and/or clip (video) from the database paths to
    `projects/<slug>/03_assets/` and mark them in `state.json`. Returns what was copied; a project that has no folder
    (made only in the Studio) simply copies nothing. Never raises for a missing file."""
    copied: Dict[str, Any] = {"copied": [], "skipped": ""}
    conn = core_db.get_db()
    try:
        sc = conn.execute("SELECT * FROM scenes WHERE id = ? AND project_id = ?", (int(scene_id), int(project_id))).fetchone()
        pdir = _project_dir(conn, project_id)
    finally:
        conn.close()
    if sc is None:
        copied["skipped"] = "scene not found"
        return copied
    if pdir is None:
        copied["skipped"] = "no project folder"
        return copied
    od = int(sc["scene_order"])
    plan = []
    if kind in ("image", "all"):
        plan.append(("image", sc["first_frame_relpath"], pdir / "03_assets" / "images" / f"scene_{od:02d}_first_frame.jpg"))
        plan.append(("end_frame", sc["end_frame_relpath"], pdir / "03_assets" / "images" / f"scene_{od:02d}_end_frame.jpg"))
    if kind in ("video", "all"):
        plan.append(("video", sc["video_clip_relpath"], pdir / "03_assets" / "videos" / f"scene_{od:02d}_clip.mp4"))
    flags: Dict[str, bool] = {}
    for what, rel, dst in plan:
        rel = (rel or "").strip()
        src = (Path(core_db.PROJECT_ROOT) / rel) if rel else None
        if what == "end_frame" and not (rel and rel.startswith("studio_storage/")):
            continue  # an end frame the person supplied already lives in the workspace
        if src is None or not src.is_file() or src.stat().st_size == 0:
            continue
        try:
            _atomic_copy(src, dst)
        except OSError:
            continue
        copied["copied"].append(what)
        if what == "image":
            flags["image_ready"] = True
        elif what == "video":
            flags["video_ready"] = True
    if flags:
        _update_state(pdir, od, int(sc["id"]), **flags)
    return copied


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def media_state(conn, project_id: int) -> Dict[str, Any]:
    """`{sig, scenes, merged_at}` for the Web Studio's 1-second poll: per scene the DB status and the modification time of
    its picture, end frame and clip, plus the master video. `sig` changes whenever any of it changes, whoever did it."""
    root = Path(core_db.PROJECT_ROOT)
    proj = conn.execute("SELECT merged_video_relpath, updated_at FROM projects WHERE id = ?", (int(project_id),)).fetchone()
    if proj is None:
        return {"sig": "", "scenes": [], "merged_at": 0.0}
    rows = conn.execute(
        "SELECT id, scene_order, status, first_frame_relpath, end_frame_relpath, video_clip_relpath, updated_at FROM scenes WHERE project_id = ? ORDER BY scene_order, id",
        (int(project_id),),
    ).fetchall()
    scenes = []
    for r in rows:
        scenes.append({
            "order": int(r["scene_order"]),
            "status": r["status"] or "",
            "image_at": _mtime(root / r["first_frame_relpath"]) if r["first_frame_relpath"] else 0.0,
            "end_at": _mtime(root / r["end_frame_relpath"]) if r["end_frame_relpath"] else 0.0,
            "video_at": _mtime(root / r["video_clip_relpath"]) if r["video_clip_relpath"] else 0.0,
            "updated_at": float(r["updated_at"] or 0.0),
        })
    merged_rel = (proj["merged_video_relpath"] or "").strip()
    merged_at = _mtime(root / merged_rel) if merged_rel else 0.0
    m1080 = _mtime(core_db.MEDIA_STORAGE_DIR / f"proj_{int(project_id)}" / "merged_master_1080p.mp4")
    payload = json.dumps([scenes, merged_at, m1080, float(proj["updated_at"] or 0.0)], sort_keys=True)
    return {"sig": hashlib.md5(payload.encode("utf-8")).hexdigest(), "scenes": scenes, "merged_at": merged_at}


class LiveAssembler:
    """Re-assemble a project's master video in a background thread. `request()` returns at once; requests that arrive while
    an assembly runs are folded into ONE more run. `wait()` blocks until nothing is pending (call it before the final,
    reported assembly so the two never write the same files at the same time)."""

    def __init__(self, project_id: int, assemble) -> None:
        self.project_id, self._assemble = int(project_id), assemble
        self._lock = threading.Lock()
        self._pending = False
        self._thread: Optional[threading.Thread] = None

    def request(self) -> None:
        with self._lock:
            self._pending = True
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name=f"assemble-{self.project_id}", daemon=True)
                self._thread.start()

    def _run(self) -> None:
        while True:
            with self._lock:
                if not self._pending:
                    return
                self._pending = False
            try:
                self._assemble(self.project_id)
            except Exception:  # a failed live preview must never break rendering; the final assembly reports problems
                pass

    def wait(self, timeout: Optional[float] = None) -> None:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)


_ASSEMBLERS: Dict[int, LiveAssembler] = {}
_ASSEMBLERS_LOCK = threading.Lock()


def assembler_for(project_id: int, assemble) -> LiveAssembler:
    """One assembler per project, shared by every worker thread (account shards) that renders it."""
    with _ASSEMBLERS_LOCK:
        a = _ASSEMBLERS.get(int(project_id))
        if a is None:
            a = _ASSEMBLERS[int(project_id)] = LiveAssembler(project_id, assemble)
        a._assemble = assemble
        return a
