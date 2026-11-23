#!/usr/bin/env python3
"""
==============================================================================
🚀 vf.py — Unified Agent-Driven CLI for ViralForge AI Video (`projects/<slug>/`)
==============================================================================
Architecture: "AI Agent (Claude Code / Antigravity) is the Creative Brain;
Code is the Deterministic Hands & Validator."

Folder structure per project (`projects/<slug>/`):
  projects/<slug>/
    project.json            # Master state manifest (current stage, locked models, speed, aspect ratio)
    01_research/
      sources.jsonl         # Collected multi-platform URLs, web articles, viral metrics
      refs/                 # Downloaded reference videos (.mp4) + keyframes/keyframe_01..NN.jpg + contact_sheet.jpg
      brief.json            # Agent-authored (or tool-seeded) Content Brief (USPs, pain points, visual triggers, visual anchors)
    02_plan/
      plan.json             # Agent-authored Scene Plan (consistency_lock, scenes[{image_prompt, video_prompt, voiceover_vi, ref_image_relpath}])
      edit-plan.md          # Auto-generated short-video-kit Edit Plan
    03_assets/
      state.json            # Per-scene generation state (image_status, video_status, voice_status)
      images/               # scene_01_first_frame.jpg .. scene_NN_first_frame.jpg
      videos/               # scene_01_clip.mp4 .. scene_NN_clip.mp4
      voice/                # scene_01_raw.mp3, scene_01_fitted.wav, full_voiceover.mp3
    04_edit/
      merged_master.mp4     # 1.55x speed-accelerated + ElevenLabs v3 voiced final video
      project.json          # Compiled short-video-kit Remotion project

Commands (All non-interactive, support `--json`, clear exit codes):
  python vf.py new <slug> [--title "..."] [--product "..."]
  python vf.py status <slug> [--json]
  python vf.py flow-doctor [--json]
  python vf.py research-add <slug> --urls <url1> <url2> [--scenes 9] [--json]
  python vf.py brief-validate <slug> [--json]
  python vf.py plan-validate <slug> [--sync-db] [--json]
  python vf.py gen <slug> --step <images|videos|voice|all> [--scenes 1,2,3] [--json]
  python vf.py edit <slug> [--speed 1.55] [--json]
==============================================================================
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from flow_studio_app.database import get_db, init_db, load_dotenv_file
from flow_studio_app.flow_worker import (
    CHROME_PROFILE_DIR,
    _ensure_expressive_tags,
    get_active_flow_account_for_user,
    refresh_flow_cookie_session_once,
    run_elevenlabs_voice_worker,
    run_project_scenes_worker,
)
from viral_cloner.deconstructor import KIT_ROOT, deconstruct_single_video, get_python_executable
from viral_cloner.flow_generator import parse_cookies_any_format
from viral_cloner.harvester import collect_videos_from_inputs

PROJECTS_DIR = PROJECT_ROOT / "projects"
PROJECTS_DIR.mkdir(parents=True, exist_ok=True)

VEO_FORBIDDEN_WORDS = {"stroke": "pass", "strokes": "passes"}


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


def get_project_dir(slug: str) -> Path:
    return PROJECTS_DIR / slug


# ==============================================================================
# 1. `vf new <slug>` — Initialize Standardized Project Workspace
# ==============================================================================
def cmd_new(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", args.slug.strip()).strip("-").lower()
    pdir = get_project_dir(slug)

    for sub in [
        "01_research/refs/keyframes",
        "02_plan",
        "03_assets/images",
        "03_assets/videos",
        "03_assets/voice",
        "04_edit/clips",
    ]:
        (pdir / sub).mkdir(parents=True, exist_ok=True)

    manifest_path = pdir / "project.json"
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    manifest = {
        "slug": slug,
        "title": args.title or f"ViralForge Project — {slug}",
        "product_or_topic": args.product or args.title or slug,
        "created_at": now_iso,
        "updated_at": now_iso,
        "aspect_ratio": os.environ.get("DEFAULT_ASPECT_RATIO", "9:16"),
        "speed_multiplier": float(os.environ.get("DEFAULT_SPEED_MULTIPLIER", "1.55")),
        "target_duration_sec": float(args.duration or 37.5),
        "target_scene_count": int(args.scenes or 9),
        "locked_models": {
            "image_model": os.environ.get("FLOW_IMAGE_MODEL", "Nano Banana"),
            "video_model": os.environ.get("FLOW_VIDEO_MODEL", "Omni 1.2 Flash"),
            "voice_model": os.environ.get("ELEVENLABS_MODEL_ID", "eleven_v3"),
            "voice_id": os.environ.get("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB"),
        },
        "db_project_id": 0,
    }
    if not manifest_path.exists():
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # Seed template brief.json if not exists
    brief_path = pdir / "01_research" / "brief.json"
    if not brief_path.exists():
        brief_template = {
            "product_name_vi": manifest["product_or_topic"],
            "category": "product-demo",
            "mode": "discover_or_clone",
            "usps": [
                "Điểm mạnh cốt lõi #1 của sản phẩm (USP 1)",
                "Điểm mạnh cốt lõi #2 của sản phẩm (USP 2)",
                "Điểm mạnh cốt lõi #3 của sản phẩm (USP 3)",
            ],
            "pain_points": [
                "Nỗi đau khách hàng #1 khi dùng cách cũ",
                "Nỗi đau khách hàng #2 khi chưa có sản phẩm",
            ],
            "visual_triggers": [
                "Hook 3 giây đầu: Kết quả hoàn hảo bóng như gương hoặc tương phản trước/sau",
                "Cơ chế sản phẩm hoạt động trực quan trong 5 giây",
            ],
            "visual_anchors": {
                "character_anchor": "Same 28-year-old Vietnamese woman with fair skin, tied-back dark hair, wearing matching dark-navy home loungewear",
                "environment_anchor": "Same spacious sunlit Vietnamese living room with 80x80cm mirror-glossy white porcelain floor tiles",
                "product_anchor": f"Exact reference product ({manifest['product_or_topic']})",
                "camera_style": "9:16 vertical TikTok UGC review aesthetic, iPhone 16 Pro 4K 60fps, natural daylight, 1.55x speed",
            },
            "reference_images": [],
        }
        brief_path.write_text(json.dumps(brief_template, ensure_ascii=False, indent=2), encoding="utf-8")

    sources_path = pdir / "01_research" / "sources.jsonl"
    if not sources_path.exists():
        sources_path.write_text("", encoding="utf-8")

    emit_output(
        {
            "ok": True,
            "command": "new",
            "summary": f"Đã khởi tạo khung dự án chuẩn Agent tại `projects/{slug}/`",
            "project_dir": str(pdir),
            "brief_json": str(brief_path),
            "next_step": f"Chạy `python vf.py research-add {slug} --urls <link_tiktok>` hoặc biên tập `projects/{slug}/01_research/brief.json`",
        },
        as_json=args.json,
    )
    return 0


# ==============================================================================
# 2. `vf status <slug> [--json]` — Unified State & Next-Action Inspector
# ==============================================================================
def cmd_status(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()
    slug = args.slug.strip().lower()
    pdir = get_project_dir(slug)
    if not pdir.exists():
        emit_output({"ok": False, "command": "status", "summary": f"Không tìm thấy dự án `projects/{slug}`"}, as_json=args.json)
        return 1

    manifest = json.loads((pdir / "project.json").read_text(encoding="utf-8")) if (pdir / "project.json").exists() else {}
    brief_path = pdir / "01_research" / "brief.json"
    plan_path = pdir / "02_plan" / "plan.json"
    kf_files = sorted((pdir / "01_research" / "refs" / "keyframes").glob("keyframe_*.jpg"))
    img_files = sorted((pdir / "03_assets" / "images").glob("*.jpg"))
    vid_files = sorted((pdir / "03_assets" / "videos").glob("*.mp4"))
    vo_files = sorted((pdir / "03_assets" / "voice").glob("*_raw.mp3"))
    master_mp4 = pdir / "04_edit" / "merged_master.mp4"

    stages = {
        "01_research": {
            "keyframes_extracted": len(kf_files),
            "brief_exists": brief_path.exists(),
        },
        "02_plan": {
            "plan_exists": plan_path.exists(),
            "scene_count": len(json.loads(plan_path.read_text(encoding="utf-8")).get("scenes", [])) if plan_path.exists() else 0,
        },
        "03_assets": {
            "images_count": len(img_files),
            "videos_count": len(vid_files),
            "voice_clips_count": len(vo_files),
        },
        "04_edit": {
            "merged_master_exists": master_mp4.exists(),
            "merged_master_path": str(master_mp4) if master_mp4.exists() else None,
        },
    }

    if not plan_path.exists():
        next_action = f"Viết `projects/{slug}/02_plan/plan.json` từ `brief.json` & keyframes, sau đó chạy `python vf.py plan-validate {slug} --sync-db`"
    elif len(vid_files) == 0:
        next_action = f"Kiểm tra cookie (`python vf.py flow-doctor`), sau đó chạy `python vf.py gen {slug} --step videos`"
    elif len(vo_files) == 0:
        next_action = f"Tạo giọng đọc biểu cảm ElevenLabs v3: `python vf.py gen {slug} --step voice`"
    elif not master_mp4.exists():
        next_action = f"Ghép hậu kỳ 1.55x & xuất gói short-video-kit: `python vf.py edit {slug}`"
    else:
        next_action = f"Dự án đã hoàn tất 100%! File xuất: `{master_mp4}`"

    emit_output(
        {
            "ok": True,
            "command": "status",
            "summary": f"Trạng thái dự án `{slug}` (DB ID: {manifest.get('db_project_id', 0)})",
            "stages": stages,
            "next_action": next_action,
        },
        as_json=args.json,
    )
    return 0


def _rotate_via_server_or_local() -> dict:
    """If Web Studio server (127.0.0.1:8765) is running, delegate rotation to it so both
    CLI and server share the exact same in-memory _FLOW_BROWSER_LOCK without ProcessSingleton conflicts."""
    try:
        import requests
        login_r = requests.post(
            "http://127.0.0.1:8765/api/auth/login",
            json={"username": "admin", "password": os.environ.get("STUDIO_ADMIN_PASSWORD", "admin123")},
            timeout=2,
        )
        if login_r.ok and login_r.json().get("token"):
            tok = login_r.json()["token"]
            rot_r = requests.post(
                "http://127.0.0.1:8765/api/flow-accounts/rotate-now",
                headers={"Authorization": f"Bearer {tok}"},
                timeout=45,
            )
            if rot_r.ok and isinstance(rot_r.json().get("result"), dict):
                return rot_r.json()["result"]
    except Exception:
        pass
    return refresh_flow_cookie_session_once(user_id=1, interactive_login=False)


# ==============================================================================
# 3. `vf flow-doctor [--json]` & `vf flow-login` & `vf flow-rotate`
# ==============================================================================
def cmd_flow_doctor(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()

    res = _rotate_via_server_or_local()
    flow_alive = bool(res.get("alive"))
    cookie_count = int(res.get("cookie_count") or 0)
    if not cookie_count:
        acc = get_active_flow_account_for_user(1)
        cookie_count = acc["cookie_count"] if acc else 0

    el_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    ok = flow_alive and bool(el_key)
    emit_output(
        {
            "ok": ok,
            "command": "flow-doctor",
            "summary": "Khám sức khỏe Hồ Sơ Chrome Cố Định (Persistent Profile), Cookie Xoay Vòng Tự Động & ElevenLabs v3 API",
            "google_flow_cookie_alive": flow_alive,
            "google_flow_cookie_count": cookie_count,
            "google_flow_psidts_rotated": bool(res.get("psidts_rotated")),
            "google_flow_landed_url": res.get("landed_url", ""),
            "google_flow_title": res.get("title", ""),
            "chrome_profile_dir": str(CHROME_PROFILE_DIR),
            "elevenlabs_api_key_configured": bool(el_key),
            "elevenlabs_model": os.environ.get("ELEVENLABS_MODEL_ID", "eleven_v3"),
            "elevenlabs_voice_id": os.environ.get("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB"),
            "remediation": (
                "Sẵn sàng tạo Ảnh, Video & Voice! Cookie đã được xoay vòng & lưu vào Hồ sơ cố định."
                if ok
                else "Nếu `google_flow_cookie_alive=false`, hãy chạy `python vf.py flow-login` để đăng nhập 1 lần trong cửa sổ Chrome cố định, hoặc dán JSON Cookie mới từ Cookie-Editor vào `flow_cookies.txt` rồi chạy lại `python vf.py flow-doctor`."
            ),
        },
        as_json=args.json,
    )
    return 0 if ok else 2


def cmd_flow_login(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()
    wait_sec = int(getattr(args, "timeout", 240) or 240)
    if not args.json:
        print(f"🌐 Đang mở cửa sổ Chrome Hồ Sơ Cố Định tại `{CHROME_PROFILE_DIR}`...")
        print(f"👉 Bạn hãy đăng nhập Google Flow (hoặc nếu đã dán Cookie mới trong `flow_cookies.txt`, hệ thống sẽ tự nạp vào hồ sơ này). Thời gian chờ tối đa: {wait_sec}s...")
    res = refresh_flow_cookie_session_once(user_id=1, interactive_login=True, wait_login_sec=wait_sec)
    ok = bool(res.get("alive"))
    emit_output(
        {
            "ok": ok,
            "command": "flow-login",
            "summary": (
                f"Đã lưu phiên đăng nhập cố định vào `{CHROME_PROFILE_DIR}` và trích xuất {res.get('cookie_count', 0)} cookie xoay vòng!"
                if ok
                else "Chưa phát hiện phiên đăng nhập hợp lệ trên flow.google.com."
            ),
            "result": res,
        },
        as_json=args.json,
    )
    return 0 if ok else 2


def cmd_flow_rotate(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()
    interval = int(getattr(args, "daemon_interval", 0) or 0)
    if interval > 0:
        if not args.json:
            print(f"🔄 Bắt đầu chạy tiến trình xoay vòng Cookie tự động mỗi {interval} giây (Ctrl+C để dừng)...")
        try:
            while True:
                res = refresh_flow_cookie_session_once(user_id=1, interactive_login=False)
                print(
                    f"[{res.get('checked_at', '')}] alive={res.get('alive')} | "
                    f"cookies={res.get('cookie_count', 0)} | PSIDTS={res.get('psidts_rotated', False)}"
                )
                time.sleep(max(60, interval))
        except KeyboardInterrupt:
            return 0

    res = _rotate_via_server_or_local()
    ok = bool(res.get("alive"))
    emit_output(
        {
            "ok": ok,
            "command": "flow-rotate",
            "summary": (
                f"Đã xoay vòng và làm mới {res.get('cookie_count', 0)} Cookie Google Flow lúc {res.get('checked_at', '')}!"
                if ok
                else "Không thể xoay vòng vì phiên hiện tại chưa đăng nhập hoặc đã hết hạn."
            ),
            "result": res,
        },
        as_json=args.json,
    )
    return 0 if ok else 2


# ==============================================================================
# 4. `vf research-add <slug> --urls ...` — Download Viral URLs & Extract Keyframes
# ==============================================================================
def cmd_research_add(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()
    slug = args.slug.strip().lower()
    pdir = get_project_dir(slug)
    if not pdir.exists():
        cmd_new(argparse.Namespace(slug=slug, title=slug, product=slug, duration=args.target_duration, scenes=args.scenes, json=True))

    refs_dir = pdir / "01_research" / "refs"
    kf_dir = refs_dir / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)

    # Reuse cmd_analyze_url from viralforge.py writing directly to 01_research/refs
    from viralforge import cmd_analyze_url
    cmd_analyze_url(
        argparse.Namespace(
            urls=args.urls,
            videos=args.videos,
            scenes=args.scenes,
            target_duration=args.target_duration,
            speed=args.speed,
            out=str(refs_dir),
        )
    )

    # Append entry to sources.jsonl
    analysis_file = refs_dir / "01_video_keyframe_analysis.json"
    if analysis_file.exists():
        adata = json.loads(analysis_file.read_text(encoding="utf-8"))
        sources_jsonl = pdir / "01_research" / "sources.jsonl"
        with open(sources_jsonl, "a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "added_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                        "urls": args.urls,
                        "source_video_path": adata.get("source_video_path"),
                        "author": adata.get("author"),
                        "duration_sec": adata.get("source_duration_sec"),
                        "transcript": adata.get("full_transcript_original"),
                        "keyframes_dir": str(kf_dir),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    emit_output(
        {
            "ok": True,
            "command": "research-add",
            "summary": f"Đã tải video mẫu & trích xuất {args.scenes} Khung Hình Khóa vào `projects/{slug}/01_research/refs/keyframes/`",
            "analysis_json": str(analysis_file),
            "keyframes_dir": str(kf_dir),
            "agent_instruction": f"Dùng `read_file` xem các ảnh trong `{kf_dir}` để viết `projects/{slug}/01_research/brief.json` và `projects/{slug}/02_plan/plan.json`.",
        },
        as_json=args.json,
    )
    return 0


# ==============================================================================
# 5. `vf brief-validate <slug>` & `vf plan-validate <slug> [--sync-db]`
# ==============================================================================
def cmd_brief_validate(args: argparse.Namespace) -> int:
    slug = args.slug.strip().lower()
    brief_path = get_project_dir(slug) / "01_research" / "brief.json"
    if not brief_path.exists():
        emit_output({"ok": False, "command": "brief-validate", "summary": f"Thiếu file `{brief_path}`"}, as_json=args.json)
        return 1

    data = json.loads(brief_path.read_text(encoding="utf-8"))
    errors = []
    for req_key in ("product_name_vi", "usps", "pain_points", "visual_triggers", "visual_anchors"):
        if not data.get(req_key):
            errors.append(f"Thiếu trường `{req_key}` trong brief.json")
    va = data.get("visual_anchors") or {}
    for ak in ("character_anchor", "environment_anchor", "product_anchor"):
        if not va.get(ak):
            errors.append(f"Thiếu `{ak}` trong visual_anchors")

    ok = len(errors) == 0
    emit_output(
        {
            "ok": ok,
            "command": "brief-validate",
            "summary": "Hồ sơ `brief.json` hợp lệ 100%!" if ok else f"Phát hiện {len(errors)} lỗi trong `brief.json`",
            "errors": errors,
        },
        as_json=args.json,
    )
    return 0 if ok else 1


def cmd_plan_validate(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()
    slug = args.slug.strip().lower()
    pdir = get_project_dir(slug)
    plan_path = pdir / "02_plan" / "plan.json"
    if not plan_path.exists():
        emit_output({"ok": False, "command": "plan-validate", "summary": f"Thiếu file `{plan_path}`"}, as_json=args.json)
        return 1

    data = json.loads(plan_path.read_text(encoding="utf-8"))
    scenes = data.get("scenes") or []
    errors = []
    warnings = []

    if not scenes:
        errors.append("Danh sách `scenes` trong plan.json đang trống.")

    total_dur = 0.0
    for idx, sc in enumerate(scenes, 1):
        dur = float(sc.get("duration_sec") or 0)
        total_dur += dur
        if dur < 1.5 or dur > 8.0:
            warnings.append(f"Cảnh #{idx:02d}: duration_sec={dur}s nằm ngoài khoảng khuyến nghị (2.5s - 6.0s).")

        img_p = (sc.get("image_prompt") or "").strip()
        vid_p = (sc.get("video_prompt") or "").strip()
        vo = (sc.get("voiceover_vi") or "").strip()
        ref_img = (sc.get("ref_image_relpath") or "").strip()

        if "[CONSISTENCY LOCK:" not in img_p or "[CONSISTENCY LOCK:" not in vid_p:
            errors.append(f"Cảnh #{idx:02d}: Thiếu tiền tố `[CONSISTENCY LOCK: ...]` trong image_prompt hoặc video_prompt.")

        for bad_w in VEO_FORBIDDEN_WORDS:
            if re.search(rf"\b{bad_w}\b", vid_p, flags=re.IGNORECASE):
                errors.append(f"Cảnh #{idx:02d}: `video_prompt` chứa từ `{bad_w}` dễ bị bộ lọc Google Flow Veo treo. Hãy đổi sang `pass`.")

        if "[" not in vo or "]" not in vo:
            warnings.append(f"Cảnh #{idx:02d}: `voiceover_vi` chưa có thẻ biểu cảm ElevenLabs v3 (`[excited gasp]`, `[exclaims]`, `[chuckles]`...). Hệ thống sẽ tự động gắn thêm.")

        # Check word speed (~2.5 to 5.2 words/sec excluding bracket tags)
        plain_vo = re.sub(r"\[[^\]]+\]", "", vo).strip()
        w_count = len(plain_vo.split())
        wps = w_count / max(dur, 1.0)
        if wps > 5.8:
            warnings.append(f"Cảnh #{idx:02d}: Lời thoại hơi dài ({w_count} chữ / {dur}s = {wps:.1f} chữ/giây). Nên rút gọn còn <= {int(dur*4.5)} chữ.")

        if ref_img and not (PROJECT_ROOT / ref_img).exists():
            errors.append(f"Cảnh #{idx:02d}: File ảnh tham chiếu `{ref_img}` không tồn tại.")

        # Warn if prompt mentions pouch/bag/packaging but ref_img is sheets-only (without the real pouch packaging)
        if "sheets_ref" in ref_img and any(w in vid_p.lower() for w in ["pouch", "bag", "túi", "packaging", "pack"]):
            warnings.append(
                f"Cảnh #{idx:02d}: Prompt nhắc tới túi/bao bì nhưng đang gắn `{ref_img}` (chỉ có xấp giấy, dễ làm AI tự bịa bao bì). Đề xuất đổi sang ảnh có mặt trước túi thật (`saiza_pouch_ref.png`)."
            )

    ok = len(errors) == 0
    db_pid = 0
    if ok and args.sync_db:
        from viralforge import import_plan_json_to_db
        manifest_path = pdir / "project.json"
        existing_pid = 0
        if manifest_path.exists():
            m = json.loads(manifest_path.read_text(encoding="utf-8"))
            existing_pid = int(m.get("db_project_id") or 0)
        if existing_pid > 0 and not int(data.get("project_id") or 0):
            data["project_id"] = existing_pid
            plan_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        db_pid = import_plan_json_to_db(plan_path)
        if int(data.get("project_id") or 0) != db_pid:
            data["project_id"] = db_pid
            plan_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        if manifest_path.exists():
            m = json.loads(manifest_path.read_text(encoding="utf-8"))
            m["db_project_id"] = db_pid
            m["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            manifest_path.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")

    emit_output(
        {
            "ok": ok,
            "command": "plan-validate",
            "summary": f"Kế hoạch `plan.json` ({len(scenes)} cảnh, tổng {total_dur:.1f}s) {'HỢP LỆ' if ok else 'CÓ LỖI'}!" + (f" Đã đồng bộ vào DB (project_id={db_pid})." if db_pid else ""),
            "total_scenes": len(scenes),
            "total_duration_sec": round(total_dur, 2),
            "db_project_id": db_pid,
            "errors": errors,
            "warnings": warnings,
        },
        as_json=args.json,
    )
    return 0 if ok else 1


# ==============================================================================
# 6. `vf gen <slug> --step <images|videos|voice|all>` & `vf edit <slug>`
# ==============================================================================
def _ensure_synced_db_project(slug: str) -> int:
    pdir = get_project_dir(slug)
    manifest_path = pdir / "project.json"
    plan_path = pdir / "02_plan" / "plan.json"
    pid = 0
    if manifest_path.exists():
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
        pid = int(m.get("db_project_id") or 0)
    if pid == 0 and plan_path.exists():
        from viralforge import import_plan_json_to_db
        pid = import_plan_json_to_db(plan_path)
        if manifest_path.exists():
            m = json.loads(manifest_path.read_text(encoding="utf-8"))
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


def cmd_gen(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()
    slug = args.slug.strip().lower()
    pid = _ensure_synced_db_project(slug)
    if pid <= 0:
        emit_output({"ok": False, "command": "gen", "summary": f"Chưa có `plan.json` hợp lệ cho dự án `{slug}`."}, as_json=args.json)
        return 1

    from viralforge import cmd_generate
    step_map = {"images": "image", "image": "image", "videos": "video", "video": "video", "voice": "voice", "both": "both", "all": "all"}
    step = step_map.get(args.step.lower(), "all")

    def _run(scene_orders: list[int] | None) -> None:
        cmd_generate(
            argparse.Namespace(
                project_id=pid,
                step=step,
                scenes=",".join(str(n) for n in scene_orders) if scene_orders else args.scenes,
                with_first_frame_images=False,
            )
        )

    missing: list[int] = []
    batch_size = max(0, int(getattr(args, "batch_size", 0) or 0))
    if step in ("image", "video") and batch_size > 0:
        # Short browser sessions: a fresh Chrome per small batch keeps one stuck page from sinking the whole run.
        orders = _selected_scene_orders(pid, args.scenes)
        for i in range(0, len(orders), batch_size):
            _run(orders[i:i + batch_size])
            _sync_storage_to_project_folder(slug, pid)
        # Flow sometimes silently drops a render: retry each missing scene once on its own.
        for od in _missing_scene_orders(pid, orders, step):
            _run([od])
        _sync_storage_to_project_folder(slug, pid)
        missing = _missing_scene_orders(pid, orders, step)
    else:
        _run(None)
        _sync_storage_to_project_folder(slug, pid)

    ok = not missing
    emit_output(
        {
            "ok": ok,
            "command": "gen",
            "summary": (
                f"Đã thực thi xong bước `{args.step}` cho dự án `projects/{slug}/`"
                if ok
                else f"Chưa tạo được cảnh {missing} sau khi đã tự thử lại. Nếu vẫn lỗi, hãy đơn giản hoá "
                     f"`video_prompt` của cảnh đó (Flow có thể âm thầm lọc prompt) rồi chạy "
                     f"`python vf.py retry {slug} --scenes {','.join(map(str, missing))} --video-prompt \"...\"`."
            ),
            "missing_scenes": missing,
            "state_json": str(get_project_dir(slug) / "03_assets" / "state.json"),
        },
        as_json=args.json,
    )
    return 0 if ok else 2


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


def cmd_edit(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()
    slug = args.slug.strip().lower()
    pid = _ensure_synced_db_project(slug)
    if pid <= 0:
        emit_output({"ok": False, "command": "edit", "summary": f"Chưa có dự án `{slug}` trong DB."}, as_json=args.json)
        return 1

    from viralforge import cmd_postprod
    cmd_postprod(argparse.Namespace(project_id=pid, speed=args.speed))
    _sync_storage_to_project_folder(slug, pid)
    pdir = get_project_dir(slug)
    emit_output(
        {
            "ok": True,
            "command": "edit",
            "summary": f"Đã hoàn tất hậu kỳ {args.speed:.2f}x & xuất gói `short-video-kit` tại `projects/{slug}/04_edit/`",
            "merged_master_mp4": str(pdir / "04_edit" / "merged_master.mp4"),
            "edit_plan_md": str(pdir / "02_plan" / "edit-plan.md"),
        },
        as_json=args.json,
    )
    return 0


# ==============================================================================
# 7. `vf retry <slug> --scenes <N,M> [--ref <relpath>] [--video-prompt "..."]`
#    Dedicated Single/Multi-Scene Packaging & Quality Retry Pipeline
# ==============================================================================
def cmd_retry(args: argparse.Namespace) -> int:
    """Retry 1 or more defective scenes (e.g. hallucinated product packaging),
    optionally updating their reference image and prompt in plan.json + DB,
    wiping the old cached clip/first-frame/silent-backup, regenerating on Google Flow
    with force_regenerate=True, re-muxing the existing fitted ElevenLabs v3 voiceover,
    and re-assembling the 1.55x master video."""
    load_dotenv_file()
    init_db()
    slug = args.slug.strip().lower()
    pdir = get_project_dir(slug)
    plan_path = pdir / "02_plan" / "plan.json"

    wanted_orders = [int(x.strip()) for x in (args.scenes or "").split(",") if x.strip().isdigit()]
    if not wanted_orders:
        emit_output({"ok": False, "command": "retry", "summary": "Vui lòng chỉ định số thứ tự cảnh cần tạo lại qua `--scenes <N>` (VD: `--scenes 4`)."}, as_json=args.json)
        return 1

    # 1. If plan.json exists, update ref_image_relpath / video_prompt / image_prompt for the target scenes
    pid = _ensure_synced_db_project(slug)
    if plan_path.exists():
        plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
        if pid > 0:
            plan_data["project_id"] = pid
        if args.ref or args.video_prompt or args.image_prompt:
            for sc in plan_data.get("scenes", []):
                if int(sc.get("scene_order") or 0) in wanted_orders:
                    if args.ref:
                        sc["ref_image_relpath"] = args.ref.strip()
                    if args.video_prompt:
                        sc["video_prompt"] = args.video_prompt.strip()
                    if args.image_prompt:
                        sc["image_prompt"] = args.image_prompt.strip()
        plan_path.write_text(json.dumps(plan_data, ensure_ascii=False, indent=2), encoding="utf-8")
        from viralforge import import_plan_json_to_db
        pid = import_plan_json_to_db(plan_path)

    conn = get_db()
    placeholders = ",".join("?" for _ in wanted_orders)
    rows = conn.execute(
        f"SELECT id, scene_order, duration_sec FROM scenes WHERE project_id = ? AND scene_order IN ({placeholders}) ORDER BY scene_order ASC",
        [pid, *wanted_orders],
    ).fetchall()

    if not rows:
        conn.close()
        emit_output({"ok": False, "command": "retry", "summary": f"Không tìm thấy cảnh {wanted_orders} trong dự án #{pid}."}, as_json=args.json)
        return 1

    sdir = PROJECT_ROOT / "studio_storage" / f"proj_{pid}"
    voice_dir = sdir / "elevenlabs_voices"
    trim_dir = sdir / "trimmed_voiced"
    # Projects made without voiceover never created these folders; the silent-backup copy below needs them.
    voice_dir.mkdir(parents=True, exist_ok=True)
    trim_dir.mkdir(parents=True, exist_ok=True)
    scene_ids = []

    for r in rows:
        sid, od = r["id"], r["scene_order"]
        scene_ids.append(sid)
        if args.ref:
            conn.execute("UPDATE scenes SET ref_image_relpath = ? WHERE id = ?", (args.ref.strip(), sid))
        if args.video_prompt:
            conn.execute("UPDATE scenes SET video_prompt = ? WHERE id = ?", (args.video_prompt.strip(), sid))
        if args.image_prompt:
            conn.execute("UPDATE scenes SET image_prompt = ? WHERE id = ?", (args.image_prompt.strip(), sid))

        # Clear old generated clip, first-frame, and cached silent clip so it cleanly regenerates
        conn.execute("UPDATE scenes SET first_frame_relpath = '', video_clip_relpath = '', status = 'draft' WHERE id = ?", (sid,))
        for stale in [
            sdir / f"scene_{sid}_clip.mp4",
            sdir / f"scene_{sid}_first_frame.jpg",
            voice_dir / f"scene_{sid}_raw_silent.mp4",
            trim_dir / f"voiced_scene_{od:02d}_{sid}.mp4",
            pdir / "03_assets" / "videos" / f"scene_{od:02d}_clip.mp4",
            pdir / "03_assets" / "images" / f"scene_{od:02d}_first_frame.jpg",
        ]:
            if stale.exists():
                stale.unlink(missing_ok=True)

    conn.commit()
    conn.close()

    print(f"🔄 [RETRY PIPELINE] Đang tạo lại Cảnh {wanted_orders} của Dự án #{pid} (`{slug}`) với ảnh tham chiếu chuẩn...")
    run_project_scenes_worker(
        user_id=1,
        project_id=pid,
        scene_ids=scene_ids,
        gen_mode="video",
        use_first_frame=False,  # Force attaching the real product reference image (`ref_image_relpath`)!
        force_regenerate=True,
    )

    # Re-mux existing fitted ElevenLabs v3 voiceover into the newly regenerated scene clip(s) and re-assemble master video
    from viralforge import cmd_postprod
    spd = float(args.speed or 1.55)
    for r in rows:
        sid, od, dur = r["id"], r["scene_order"], float(r["duration_sec"] or 3.5)
        new_clip = sdir / f"scene_{sid}_clip.mp4"
        fitted_wav = voice_dir / f"scene_{od:02d}_fitted.wav"
        raw_silent = voice_dir / f"scene_{sid}_raw_silent.mp4"
        if new_clip.exists() and new_clip.stat().st_size > 5000:
            shutil.copy2(new_clip, raw_silent)
            if fitted_wav.exists():
                voiced_clip = trim_dir / f"voiced_scene_{od:02d}_{sid}.mp4"
                vf_str = f"setpts=PTS/{spd:.2f},scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2,fps=24"
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-i", str(raw_silent), "-i", str(fitted_wav),
                        "-t", f"{dur:.2f}", "-vf", vf_str,
                        "-map", "0:v:0", "-map", "1:a:0",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                        "-shortest", str(voiced_clip),
                    ],
                    capture_output=True, check=True,
                )
                shutil.copy2(voiced_clip, new_clip)

    cmd_postprod(argparse.Namespace(project_id=pid, speed=spd))
    _sync_storage_to_project_folder(slug, pid)

    emit_output(
        {
            "ok": True,
            "command": "retry",
            "summary": f"Đã tạo lại thành công Cảnh {wanted_orders}, ghép lại giọng đọc ElevenLabs v3 và cập nhật `merged_master.mp4`!",
            "retried_scenes": wanted_orders,
            "new_first_frames": [str(pdir / "03_assets" / "images" / f"scene_{od:02d}_first_frame.jpg") for od in wanted_orders],
            "merged_master_mp4": str(pdir / "04_edit" / "merged_master.mp4"),
        },
        as_json=args.json,
    )
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="vf — Unified Agent-Driven CLI for ViralForge AI Video")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_new = sub.add_parser("new", help="Create a new standardized project folder under projects/<slug>/")
    p_new.add_argument("slug", type=str)
    p_new.add_argument("--title", type=str, default="")
    p_new.add_argument("--product", type=str, default="")
    p_new.add_argument("--scenes", type=int, default=9)
    p_new.add_argument("--duration", type=float, default=37.5)
    p_new.add_argument("--json", action="store_true")

    p_st = sub.add_parser("status", help="Inspect current stage, asset counts, and next action for projects/<slug>/")
    p_st.add_argument("slug", type=str)
    p_st.add_argument("--json", action="store_true")

    p_doc = sub.add_parser("flow-doctor", help="Check Google Flow cookie session validity and ElevenLabs API key")
    p_doc.add_argument("--json", action="store_true")

    p_log = sub.add_parser("flow-login", help="Open persistent Chrome profile window to log in to Google Flow once permanently")
    p_log.add_argument("--timeout", type=int, default=240, help="Max seconds to wait for login completion")
    p_log.add_argument("--json", action="store_true")

    p_rot = sub.add_parser("flow-rotate", help="Immediately rotate & refresh Google Flow cookies using persistent Chrome profile")
    p_rot.add_argument("--daemon-interval", type=int, default=0, help="If >0, run continuous keep-alive rotation loop every N seconds")
    p_rot.add_argument("--json", action="store_true")

    p_ra = sub.add_parser("research-add", help="Download reference viral video URLs, deconstruct & extract Golden Keyframes")
    p_ra.add_argument("slug", type=str)
    p_ra.add_argument("--urls", nargs="*", default=[])
    p_ra.add_argument("--videos", nargs="*", default=[])
    p_ra.add_argument("--scenes", type=int, default=9)
    p_ra.add_argument("--target-duration", type=float, default=37.5)
    p_ra.add_argument("--speed", type=float, default=1.55)
    p_ra.add_argument("--json", action="store_true")

    p_bv = sub.add_parser("brief-validate", help="Validate projects/<slug>/01_research/brief.json schema")
    p_bv.add_argument("slug", type=str)
    p_bv.add_argument("--json", action="store_true")

    p_pv = sub.add_parser("plan-validate", help="Validate projects/<slug>/02_plan/plan.json (Consistency lock, Veo filter, VO speed) and sync to DB")
    p_pv.add_argument("slug", type=str)
    p_pv.add_argument("--sync-db", action="store_true", default=True)
    p_pv.add_argument("--json", action="store_true")

    p_gen = sub.add_parser("gen", help="Run generation step: images | videos | voice | all")
    p_gen.add_argument("slug", type=str)
    p_gen.add_argument("--step", choices=["images", "image", "videos", "video", "voice", "both", "all"], default="all")
    p_gen.add_argument("--scenes", type=str, default="")
    p_gen.add_argument("--batch-size", type=int, default=5, help="Số cảnh mỗi phiên trình duyệt khi tạo ảnh/video (0 = một phiên duy nhất)")
    p_gen.add_argument("--json", action="store_true")

    p_ed = sub.add_parser("edit", help="Assemble 1.55x voiced master video & export short-video-kit project")
    p_ed.add_argument("slug", type=str)
    p_ed.add_argument("--speed", type=float, default=1.55)
    p_ed.add_argument("--json", action="store_true")

    p_rt = sub.add_parser("retry", help="Force-regenerate specific scene(s) with updated product reference image & prompt, then re-mux voice & master video")
    p_rt.add_argument("slug", type=str)
    p_rt.add_argument("--scenes", type=str, required=True, help="Comma-separated scene orders to retry (e.g. '4' or '3,4')")
    p_rt.add_argument("--ref", type=str, default="", help="Optional new reference product image relpath (e.g. 'work_saiza_max_kleen_30s/saiza_pouch_ref.png')")
    p_rt.add_argument("--video-prompt", type=str, default="", help="Optional updated video prompt")
    p_rt.add_argument("--image-prompt", type=str, default="", help="Optional updated image prompt")
    p_rt.add_argument("--speed", type=float, default=1.55)
    p_rt.add_argument("--json", action="store_true")

    args = parser.parse_args()
    if args.cmd == "new":
        sys.exit(cmd_new(args))
    elif args.cmd == "status":
        sys.exit(cmd_status(args))
    elif args.cmd == "flow-doctor":
        sys.exit(cmd_flow_doctor(args))
    elif args.cmd == "flow-login":
        sys.exit(cmd_flow_login(args))
    elif args.cmd == "flow-rotate":
        sys.exit(cmd_flow_rotate(args))
    elif args.cmd == "research-add":
        sys.exit(cmd_research_add(args))
    elif args.cmd == "brief-validate":
        sys.exit(cmd_brief_validate(args))
    elif args.cmd == "plan-validate":
        sys.exit(cmd_plan_validate(args))
    elif args.cmd == "gen":
        sys.exit(cmd_gen(args))
    elif args.cmd == "edit":
        sys.exit(cmd_edit(args))
    elif args.cmd == "retry":
        sys.exit(cmd_retry(args))


if __name__ == "__main__":
    main()
