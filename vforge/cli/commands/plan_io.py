"""Plan <-> database (`plan`), prompt sanitising."""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

from vforge.config import defaults
from vforge.cli import common as C
from vforge.core import campaigns as campaign_helpers


VEO_UNSAFE_WORD_MAP = {
    r"\bstroke\b": "pass",
    r"\bstrokes\b": "passes",
}


def sanitize_veo_prompt(prompt: str) -> str:
    out = (prompt or "").strip()
    for pat, repl in VEO_UNSAFE_WORD_MAP.items():
        out = re.sub(pat, repl, out, flags=re.IGNORECASE)
    return out


def export_project_to_plan_json(project_id: int, out_json_path: Path) -> dict:
    conn = C.get_db()
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not proj:
        conn.close()
        raise ValueError(f"Không tìm thấy project_id={project_id} trong flow_studio.db")
    scenes = conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order ASC", (project_id,)).fetchall()
    conn.close()

    p_dict = dict(proj)
    plan = {
        "project_id": p_dict["id"],
        "title": p_dict["title"],
        "video_genre": p_dict["video_genre"],
        "aspect_ratio": p_dict["aspect_ratio"],
        "target_duration": p_dict["target_duration"],
        "speed_multiplier": defaults.speed(p_dict.get("speed_multiplier")),
        "topic_or_product": p_dict["topic_or_product"],
        "ref_video_url": p_dict.get("ref_video_url", ""),
        "locked_models": defaults.locked_models(),
        "style_bible": json.loads(p_dict.get("style_bible_json") or "{}"),
        "reference_assets": json.loads(p_dict.get("reference_assets_json") or "[]"),
        "scenes": [],
    }
    from vforge.flow import image_models, video_models

    for idx, sc in enumerate(scenes):
        s_dict = dict(sc)
        plan["scenes"].append({
            "scene_id": s_dict["id"],
            "scene_order": s_dict["scene_order"],
            "phase_label": s_dict["phase_label"],
            "duration_sec": defaults.clamp_scene_duration(s_dict["duration_sec"]),
            "framing": s_dict["framing"],
            "camera_move": s_dict["camera_move"],
            "transition_type": s_dict["transition_type"],
            "description_vi": s_dict["description_vi"],
            "voiceover_vi": C._ensure_expressive_tags(s_dict["voiceover_vi"], idx),
            "on_screen_text": s_dict["on_screen_text"],
            "ref_image_relpath": s_dict["ref_image_relpath"],
            "ref_keyframe_relpath": s_dict.get("ref_keyframe_relpath", ""),
            "image_prompt": sanitize_veo_prompt(s_dict["image_prompt"]),
            "video_prompt": sanitize_veo_prompt(s_dict["video_prompt"]),
            "end_image_prompt": sanitize_veo_prompt(s_dict.get("end_image_prompt", "")),
            "start_frame_relpath": s_dict.get("start_frame_relpath", ""),
            "end_frame_relpath": s_dict.get("end_frame_relpath", ""),
            "key_scene": bool(s_dict.get("key_scene")),
            "key_reason": s_dict.get("key_reason", ""),
            "image_model": image_models.normalize(s_dict.get("image_model")),
            "video_model": video_models.normalize(s_dict.get("video_model")),
            "video_input_mode": video_models.normalize_input_mode(s_dict.get("video_input_mode")),
        })

    out_json_path.parent.mkdir(parents=True, exist_ok=True)
    out_json_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan


def _sync_model_fields(cur, pid: int, sc_order: int, sc: dict) -> None:
    """Model / input-mode / frame-slot fields of a plan scene -> DB. Only the keys the plan actually has are written,
    so a re-sync of a plan that never mentions them keeps what was chosen in the Web Studio."""
    from vforge.flow import image_models, video_models

    sets, vals = [], []
    if "video_model" in sc:
        norm_v = video_models.normalize(sc.get("video_model"))
        sets.append("video_model = ?")
        vals.append("" if norm_v == video_models.AUTO else norm_v)
    if "image_model" in sc:
        norm_i = image_models.normalize(sc.get("image_model"))
        sets.append("image_model = ?")
        vals.append("" if norm_i == image_models.AUTO else norm_i)
    if "video_input_mode" in sc:
        norm_m = video_models.normalize_input_mode(sc.get("video_input_mode"))
        sets.append("video_input_mode = ?")
        vals.append("" if norm_m == video_models.MODE_AUTO else norm_m)
    if "key_scene" in sc:
        sets.append("key_scene = ?")
        vals.append(1 if sc.get("key_scene") else 0)
    if "key_reason" in sc:
        sets.append("key_reason = ?")
        vals.append(str(sc.get("key_reason") or ""))
    if "start_frame_relpath" in sc:
        sets.append("start_frame_relpath = ?")
        vals.append(str(sc.get("start_frame_relpath") or "").strip())
    if "end_frame_relpath" in sc:
        sets.append("end_frame_relpath = ?")
        vals.append(str(sc.get("end_frame_relpath") or "").strip())
    if "end_image_prompt" in sc:
        sets.append("end_image_prompt = ?")
        vals.append(sanitize_veo_prompt(str(sc.get("end_image_prompt") or "")))
    if sets:
        cur.execute(f"UPDATE scenes SET {', '.join(sets)} WHERE project_id = ? AND scene_order = ?", (*vals, pid, sc_order))


def import_plan_json_to_db(plan_json_path: Path, campaign_id: int = 0) -> int:
    """Import or update a project (= one final video) and all its scenes in flow_studio.db from a project_plan.json
    file authored or edited by an AI Agent (Claude / Antigravity). `campaign_id` > 0 puts the video in that campaign
    (default: a new one-video campaign is made automatically by the DB)."""
    data = json.loads(plan_json_path.read_text(encoding="utf-8"))
    now = time.time()
    conn = C.get_db()
    cur = conn.cursor()

    pid = int(data.get("project_id") or 0)
    existing = cur.execute("SELECT id FROM projects WHERE id = ?", (pid,)).fetchone() if pid > 0 else None

    title = data.get("title") or "Dự Án Video ViralForge"
    genre = data.get("video_genre") or "viral-url-clone"
    ar = data.get("aspect_ratio") or "9:16"
    spd = defaults.speed(data.get("speed_multiplier"))
    topic = data.get("topic_or_product") or title
    ref_url = data.get("ref_video_url") or ""
    bible_json = json.dumps(data.get("style_bible") or {}, ensure_ascii=False)
    refs_json = json.dumps(data.get("reference_assets") or [], ensure_ascii=False)
    scenes_list = data.get("scenes") or []
    max_refs = int(defaults.get("max_ref_images"))
    total_dur = round(sum(defaults.clamp_scene_duration(s.get("duration_sec")) for s in scenes_list), 2)

    if existing:
        cur.execute(
            """UPDATE projects
               SET title = ?, video_genre = ?, aspect_ratio = ?, target_duration = ?,
                   speed_multiplier = ?, topic_or_product = ?, ref_video_url = ?,
                   style_bible_json = ?, reference_assets_json = ?, updated_at = ?
               WHERE id = ?""",
            (title, genre, ar, total_dur, spd, topic, ref_url, bible_json, refs_json, now, pid),
        )
        if campaign_id > 0:
            campaign_helpers.link_project(conn, pid, campaign_id)
    else:
        cur.execute(
            """INSERT INTO projects
               (user_id, campaign_id, title, video_genre, aspect_ratio, target_duration, topic_or_product,
                style_bible_json, reference_assets_json, merged_video_relpath, speed_multiplier, ref_video_url, created_at, updated_at)
               VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?)""",
            (campaign_id if campaign_id > 0 else None, title, genre, ar, total_dur, topic, bible_json, refs_json, spd, ref_url, now, now),
        )
        pid = cur.lastrowid
        if campaign_id > 0:
            conn.execute("UPDATE campaigns SET updated_at = ? WHERE id = ?", (now, campaign_id))

    # Sync scenes
    default_refs = data.get("reference_assets") or []
    default_ref_0 = default_refs[0] if default_refs else ""

    for idx, sc in enumerate(scenes_list):
        sc_order = int(sc.get("scene_order") or (idx + 1))
        sc_id = int(sc.get("scene_id") or 0)
        vo_tagged = C._ensure_expressive_tags(sc.get("voiceover_vi", ""), idx)
        img_p = sanitize_veo_prompt(sc.get("image_prompt", ""))
        vid_p = sanitize_veo_prompt(sc.get("video_prompt", ""))
        ref_list = sc.get("ref_image_relpaths")
        if isinstance(ref_list, list) and ref_list:
            ref_parts = [str(x).strip() for x in ref_list if str(x).strip()][:max_refs]
            ref_img = "|".join(ref_parts)
        else:
            raw_ref = sc.get("ref_image_relpath") or default_ref_0
            ref_parts = [p.strip() for p in str(raw_ref).split("|") if p.strip()][:max_refs]
            ref_img = "|".join(ref_parts)
        sc_dur = defaults.clamp_scene_duration(sc.get("duration_sec"))

        row_sc = cur.execute(
            "SELECT id FROM scenes WHERE project_id = ? AND scene_order = ?",
            (pid, sc_order),
        ).fetchone()

        if row_sc:
            cur.execute(
                """UPDATE scenes
                   SET phase_label = ?, duration_sec = ?, framing = ?, camera_move = ?,
                       transition_type = ?, description_vi = ?, voiceover_vi = ?, on_screen_text = ?,
                       image_prompt = ?, video_prompt = ?, ref_image_relpath = ?, ref_keyframe_relpath = ?,
                       updated_at = ?
                   WHERE id = ?""",
                (
                    sc.get("phase_label", f"SCENE-{sc_order:02d}"),
                    sc_dur,
                    sc.get("framing", "MEDIUM / POV"),
                    sc.get("camera_move", "push 1.00>1.10"),
                    sc.get("transition_type", "pushCut"),
                    sc.get("description_vi", ""),
                    vo_tagged,
                    sc.get("on_screen_text", ""),
                    img_p,
                    vid_p,
                    ref_img,
                    sc.get("ref_keyframe_relpath", ""),
                    now,
                    row_sc["id"],
                ),
            )
        else:
            cur.execute(
                """INSERT INTO scenes
                   (project_id, scene_order, phase_label, duration_sec, framing, camera_move,
                    transition_type, description_vi, voiceover_vi, on_screen_text,
                    image_prompt, video_prompt, ref_image_relpath, ref_keyframe_relpath,
                    first_frame_relpath, video_clip_relpath, status, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', 'draft', ?)""",
                (
                    pid,
                    sc_order,
                    sc.get("phase_label", f"SCENE-{sc_order:02d}"),
                    sc_dur,
                    sc.get("framing", "MEDIUM / POV"),
                    sc.get("camera_move", "push 1.00>1.10"),
                    sc.get("transition_type", "pushCut"),
                    sc.get("description_vi", ""),
                    vo_tagged,
                    sc.get("on_screen_text", ""),
                    img_p,
                    vid_p,
                    ref_img,
                    sc.get("ref_keyframe_relpath", ""),
                    now,
                ),
            )

        _sync_model_fields(cur, pid, sc_order, sc)

    campaign_helpers.backfill_slugs(conn)  # a one-video campaign made by the DB trigger gets its slug now
    conn.commit()
    conn.close()
    return pid


def cmd_plan_export(args: argparse.Namespace) -> int:
    """Write the scenes as they are now in the Studio DB (edited on the Web Studio) to projects/<slug>/02_plan/plan.from-db.json."""
    C.load_dotenv_file()
    C.init_db()
    slug = C.normalize_slug(args.slug)
    pdir = C.get_project_dir(slug)
    pid = C._ensure_synced_db_project(slug)
    if pid <= 0:
        raise C.InputError(f"Video `{slug}` chưa có cảnh trong DB (chạy `vf plan-validate {slug}` trước).")
    out_path = C.vf_paths.ensure_in_workspace(pdir / "02_plan" / "plan.from-db.json", root=C.PROJECT_ROOT)
    plan = export_project_to_plan_json(pid, out_path)
    C.emit_output({"ok": True, "command": "plan-export", "summary": f"Đã xuất {len(plan['scenes'])} cảnh từ DB.", "plan": str(out_path)}, as_json=args.json)
    return 0
