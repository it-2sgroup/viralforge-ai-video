"""Campaign -> video hierarchy for the Web Studio.

Data model: a `campaigns` row groups the final videos of one campaign; every `projects` row is ONE final video (it owns
the scenes, the media folder and `merged_video_relpath`). Because a video is still a `projects` row, the render /
assemble / voice workers and the `vf` CLI keep working unchanged. This module only holds the read-side aggregation
(progress of every pipeline stage), the "which video is running right now" registry and video duplication.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Dict, List, Optional

from vforge.core import database as core_db
from vforge.core import research as research_core
from vforge.flow import campaign_project

# --- Which pipeline stages are running right now, per video (in memory: the render workers run in this process) ---
_ACTIVE: Dict[int, List[str]] = {}
_ACTIVE_LOCK = threading.Lock()

# stage key -> stage keys it covers on the pipeline strip
_STAGE_COVERS = {"images": {"images"}, "videos": {"videos"}, "both": {"images", "videos"}, "voice": {"voice"}, "merge": {"merge"}}

# weight of every stage in the overall progress of one video
_STAGE_WEIGHT = {"research": 0.06, "script": 0.08, "images": 0.15, "videos": 0.38, "voice": 0.10, "merge": 0.23}
_STAGE_LABEL = {"research": "Nghiên cứu", "script": "Kịch bản", "images": "Ảnh", "videos": "Video", "voice": "Giọng", "merge": "Ghép"}


def run_tracked(project_id: int, stage: str, fn: Callable, *args, **kwargs):
    """Run `fn` while marking `stage` as running for `project_id` (always cleared, even when `fn` raises)."""
    with _ACTIVE_LOCK:
        _ACTIVE.setdefault(project_id, []).append(stage)
    try:
        return fn(*args, **kwargs)
    finally:
        with _ACTIVE_LOCK:
            stages = _ACTIVE.get(project_id, [])
            if stage in stages:
                stages.remove(stage)
            if not stages:
                _ACTIVE.pop(project_id, None)


def active_stages(project_id: int) -> set:
    with _ACTIVE_LOCK:
        names = list(_ACTIVE.get(project_id, []))
    covered: set = set()
    for name in names:
        covered |= _STAGE_COVERS.get(name, {name})
    return covered


def active_project_ids() -> set:
    with _ACTIVE_LOCK:
        return {pid for pid, stages in _ACTIVE.items() if stages}


# --- helpers ---
def _media_url(rel: str, with_mtime: bool = True) -> Optional[str]:
    if not rel:
        return None
    path = core_db.PROJECT_ROOT / rel
    if not path.is_file():
        return None
    return f"/media/{rel}?t={int(path.stat().st_mtime)}" if with_mtime else f"/media/{rel}"


def _has_voice(project_id: int) -> bool:
    voice_dir = core_db.MEDIA_STORAGE_DIR / f"proj_{project_id}" / "elevenlabs_voices"
    try:
        return voice_dir.is_dir() and any(p.is_file() for p in voice_dir.iterdir())
    except OSError:
        return False


def _mtime(rel: str) -> Optional[float]:
    """Modification time of a media file under the project root (None when the file is missing)."""
    if not rel:
        return None
    try:
        path = core_db.PROJECT_ROOT / rel
        return path.stat().st_mtime if path.is_file() else None
    except OSError:
        return None


def _voice_mtimes(project_id: int) -> List[float]:
    voice_dir = core_db.MEDIA_STORAGE_DIR / f"proj_{project_id}" / "elevenlabs_voices"
    try:
        return [p.stat().st_mtime for p in voice_dir.iterdir() if p.is_file()] if voice_dir.is_dir() else []
    except OSError:
        return []


def _timed(stage: dict, times: List[float]) -> dict:
    """Attach when a stage started producing output (first file), when its last output landed and how long that took.

    `finished_at` is only set once the stage is complete, `last_at` is the newest output either way."""
    times = [float(t) for t in times if t]
    stage["started_at"] = min(times) if times else None
    stage["last_at"] = max(times) if times else None
    stage["finished_at"] = stage["last_at"] if stage["state"] == "done" and times else None
    stage["span_sec"] = round(stage["last_at"] - stage["started_at"], 1) if len(times) > 1 else 0.0
    return stage


def _stage(key: str, done: int, total: int, running: bool = False, state: Optional[str] = None) -> dict:
    if state:
        pass
    elif running:
        state = "running"
    elif total > 0 and done >= total:
        state = "done"
    elif done > 0:
        state = "partial"
    else:
        state = "pending"
    return {"key": key, "label": _STAGE_LABEL[key], "done": done, "total": total, "state": state}


def _overall(stages: List[dict]) -> int:
    score = 0.0
    for st in stages:
        ratio = 1.0 if st["state"] == "skipped" else ((st["done"] / st["total"]) if st["total"] else 0.0)
        if st.get("draft"):
            ratio = 0.0  # a master built from only some of the clips does not count as the finished merge
        score += _STAGE_WEIGHT[st["key"]] * min(1.0, ratio)
    return int(round(score * 100))


def research_summary(conn, project: dict, scene_count: int) -> dict:
    """Research phase of one video: effective step statuses (reported or inferred from the files), phase, current step."""
    slug = project.get("slug") or ""
    found = research_core.artifacts(core_db.PROJECT_ROOT, slug, scene_count)
    steps = research_core.steps_for_project(conn, int(project["id"]), found)
    reported = bool(conn.execute("SELECT 1 FROM research_steps WHERE project_id = ? LIMIT 1", (int(project["id"]),)).fetchone())
    tracked = bool(slug) or reported  # videos made only in the Web Studio never had a research phase
    phase = research_core.phase(steps) if tracked else "ready"
    cur = research_core.current_step(steps) if phase != "ready" else None
    return {
        "tracked": tracked,
        "steps": steps,
        "phase": phase,
        "current": {"key": cur["key"], "label": cur["label"], "status": cur["status"], "note": cur["note"]} if cur and tracked else None,
        "running": any(s["status"] == "running" for s in steps),
    }


def _research_stage(key: str, step_keys, rs: dict) -> dict:
    if not rs["tracked"]:
        # made in the Web Studio: no research phase; the script is simply its scenes
        scenes_ready = next((s for s in rs["steps"] if s["key"] == "plan"), {}).get("status") == "done"
        if key == "research":
            return _timed(_stage(key, 0, 0, state="skipped"), [])
        return _timed(_stage(key, 2 if scenes_ready else 0, 2), [])
    by = {s["key"]: s for s in rs["steps"]}
    chosen = [by[k] for k in step_keys]
    done = sum(1 for s in chosen if s["status"] in ("done", "skipped"))
    if any(s["status"] == "running" for s in chosen):
        state = "running"
    elif any(s["status"] == "error" for s in chosen):
        state = "error"
    elif any(s["status"] == "stale" for s in chosen):
        state = "stale"
    else:
        state = None
    stage = _stage(key, done, len(chosen), state=state)
    # a research step is "finished" at its last report; its start is the earliest time it was reported running
    finished = [s["updated_at"] for s in chosen if s["status"] in ("done", "skipped") and s.get("updated_at")]
    started = [s["started_at"] for s in chosen if s.get("started_at")] or [s["updated_at"] for s in chosen if s.get("updated_at")]
    stage["started_at"] = min(started) if started else None
    stage["last_at"] = max(finished + started) if (finished or started) else None
    stage["finished_at"] = max(finished) if stage["state"] == "done" and finished else None
    stage["span_sec"] = round(stage["last_at"] - stage["started_at"], 1) if stage["started_at"] and stage["last_at"] else 0.0
    return stage


def _video_status(scene_total: int, images: int, clips: int, merged: bool, running: bool, researching: bool = False) -> str:
    if running:
        return "running"
    if merged and (scene_total == 0 or clips >= scene_total):
        return "done"  # a master built from only some of the clips is a draft, not a finished video
    if researching and images == 0 and clips == 0:
        return "research"
    if scene_total == 0:
        return "empty"
    if images == 0 and clips == 0:
        return "draft"
    return "progress"


def video_pipeline(project: dict, scenes: List[dict], research: Optional[dict] = None) -> dict:
    """Pipeline of ONE video (a `projects` row): progress of every stage, checked against the files on disk."""
    pid = int(project["id"])
    rs = research or {"tracked": False, "steps": [], "phase": "ready", "current": None, "running": False}
    total = len(scenes)
    image_times = [_mtime(s.get("first_frame_relpath") or "") for s in scenes]
    clip_times = [_mtime(s.get("video_clip_relpath") or "") for s in scenes]
    images = sum(1 for t in image_times if t)
    clips = sum(1 for t in clip_times if t)
    merged_url = _media_url(project.get("merged_video_relpath") or "")
    merged_at = _mtime(project.get("merged_video_relpath") or "")
    voice_times = _voice_mtimes(pid)
    running = active_stages(pid)
    merge_stage = _timed(_stage("merge", 1 if merged_url else 0, 1, "merge" in running), [merged_at] if merged_at else [])
    if merged_url and total and clips < total and merge_stage["state"] == "done":
        merge_stage["state"], merge_stage["finished_at"], merge_stage["draft"] = "partial", None, True  # master from a partial set of clips
    stages = [
        _research_stage("research", research_core.RESEARCH_STAGE_STEPS, rs),
        _research_stage("script", research_core.SCRIPT_STAGE_STEPS, rs),
        _timed(_stage("images", images, total, "images" in running), image_times),
        _timed(_stage("videos", clips, total, "videos" in running), clip_times),
        _timed(_stage("voice", 1 if voice_times else 0, 1, "voice" in running), voice_times),
        merge_stage,
    ]
    starts = [s["started_at"] for s in stages if s.get("started_at")]
    timing = {
        "created_at": project.get("created_at") or None,
        "first_at": min(starts) if starts else None,
        "finished_at": merge_stage["finished_at"],
        "last_at": max([s["last_at"] for s in stages if s.get("last_at")] or [0]) or None,
    }
    thumb = next((_media_url(s["first_frame_relpath"]) for s in scenes if _media_url(s.get("first_frame_relpath") or "", False)), None)
    return {
        "id": pid,
        "campaign_id": project.get("campaign_id"),
        "title": project.get("title") or f"Video #{pid}",
        "aspect_ratio": project.get("aspect_ratio") or "9:16",
        "video_genre": project.get("video_genre") or "",
        "target_duration": project.get("target_duration") or 0,
        "scene_total": total,
        "stages": stages,
        "timing": timing,
        "progress_pct": _overall(stages),
        "status": _video_status(total, images, clips, bool(merged_url), bool(running) or rs["running"], rs["tracked"] and rs["phase"] != "ready"),
        "running_stages": sorted(running | ({"research"} if rs["running"] else set())),
        "research": {"tracked": rs["tracked"], "phase": rs["phase"], "current": rs["current"]},
        "slug": project.get("slug") or "",
        "thumb_url": thumb,
        "merged_video_url": merged_url,
        "updated_at": project.get("updated_at") or 0,
        "author_name": project.get("author_name") or "",
    }


def _campaign_row_to_dict(row) -> dict:
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "title": row["title"],
        "slug": row["slug"],
        "topic_or_product": row["topic_or_product"],
        "notes": row["notes"],
        "author_name": row["author_name"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_campaigns(conn, scope: str = "all", user_id: Optional[int] = None) -> List[dict]:
    """Campaign cards for the overview page. Counts come from the DB (cheap); only thumbnails touch the disk."""
    where, params = ("WHERE c.user_id = ?", (user_id,)) if scope == "mine" and user_id else ("", ())
    campaigns = conn.execute(
        f"""SELECT c.*, u.display_name AS author_name FROM campaigns c JOIN users u ON u.id = c.user_id
            {where} ORDER BY c.updated_at DESC""",
        params,
    ).fetchall()
    videos = conn.execute(
        """SELECT p.id, p.campaign_id, p.merged_video_relpath, p.updated_at, p.slug,
                  (SELECT COUNT(*) FROM scenes s WHERE s.project_id = p.id) AS scene_total,
                  (SELECT COUNT(*) FROM scenes s WHERE s.project_id = p.id AND s.first_frame_relpath != '') AS images,
                  (SELECT COUNT(*) FROM scenes s WHERE s.project_id = p.id AND s.video_clip_relpath != '') AS clips,
                  (SELECT s.first_frame_relpath FROM scenes s WHERE s.project_id = p.id AND s.first_frame_relpath != ''
                   ORDER BY s.scene_order LIMIT 1) AS thumb_rel
           FROM projects p"""
    ).fetchall()
    by_campaign: Dict[int, List] = {}
    for v in videos:
        by_campaign.setdefault(v["campaign_id"], []).append(v)

    running_ids = active_project_ids() | research_core.running_project_ids(conn)
    out: List[dict] = []
    for c in campaigns:
        vids = by_campaign.get(c["id"], [])
        def _is_done(v) -> bool:
            return bool(v["merged_video_relpath"]) and (v["scene_total"] == 0 or v["clips"] >= v["scene_total"])

        done = sum(1 for v in vids if _is_done(v))
        running = sum(1 for v in vids if v["id"] in running_ids)
        researching = sum(1 for v in vids if v["slug"] and v["scene_total"] == 0 and not v["merged_video_relpath"])
        scene_total = sum(v["scene_total"] for v in vids)
        clips = sum(v["clips"] for v in vids)
        progress = int(round(100 * done / len(vids))) if vids else 0
        if vids and progress < 100:  # blend in clip progress so a campaign with no master yet is not stuck at 0%
            clip_ratio = clips / scene_total if scene_total else 0.0
            progress = max(progress, int(round(100 * (done + (len(vids) - done) * clip_ratio * 0.7) / len(vids))))
        thumbs = [t for t in (_media_url(v["thumb_rel"] or "") for v in vids) if t][:3]
        d = _campaign_row_to_dict(c)
        d.update(
            {
                "video_ids": [v["id"] for v in vids],
                "video_count": len(vids),
                "videos_done": done,
                "videos_running": running,
                "videos_researching": researching,
                "scene_total": scene_total,
                "clips_done": clips,
                "progress_pct": min(100, progress),
                "thumb_urls": thumbs,
                "status": "running" if running else ("done" if vids and done == len(vids) else ("empty" if not vids else "progress")),
                "last_activity": max([c["updated_at"]] + [v["updated_at"] for v in vids]),
            }
        )
        out.append(d)
    out.sort(key=lambda d: d["last_activity"], reverse=True)
    return out


def get_campaign(conn, campaign_id: int) -> Optional[dict]:
    """One campaign with the full pipeline of each of its videos."""
    c = conn.execute(
        "SELECT c.*, u.display_name AS author_name FROM campaigns c JOIN users u ON u.id = c.user_id WHERE c.id = ?",
        (campaign_id,),
    ).fetchone()
    if not c:
        return None
    projects = conn.execute(
        """SELECT p.*, u.display_name AS author_name FROM projects p JOIN users u ON u.id = p.user_id
           WHERE p.campaign_id = ? ORDER BY p.created_at ASC, p.id ASC""",
        (campaign_id,),
    ).fetchall()
    videos = []
    for p in projects:
        scenes = [dict(s) for s in conn.execute(
            "SELECT id, first_frame_relpath, video_clip_relpath FROM scenes WHERE project_id = ? ORDER BY scene_order, id",
            (p["id"],),
        ).fetchall()]
        videos.append(video_pipeline(dict(p), scenes, research_summary(conn, dict(p), len(scenes))))
    d = _campaign_row_to_dict(c)
    d["videos"] = videos
    d["flow_projects"] = campaign_project.list_for_campaign(conn, int(c["id"]))  # the campaign's own Google Flow project(s)
    d["video_count"] = len(videos)
    d["videos_done"] = sum(1 for v in videos if v["status"] == "done")
    d["videos_running"] = sum(1 for v in videos if v["status"] == "running")
    d["progress_pct"] = int(round(sum(v["progress_pct"] for v in videos) / len(videos))) if videos else 0
    return d


def duplicate_video(conn, project_id: int, user_id: int, title: str = "") -> Optional[int]:
    """Copy a video (settings + every scene's text/prompts/references) into the same campaign, without any media."""
    src = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not src:
        return None
    now = time.time()
    new_title = (title or "").strip() or f"{src['title']} (bản sao)"
    cur = conn.execute(
        """INSERT INTO projects
           (user_id, campaign_id, title, video_genre, aspect_ratio, target_duration, topic_or_product, style_bible_json,
            reference_assets_json, merged_video_relpath, speed_multiplier, ref_video_url, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?)""",
        (
            user_id, src["campaign_id"], new_title, src["video_genre"], src["aspect_ratio"], src["target_duration"],
            src["topic_or_product"], src["style_bible_json"], src["reference_assets_json"], src["speed_multiplier"],
            src["ref_video_url"], now, now,
        ),
    )
    new_id = cur.lastrowid
    for s in conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order, id", (project_id,)).fetchall():
        s_dict = dict(s)
        start_rel = s_dict.get("start_frame_relpath") or ""
        end_rel = s_dict.get("end_frame_relpath") or ""
        if start_rel.startswith("studio_storage/"):
            start_rel = ""
        if end_rel.startswith("studio_storage/"):
            end_rel = ""
        conn.execute(
            """INSERT INTO scenes
               (project_id, scene_order, phase_label, duration_sec, framing, camera_move, transition_type, description_vi,
                voiceover_vi, on_screen_text, image_prompt, video_prompt, ref_image_relpath, ref_keyframe_relpath,
                first_frame_relpath, video_clip_relpath, status, image_model, video_model, video_input_mode,
                start_frame_relpath, end_frame_relpath, end_image_prompt, key_scene, key_reason, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', 'draft', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                new_id, s["scene_order"], s["phase_label"], s["duration_sec"], s["framing"], s["camera_move"],
                s["transition_type"], s["description_vi"], s["voiceover_vi"], s["on_screen_text"], s["image_prompt"],
                s["video_prompt"], s["ref_image_relpath"], s["ref_keyframe_relpath"],
                s_dict.get("image_model") or "", s["video_model"], s_dict.get("video_input_mode") or "",
                start_rel, end_rel, s_dict.get("end_image_prompt") or "",
                s["key_scene"], s["key_reason"], now,
            ),
        )
    conn.execute("UPDATE campaigns SET updated_at = ? WHERE id = ?", (now, src["campaign_id"]))
    return new_id
