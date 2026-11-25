"""Shared helpers, constants and re-exported services for the CLI commands.

Command modules reference these as `C.<name>` (looked up when the command runs), so tests can patch a single place.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Optional

from vforge.core import campaigns as campaign_helpers, paths as vf_paths, research as research_helpers
from vforge.core.database import MEDIA_STORAGE_DIR, PROJECT_ROOT, get_db, init_db, load_dotenv_file
from vforge.flow.batch import run_batch
from vforge.flow.worker import (
    _ensure_expressive_tags,
    assemble_project_video,
    flow_browser_busy,
    get_active_flow_account_for_user,
    get_user_tracker,
    list_flow_account_ids,
    profile_dir_for,
    refresh_flow_cookie_session_once,
    run_elevenlabs_voice_worker,
    run_project_scenes_worker,
    tracker_key,
)
from vforge.research.deconstructor import KIT_ROOT, deconstruct_single_video, get_python_executable
from vforge.research.harvester import collect_videos_from_inputs
from vforge.research.keywords import expand_idea, save_research_profile

TOOLKIT_ROOT = vf_paths.TOOLKIT_ROOT  # the code (this repository); data lives in the workspace
EXIT_OK, EXIT_INPUT, EXIT_RUNTIME = 0, 1, 2  # 0 ok, 1 input error (missing/invalid input), 2 runtime failure (render, ffmpeg, services)


class InputError(Exception):
    """Bad user input (unsafe slug, corrupt JSON...): reported as `ok:false` with exit code 1, never as a traceback."""


def read_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InputError(f"Không đọc được file JSON `{path}`: {exc}") from exc


def normalize_slug(raw: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "-", (raw or "").strip()).strip("-").lower()


def get_project_dir(slug: str) -> Path:
    try:
        vf_paths.require_workspace()
    except vf_paths.WorkspaceError as exc:
        raise InputError(str(exc)) from exc
    s = (slug or "").strip()
    if not s or ".." in s or any(ch in s for ch in "/\\:"):
        raise InputError(f"Tên dự án không hợp lệ: `{slug}` (chỉ dùng chữ, số, '-' và '_').")
    return PROJECTS_DIR / s


def toolkit_guard(args: argparse.Namespace, command: str) -> Optional[int]:
    """Operating commands refuse to run while tracked toolkit files are modified (an agent must not change logic while
    making videos). `--allow-dirty` or VF_DEV=1 lifts it for developers."""
    if getattr(args, "allow_dirty", False) or vf_paths.dev_mode():
        return None
    state = vf_paths.toolkit_state()
    if state["clean"] is False:
        emit_output(
            {
                "ok": False,
                "command": command,
                "summary": "Toolkit (repo) đang có file bị sửa nên lệnh vận hành bị chặn để tránh đổi logic khi tạo video. "
                           "Hoàn tác thay đổi, hoặc (cho dev) dùng --allow-dirty / VF_DEV=1.",
                "dirty_files": state["dirty_files"][:10],
            },
            as_json=getattr(args, "json", False),
        )
        return EXIT_INPUT
    return None


def emit_output(payload: dict, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        status_icon = "✅" if payload.get("ok", True) else "❌"
        print(f"{status_icon} [{payload.get('command', 'VF').upper()}] {payload.get('summary', '')}")
        for k, v in payload.items():
            if k in ("ok", "command", "summary"):
                continue
            if isinstance(v, (dict, list)):
                print(f"  - {k}: {json.dumps(v, ensure_ascii=False)}")
            else:
                print(f"  - {k}: {v}")


def manifest_campaign_id(manifest: dict) -> int:
    """DB id of the campaign named in `project.json` (`"campaign": "<slug or id>"`), or 0 when none / not found."""
    ref = str((manifest or {}).get("campaign") or "").strip()
    if not ref:
        return 0
    conn = get_db()
    try:
        row = campaign_helpers.resolve(conn, ref)
    finally:
        conn.close()
    return int(row["id"]) if row else 0


def register_video(slug: str) -> int:
    """Make sure `projects/<slug>/` (ONE final video) exists in the Studio DB, from the moment it is created, so the Web
    Studio can show its research phase live. Idempotent; returns the DB project id and records it in project.json."""
    pdir = get_project_dir(slug)
    manifest_path = pdir / "project.json"
    if not manifest_path.is_file():
        raise InputError(f"Không có dự án `{slug}` (thiếu project.json). Tạo bằng `vf new {slug}`.")
    m = read_json(manifest_path)
    pid = int(m.get("db_project_id") or 0)
    init_db()
    conn = get_db()
    try:
        row = conn.execute("SELECT id FROM projects WHERE id = ?", (pid,)).fetchone() if pid > 0 else None
        if row is not None:
            conn.execute("UPDATE projects SET slug = ? WHERE id = ? AND slug = ''", (slug, pid))
            conn.commit()
            return pid
        now = time.time()
        owner = conn.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
        campaign_id = manifest_campaign_id(m) or None
        cur = conn.execute(
            """INSERT INTO projects
               (user_id, campaign_id, title, video_genre, aspect_ratio, target_duration, topic_or_product, style_bible_json,
                reference_assets_json, merged_video_relpath, speed_multiplier, ref_video_url, created_at, updated_at, slug)
               VALUES (?, ?, ?, 'viral-url-clone', ?, ?, ?, '{}', '[]', '', ?, '', ?, ?, ?)""",
            (
                int(owner["id"]) if owner else 1, campaign_id, m.get("title") or slug, m.get("aspect_ratio") or "9:16",
                float(m.get("target_duration_sec") or 0), m.get("product_or_topic") or m.get("title") or slug,
                float(m.get("speed_multiplier") or 1.55), now, now, slug,
            ),
        )
        pid = int(cur.lastrowid)
        if campaign_id:
            conn.execute("UPDATE campaigns SET updated_at = ? WHERE id = ?", (now, campaign_id))
        campaign_helpers.backfill_slugs(conn)
        research_helpers.report(conn, pid, "init", "done", "Đã khởi tạo video và đăng ký vào Studio.")
        conn.commit()
    finally:
        conn.close()
    m["db_project_id"] = pid
    manifest_path.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    return pid


def report_step(slug: str, step: str, status: str = "running", note: str = "") -> int:
    """Record the live status of a research step of `projects/<slug>/` (shown in the Web Studio). Raises on a bad step/status."""
    pid = register_video(slug)
    conn = get_db()
    try:
        try:
            research_helpers.report(conn, pid, step, status, note)
        except research_helpers.ResearchError as exc:
            raise InputError(str(exc)) from exc
        conn.commit()
    finally:
        conn.close()
    return pid


def safe_report_step(slug: str, step: str, status: str = "running", note: str = "") -> None:
    """Same as `report_step` for commands that report their own progress: it must never break the command itself."""
    try:
        report_step(slug, step, status, note)
    except Exception:
        pass


def _ensure_synced_db_project(slug: str) -> int:
    pdir = get_project_dir(slug)
    manifest_path = pdir / "project.json"
    plan_path = pdir / "02_plan" / "plan.json"
    pid = 0
    campaign_id = 0
    if manifest_path.exists():
        m = read_json(manifest_path)
        pid = int(m.get("db_project_id") or 0)
        campaign_id = manifest_campaign_id(m)
    registered = pid
    if pid > 0 and plan_path.exists():  # registered by `vf new` but the plan was never synced: no scenes in the DB yet
        conn = get_db()
        try:
            synced = conn.execute("SELECT 1 FROM scenes WHERE project_id = ? LIMIT 1", (pid,)).fetchone() is not None
        finally:
            conn.close()
        if not synced:
            pid = 0
    if pid == 0 and plan_path.exists():
        from vforge.cli.commands.plan_io import import_plan_json_to_db
        if registered > 0:  # update the video registered by `vf new` instead of creating a second row
            plan = read_json(plan_path)
            if not int(plan.get("project_id") or 0):
                plan["project_id"] = registered
                plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        pid = import_plan_json_to_db(plan_path, campaign_id)
        if manifest_path.exists():
            m = read_json(manifest_path)
            m["db_project_id"] = pid
            manifest_path.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    return pid


def _sync_storage_to_project_folder(slug: str, pid: int) -> None:
    """Mirror generated files from studio_storage/proj_<pid> into projects/<slug>/03_assets and 04_edit."""
    pdir = get_project_dir(slug)
    sdir = PROJECT_ROOT / "studio_storage" / f"proj_{pid}"
    if not sdir.exists():
        return

    conn = get_db()
    scenes = conn.execute("SELECT id, scene_order, status FROM scenes WHERE project_id = ? ORDER BY scene_order ASC", (pid,)).fetchall()
    conn.close()

    state_records = []
    for sc in scenes:
        sid, od = sc["id"], sc["scene_order"]
        ff_src = sdir / f"scene_{sid}_first_frame.jpg"
        ff_dst = pdir / "03_assets" / "images" / f"scene_{od:02d}_first_frame.jpg"
        if ff_src.exists():
            shutil.copy2(ff_src, ff_dst)

        vc_src = sdir / f"scene_{sid}_clip.mp4"
        vc_dst = pdir / "03_assets" / "videos" / f"scene_{od:02d}_clip.mp4"
        if vc_src.exists():
            shutil.copy2(vc_src, vc_dst)

        vo_src = sdir / "elevenlabs_voices" / f"scene_{od:02d}_elevenlabs_v3_raw.mp3"
        vo_dst = pdir / "03_assets" / "voice" / f"scene_{od:02d}_raw.mp3"
        if vo_src.exists():
            shutil.copy2(vo_src, vo_dst)

        state_records.append({
            "scene_order": od,
            "scene_id": sid,
            "image_ready": ff_dst.exists(),
            "video_ready": vc_dst.exists(),
            "voice_ready": vo_dst.exists(),
        })

    (pdir / "03_assets" / "state.json").write_text(json.dumps(state_records, ensure_ascii=False, indent=2), encoding="utf-8")

    full_vo = sdir / "full_voiceover_elevenlabs_v3.mp3"
    if full_vo.exists():
        shutil.copy2(full_vo, pdir / "03_assets" / "voice" / "full_voiceover.mp3")

    merged_src = sdir / "merged_master.mp4"
    if merged_src.exists():
        shutil.copy2(merged_src, pdir / "04_edit" / "merged_master.mp4")

    svk_src = sdir / "short_video_kit_pack"
    if svk_src.exists():
        for item in svk_src.glob("*"):
            if item.is_file():
                shutil.copy2(item, pdir / "04_edit" / item.name)
        if (svk_src / "clips").exists():
            for c in (svk_src / "clips").glob("*.mp4"):
                shutil.copy2(c, pdir / "04_edit" / "clips" / c.name)
        if (pdir / "04_edit" / "edit-plan.md").exists():
            shutil.copy2(pdir / "04_edit" / "edit-plan.md", pdir / "02_plan" / "edit-plan.md")


def _selected_scene_orders(pid: int, scenes_arg: str) -> list[int]:
    conn = get_db()
    rows = conn.execute("SELECT scene_order FROM scenes WHERE project_id = ? ORDER BY scene_order ASC", (pid,)).fetchall()
    conn.close()
    orders = [int(r["scene_order"]) for r in rows]
    wanted = {int(x) for x in (scenes_arg or "").split(",") if x.strip().isdigit()}
    return [o for o in orders if o in wanted] if wanted else orders


def _missing_scene_orders(pid: int, orders: list[int], step: str) -> list[int]:
    col = "first_frame_relpath" if step == "image" else "video_clip_relpath"
    conn = get_db()
    rows = conn.execute(f"SELECT scene_order, {col} AS rel FROM scenes WHERE project_id = ?", (pid,)).fetchall()
    conn.close()
    have = {int(r["scene_order"]) for r in rows if r["rel"] and (PROJECT_ROOT / r["rel"]).exists()}
    return [o for o in orders if o not in have]

PROJECTS_DIR = PROJECT_ROOT / "projects"  # created on demand by `new`

VEO_FORBIDDEN_WORDS = {"stroke": "pass", "strokes": "passes"}
