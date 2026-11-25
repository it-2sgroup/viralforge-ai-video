"""Read-side of the research phase for the Web Studio: what the agent wrote on disk (brief, sources, sample-video
analysis, keyframes, plan with every prompt) turned into plain JSON for the screen. Never raises on bad files: a file
that cannot be parsed is reported as such so the person sees it instead of an empty panel."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from vforge.core import research as research_core
from vforge.research import evidence, playbook

MAX_TEXT = 20000
LOCK_RE = re.compile(r"^\s*(\[CONSISTENCY LOCK:.*?\])\s*", re.DOTALL)


def _rel_url(root: Path, path: Path) -> Optional[str]:
    try:
        rel = path.resolve().relative_to(Path(root).resolve())
    except (ValueError, OSError):
        return None
    return f"/media/{rel.as_posix()}?t={int(path.stat().st_mtime)}" if path.is_file() else None


def _media_from_rel(root: Path, rel: str) -> Optional[str]:
    rel = (rel or "").strip()
    if not rel or ".." in rel.replace("\\", "/").split("/"):
        return None
    return _rel_url(root, Path(root) / rel)


def _read_json(path: Path) -> tuple:
    """(data, error): `data` is None when the file is missing or invalid."""
    if not path.is_file():
        return None, None
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace")), None
    except Exception as exc:
        return None, f"File không phải JSON hợp lệ: {exc}"


def _clip(text: Any) -> str:
    s = str(text or "")
    return s if len(s) <= MAX_TEXT else s[:MAX_TEXT] + "\n… (đã cắt bớt)"


def _as_list(value: Any) -> List[str]:
    if isinstance(value, list):
        return [str(x) for x in value if str(x).strip()]
    return [str(value)] if value else []


def read_brief(root: Path, pdir: Path) -> dict:
    path = pdir / "01_research" / "brief.json"
    state = research_core.brief_state(path)
    data, error = _read_json(path)
    out: Dict[str, Any] = {"state": state, "error": error, "mtime": int(path.stat().st_mtime) if path.is_file() else 0}
    if not isinstance(data, dict):
        return out
    anchors = data.get("visual_anchors") if isinstance(data.get("visual_anchors"), dict) else {}
    known = {"product_name_vi", "category", "mode", "usps", "pain_points", "visual_triggers", "visual_anchors", "reference_images",
             "sheet_only_refs", "packaging_ref_images"}
    out.update(
        {
            "product_name_vi": str(data.get("product_name_vi") or ""),
            "category": str(data.get("category") or ""),
            "mode": str(data.get("mode") or ""),
            "usps": _as_list(data.get("usps")),
            "pain_points": _as_list(data.get("pain_points")),
            "visual_triggers": _as_list(data.get("visual_triggers")),
            "visual_anchors": {k: str(v) for k, v in anchors.items()},
            "reference_images": [
                {"path": p, "url": _media_from_rel(root, p)} for p in _as_list(data.get("reference_images"))
            ],
            "packaging_ref_images": _as_list(data.get("packaging_ref_images")),
            "extra": {k: (v if isinstance(v, (str, int, float, bool)) else json.dumps(v, ensure_ascii=False)) for k, v in data.items() if k not in known},
        }
    )
    return out


def read_niche(pdir: Path) -> Optional[dict]:
    """Output of `vf research-niche --out projects/<slug>/01_research` (search links per platform + suggested structures)."""
    for path in sorted((pdir / "01_research").glob("*viral_content_brief.json")):
        data, error = _read_json(path)
        if isinstance(data, dict):
            hubs = data.get("multi_platform_search_urls") if isinstance(data.get("multi_platform_search_urls"), dict) else {}
            return {
                "idea": str(data.get("idea") or ""),
                "search_links": {k: _as_list(v) for k, v in hubs.items()},
                "structures": [s for s in (data.get("recommended_structures") or data.get("recommended_viral_structures") or []) if isinstance(s, dict)],
            }
    return None


def read_sources(root: Path, pdir: Path) -> List[dict]:
    path = pdir / "01_research" / "sources.jsonl"
    if not path.is_file():
        return []
    out: List[dict] = []
    for i, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            out.append({"index": i, "title": f"Dòng {i} không phải JSON", "note": line[:300], "fields": {}})
            continue
        if not isinstance(e, dict):
            continue
        urls = _as_list(e.get("urls")) or _as_list(e.get("url"))
        title = e.get("title") or e.get("name") or e.get("author") or (urls[0] if urls else f"Nguồn {i}")
        note = e.get("note") or e.get("notes") or e.get("summary") or e.get("insight") or ""
        shown = {"title", "name", "author", "url", "urls", "note", "notes", "summary", "insight", "platform", "added_at", "transcript", "kind", "hook", "structure",
                 "emotion", "why_viral", "takeaway", "relevance", "metrics", "quotes", "lang"}
        metrics = e.get("metrics") if isinstance(e.get("metrics"), dict) else {}
        out.append(
            {
                "index": i,
                "kind": str(e.get("kind") or ""),
                "hook": str(e.get("hook") or ""),
                "structure": str(e.get("structure") or ""),
                "emotion": str(e.get("emotion") or ""),
                "why_viral": str(e.get("why_viral") or ""),
                "takeaway": str(e.get("takeaway") or ""),
                "relevance": int(e.get("relevance") or 0) if str(e.get("relevance") or "0").isdigit() else 0,
                "metrics": {k: v for k, v in metrics.items() if isinstance(v, (int, float))},
                "quotes": [str(q) for q in (e.get("quotes") or []) if str(q).strip()],
                "teardown": bool(str(e.get("hook") or "").strip() and (str(e.get("structure") or "").strip() or str(e.get("why_viral") or "").strip())),
                "title": str(title),
                "platform": str(e.get("platform") or evidence.platform_of(e)),
                "urls": urls,
                "author": str(e.get("author") or ""),
                "added_at": str(e.get("added_at") or ""),
                "note": _clip(note),
                "transcript": _clip(e.get("transcript")) if e.get("transcript") else "",
                "fields": {k: (v if isinstance(v, (str, int, float, bool)) else json.dumps(v, ensure_ascii=False)) for k, v in e.items() if k not in shown},
            }
        )
    return out


def read_analysis(root: Path, pdir: Path) -> Optional[dict]:
    refs = pdir / "01_research" / "refs"
    data, error = _read_json(refs / "01_video_keyframe_analysis.json")
    if not isinstance(data, dict):
        return {"error": error} if error else None
    shots = []
    for s in data.get("scenes_anatomy") or []:
        if not isinstance(s, dict):
            continue
        order = int(s.get("scene_order") or len(shots) + 1)
        kf = refs / "keyframes" / f"keyframe_{order:02d}.jpg"
        shots.append(
            {
                "order": order,
                "role": str(s.get("narrative_role") or ""),
                "start": s.get("source_start_sec"),
                "end": s.get("source_end_sec"),
                "duration": s.get("recommended_ai_duration_sec"),
                "framing": str(s.get("framing_scale") or ""),
                "camera": str(s.get("svk_camera") or ""),
                "spoken": str(s.get("spoken_text_original") or ""),
                "observation": str(s.get("visual_observation") or ""),
                "keyframe_url": _rel_url(root, kf),
            }
        )
    return {
        "title": str(data.get("title") or ""),
        "author": str(data.get("author") or ""),
        "duration": data.get("source_duration_sec"),
        "transcript": _clip(data.get("full_transcript_original")),
        "shots": shots,
        "error": None,
    }


def read_keyframes(root: Path, pdir: Path) -> dict:
    kf_dir = pdir / "01_research" / "refs" / "keyframes"
    frames = [{"name": p.name, "url": _rel_url(root, p)} for p in sorted(kf_dir.glob("keyframe_*.jpg"))] if kf_dir.is_dir() else []
    return {"frames": frames, "contact_sheet": _rel_url(root, kf_dir / "keyframes_contact_sheet.jpg") if kf_dir.is_dir() else None}


def _split_lock(prompt: str) -> tuple:
    m = LOCK_RE.match(prompt or "")
    return (m.group(1), (prompt or "")[m.end():].strip()) if m else ("", (prompt or "").strip())


def _plan_scene(root: Path, sc: dict, idx: int, media: Optional[dict] = None) -> dict:
    img_lock, img_body = _split_lock(str(sc.get("image_prompt") or ""))
    vid_lock, vid_body = _split_lock(str(sc.get("video_prompt") or ""))
    refs = [p.strip() for p in str(sc.get("ref_image_relpath") or "").split("|") if p.strip()]
    scene = {
        "order": int(sc.get("scene_order") or idx),
        "phase": str(sc.get("phase_label") or ""),
        "duration": sc.get("duration_sec"),
        "framing": str(sc.get("framing") or ""),
        "camera": str(sc.get("camera_move") or ""),
        "transition": str(sc.get("transition_type") or ""),
        "description": str(sc.get("description_vi") or ""),
        "voiceover": str(sc.get("voiceover_vi") or ""),
        "on_screen_text": str(sc.get("on_screen_text") or ""),
        "image_prompt": img_body,
        "image_prompt_full": str(sc.get("image_prompt") or ""),
        "video_prompt": vid_body,
        "video_prompt_full": str(sc.get("video_prompt") or ""),
        "lock": img_lock or vid_lock,
        "refs": [{"path": p, "url": _media_from_rel(root, p)} for p in refs],
        "keyframe_url": _media_from_rel(root, str(sc.get("ref_keyframe_relpath") or "")),
    }
    if media:
        scene.update(media)
    return scene


def read_plan(root: Path, pdir: Optional[Path], db_scenes: List[dict]) -> Optional[dict]:
    """The plan the agent wrote (`02_plan/plan.json`), or the scenes already in the Studio DB when there is no file."""
    data, error = (None, None)
    if pdir is not None:
        data, error = _read_json(pdir / "02_plan" / "plan.json")
    db_media = {int(s["scene_order"]): s for s in db_scenes}
    scenes: List[dict] = []
    meta: Dict[str, Any] = {}
    source = ""
    if isinstance(data, dict) and isinstance(data.get("scenes"), list):
        source = "file"
        meta = {k: data.get(k) for k in ("title", "video_genre", "aspect_ratio", "speed_multiplier", "topic_or_product")}
        for i, sc in enumerate(data["scenes"], 1):
            if isinstance(sc, dict):
                order = int(sc.get("scene_order") or i)
                row = db_media.get(order)
                media = None
                if row:
                    media = {
                        "image_done": bool(row.get("first_frame_relpath")),
                        "video_done": bool(row.get("video_clip_relpath")),
                    }
                scenes.append(_plan_scene(root, sc, i, media))
    elif db_scenes:
        source = "studio"
        for i, row in enumerate(db_scenes, 1):
            scenes.append(_plan_scene(root, row, i, {"image_done": bool(row.get("first_frame_relpath")), "video_done": bool(row.get("video_clip_relpath"))}))
    else:
        return {"error": error, "scenes": [], "source": "", "meta": {}, "lock": "", "total_duration": 0} if error else None
    lock = next((s["lock"] for s in scenes if s["lock"]), "")
    total = round(sum(float(s["duration"] or 0) for s in scenes), 2)
    return {"source": source, "synced": bool(db_scenes), "meta": meta, "lock": lock, "scenes": scenes, "total_duration": total, "error": error}


def _item(x: Any) -> dict:
    """One insight entry (a plain string or an object) as {text, extra...} for the screen."""
    if isinstance(x, dict):
        text = str(x.get("text") or x.get("name") or x.get("phrase") or "")
        extra = {k: (v if isinstance(v, (str, int, float, bool)) else json.dumps(v, ensure_ascii=False)) for k, v in x.items() if k not in ("text", "name", "phrase") and v not in ("", None, [])}
        return {"text": text, "extra": extra}
    return {"text": str(x), "extra": {}}


def read_insights(pdir: Path) -> Optional[dict]:
    ins = evidence.read_insights(pdir)
    if not ins["exists"] and not ins["error"]:
        return None
    out: Dict[str, Any] = {"error": ins["error"]}
    for key in ("segments", "pains", "desires", "objections", "phrases", "competitors", "saturated_angles", "whitespace"):
        out[key] = [_item(x) for x in ins[key]]
    return out


def read_concepts(pdir: Path) -> Optional[dict]:
    con = evidence.read_concepts(pdir)
    if not con["exists"] and not con["error"]:
        return None
    labels = playbook.CONCEPT_SCORES
    return {"error": con["error"], "selected": con["selected"], "rationale": con["rationale"], "score_labels": labels,
            "candidates": sorted(con["candidates"], key=lambda c: (c["id"] != con["selected"], -c["total"]))}


def read_strategy(pdir: Path, started_at: Optional[float]) -> dict:
    plan = evidence.load_plan(pdir)
    report = evidence.analyze(pdir, started_at=(plan or {}).get("created_ts") or started_at)
    return {"plan": plan, "report": report, "hook_patterns": playbook.HOOK_PATTERNS}


def build(root: Path, project: dict, db_scenes: List[dict], started_at: Optional[float] = None) -> dict:
    """Everything the research screen shows for one video, read from `<root>/projects/<slug>/` (+ DB scenes)."""
    pdir = research_core.project_dir(root, project.get("slug") or "")
    if pdir is not None and not pdir.is_dir():
        pdir = None
    content: Dict[str, Any] = {"has_folder": pdir is not None}
    if pdir is not None:
        content["brief"] = read_brief(root, pdir)
        content["niche"] = read_niche(pdir)
        content["sources"] = read_sources(root, pdir)
        content["analysis"] = read_analysis(root, pdir)
        content["keyframes"] = read_keyframes(root, pdir)
        content["insights"] = read_insights(pdir)
        content["concepts"] = read_concepts(pdir)
        content["strategy"] = read_strategy(pdir, started_at)
    else:
        content.update({"brief": None, "niche": None, "sources": [], "analysis": None, "keyframes": {"frames": [], "contact_sheet": None},
                        "insights": None, "concepts": None, "strategy": None})
    content["plan"] = read_plan(root, pdir, db_scenes)
    return content
