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

import sys

sys.dont_write_bytecode = True  # until vf_boot has pointed the bytecode cache at the workspace

import argparse
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Optional

TOOLKIT_ROOT = Path(__file__).resolve().parent  # the code (this repository); data lives in the workspace
sys.path.insert(0, str(TOOLKIT_ROOT))

import vf_boot  # noqa: E402

vf_boot.configure(sys.argv)  # honours --workspace / VF_WORKSPACE, keeps bytecode out of the repo

from flow_studio_app.console import ensure_utf8_streams  # noqa: E402

ensure_utf8_streams()

from flow_studio_app import paths as vf_paths  # noqa: E402
from flow_studio_app.database import PROJECT_ROOT, get_db, init_db, load_dotenv_file  # noqa: E402
from flow_studio_app.batch_runner import run_batch
from flow_studio_app.flow_worker import (
    flow_browser_busy,
    get_active_flow_account_for_user,
    get_user_tracker,
    list_flow_account_ids,
    profile_dir_for,
    refresh_flow_cookie_session_once,
    tracker_key,
    run_project_scenes_worker,
)

PROJECTS_DIR = PROJECT_ROOT / "projects"  # created on demand by `new`

VEO_FORBIDDEN_WORDS = {"stroke": "pass", "strokes": "passes"}

# Exit codes shared by every command: 0 ok, 1 input error (missing/invalid input), 2 runtime failure (render, ffmpeg, services).
EXIT_OK, EXIT_INPUT, EXIT_RUNTIME = 0, 1, 2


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


def cmd_flow_cleanup(args: argparse.Namespace) -> int:
    """Backup what is on the Google Flow project, then DELETE everything there (irreversible)."""
    if not args.yes:
        emit_output(
            {
                "ok": False,
                "command": "flow-cleanup",
                "summary": "Lệnh này sao lưu media trên Google Flow rồi XOÁ TOÀN BỘ ảnh, video, tệp tải lên và thùng rác trên "
                           "flow.google.com (không hoàn tác). Chưa làm gì. Chạy lại với --yes nếu chắc chắn.",
            },
            as_json=args.json,
        )
        return EXIT_INPUT
    blocked = toolkit_guard(args, "flow-cleanup")
    if blocked is not None:
        return blocked
    init_db()
    from flow_studio_app import flow_cleanup_tool

    flow_cleanup_tool.run()
    emit_output(
        {"ok": True, "command": "flow-cleanup", "summary": "Đã chạy xong tiến trình sao lưu và dọn Google Flow (xem log ở trên).",
         "backup_dir": str(flow_cleanup_tool.CLOUD_BACKUP_DIR)},
        as_json=args.json,
    )
    return EXIT_OK


def cmd_workspace(args: argparse.Namespace) -> int:
    from flow_studio_app import workspace as ws

    as_json = getattr(args, "json", False)
    if args.ws_cmd == "init":
        info = ws.init_workspace(args.path, set_default=args.set_default)
        emit_output({"ok": True, "command": "workspace init", "summary": f"Đã khởi tạo workspace tại `{info['workspace']}`", **info}, as_json=as_json)
        return EXIT_OK
    if args.ws_cmd == "doctor":
        info = ws.doctor()
        code = info.pop("exit_code")
        emit_output({"command": "workspace doctor", "summary": "Workspace hợp lệ." if info["ok"] else "Workspace có vấn đề cần xử lý.", **info}, as_json=as_json)
        return code
    if args.ws_cmd == "migrate":
        dest = args.to or str(vf_paths.data_root())
        info = ws.migrate(args.src, dest, dry_run=args.dry_run, merge=args.merge,
                          include_chrome_profile=args.include_chrome_profile, sha256=args.sha256)
        ok = bool(info.get("ok"))
        verb = "(dry-run) sẽ sao chép" if args.dry_run else "đã sao chép"
        emit_output(
            {"command": "workspace migrate", "summary": f"Migrate {verb} {info['totals']['files']} file ({info['totals']['bytes'] // (1024 * 1024)} MB) sang `{info['dest']}`.", **info},
            as_json=as_json,
        )
        return EXIT_OK if ok else EXIT_INPUT
    return EXIT_INPUT


# ==============================================================================
# 1. `vf new <slug>` — Initialize Standardized Project Workspace
# ==============================================================================
def cmd_new(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()
    slug = normalize_slug(args.slug)
    if not slug:
        raise InputError(f"Tên dự án không hợp lệ: `{args.slug}` (chỉ dùng chữ, số, '-' và '_').")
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

    manifest = read_json((pdir / "project.json")) if (pdir / "project.json").exists() else {}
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
            "scene_count": len(read_json(plan_path).get("scenes", [])) if plan_path.exists() else 0,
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


def _rotate_via_server_or_local(account_id: Optional[int] = None) -> dict:
    """Rotate/check one account's cookies from the CLI. The per-account cross-process lock makes this safe next
    to the Web Studio keep-alive daemon and next to renders; if that account's profile is busy (rotating or
    rendering) wait up to ~2 minutes for it, then report `busy` instead of fighting for the browser."""
    res: dict = {}
    for _ in range(6):
        res = refresh_flow_cookie_session_once(user_id=1, interactive_login=False, account_id=account_id)
        if not res.get("skipped"):
            return res
        time.sleep(20)
    res["busy"] = True
    return res


# ==============================================================================
# 3. `vf flow-doctor [--json]` & `vf flow-login` & `vf flow-rotate`
# ==============================================================================
def _doctor_one(account_id: Optional[int]) -> dict:
    res = _rotate_via_server_or_local(account_id)
    acc = get_active_flow_account_for_user(1, account_id)
    cookie_count = int(res.get("cookie_count") or 0) or (acc["cookie_count"] if acc else 0)
    return {
        "account_id": acc["id"] if acc else account_id,
        "account_label": acc["label"] if acc else "",
        "google_flow_cookie_alive": bool(res.get("alive")),
        "google_flow_cookie_count": cookie_count,
        "google_flow_psidts_rotated": bool(res.get("psidts_rotated")),
        "google_flow_landed_url": res.get("landed_url", ""),
        "google_flow_title": res.get("title", ""),
        "busy": bool(res.get("busy")),
        "error": res.get("error", ""),
        "chrome_profile_dir": res.get("chrome_profile_dir") or str(profile_dir_for(acc)),
    }


def cmd_flow_doctor(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()

    el_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    elevenlabs = {
        "elevenlabs_api_key_configured": bool(el_key),
        "elevenlabs_model": os.environ.get("ELEVENLABS_MODEL_ID", "eleven_v3"),
        "elevenlabs_voice_id": os.environ.get("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB"),
    }
    login_hint = (
        "Nếu `google_flow_cookie_alive=false`, hãy chạy `python vf.py flow-login [--account N]` để đăng nhập 1 lần trong cửa sổ "
        "Chrome cố định của tài khoản đó, hoặc dán JSON Cookie mới từ Cookie-Editor vào `flow_cookies.txt` (chỉ tài khoản mặc định) "
        "rồi chạy lại `python vf.py flow-doctor`."
    )

    if getattr(args, "all", False):
        ids = list_flow_account_ids() or [None]
        accounts = [_doctor_one(i) for i in ids]
        alive_n = sum(1 for a in accounts if a["google_flow_cookie_alive"])
        ok = alive_n > 0 and bool(el_key)
        emit_output(
            {
                "ok": ok,
                "command": "flow-doctor",
                "summary": f"{alive_n}/{len(accounts)} tài khoản Google Flow đang sống.",
                "accounts": accounts,
                **elevenlabs,
                "remediation": "Sẵn sàng chạy hàng loạt." if ok else login_hint,
            },
            as_json=args.json,
        )
        return 0 if ok else 2

    one = _doctor_one(getattr(args, "account", None))
    ok = one["google_flow_cookie_alive"] and bool(el_key)
    emit_output(
        {
            "ok": ok,
            "command": "flow-doctor",
            "summary": "Khám sức khỏe Hồ Sơ Chrome Cố Định (Persistent Profile), Cookie Xoay Vòng Tự Động & ElevenLabs v3 API",
            **one,
            **elevenlabs,
            "remediation": (
                "Sẵn sàng tạo Ảnh, Video & Voice! Cookie đã được xoay vòng & lưu vào Hồ sơ cố định."
                if ok
                else ("Tài khoản đang render/bận, hãy thử lại sau." if one["busy"] else login_hint)
            ),
        },
        as_json=args.json,
    )
    return 0 if ok else 2


def cmd_flow_login(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()
    wait_sec = int(getattr(args, "timeout", 240) or 240)
    account_id = getattr(args, "account", None)
    login_acc = get_active_flow_account_for_user(1, account_id)
    profile_dir = profile_dir_for(login_acc)
    if not args.json:
        print(f"🌐 Đang mở cửa sổ Chrome Hồ Sơ Cố Định tại `{profile_dir}`...")
        print(f"👉 Bạn hãy đăng nhập Google Flow (hoặc nếu đã dán Cookie mới trong `flow_cookies.txt`, hệ thống sẽ tự nạp vào hồ sơ này). Thời gian chờ tối đa: {wait_sec}s...")
    res = refresh_flow_cookie_session_once(user_id=1, interactive_login=True, wait_login_sec=wait_sec, account_id=account_id)
    ok = bool(res.get("alive"))
    emit_output(
        {
            "ok": ok,
            "command": "flow-login",
            "summary": (
                f"Đã lưu phiên đăng nhập cố định vào `{profile_dir}` và trích xuất {res.get('cookie_count', 0)} cookie xoay vòng!"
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
                only = getattr(args, "account", None)
                for acc_id in ([only] if only else (list_flow_account_ids() or [None])):
                    res = refresh_flow_cookie_session_once(user_id=1, interactive_login=False, account_id=acc_id)
                    print(
                        f"[{res.get('checked_at', '')}] account={acc_id or 'default'} alive={res.get('alive')} | "
                        f"cookies={res.get('cookie_count', 0)} | PSIDTS={res.get('psidts_rotated', False)}"
                    )
                time.sleep(max(60, interval))
        except KeyboardInterrupt:
            return 0

    res = _rotate_via_server_or_local(getattr(args, "account", None))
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
    slug = normalize_slug(args.slug)
    if not slug:
        raise InputError(f"Tên dự án không hợp lệ: `{args.slug}` (chỉ dùng chữ, số, '-' và '_').")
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
        adata = read_json(analysis_file)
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

    data = read_json(brief_path)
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

    data = read_json(plan_path)
    scenes = data.get("scenes") or []
    errors = []
    warnings = []

    try:  # optional packaging hints from the brief; a missing/corrupt brief must not break plan validation
        brief = read_json(pdir / "01_research" / "brief.json") if (pdir / "01_research" / "brief.json").exists() else {}
    except InputError:
        brief = {}
    sheet_only_tokens = list(brief.get("sheet_only_refs") or ["sheets_ref"])
    packaging_refs = list(brief.get("packaging_ref_images") or [])

    if not scenes:
        errors.append("Danh sách `scenes` trong plan.json đang trống.")

    total_dur = 0.0
    for idx, sc in enumerate(scenes, 1):
        dur = float(sc.get("duration_sec") or 0)
        total_dur += dur
        if dur < 1.5 or dur > 8.0:
            warnings.append(f"Cảnh #{idx:02d}: duration_sec={dur}s nằm ngoài khoảng cho phép (1.5s - 8.0s).")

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

        # Warn if the prompt mentions pouch/bag/packaging but ref_img is a "sheet-only" image (no real packaging front).
        # brief.json may list `sheet_only_refs` (substrings of such image paths) and `packaging_ref_images`.
        if any(tok in ref_img for tok in sheet_only_tokens) and any(w in vid_p.lower() for w in ["pouch", "bag", "túi", "packaging", "pack"]):
            hint = f"`{packaging_refs[0]}`" if packaging_refs else "ảnh có mặt trước bao bì thật"
            warnings.append(
                f"Cảnh #{idx:02d}: Prompt nhắc tới túi/bao bì nhưng đang gắn `{ref_img}` (chỉ có xấp giấy, dễ làm AI tự bịa bao bì). Đề xuất đổi sang {hint}."
            )

    ok = len(errors) == 0
    db_pid = 0
    if ok and args.sync_db:
        from viralforge import import_plan_json_to_db
        manifest_path = pdir / "project.json"
        existing_pid = 0
        if manifest_path.exists():
            m = read_json(manifest_path)
            existing_pid = int(m.get("db_project_id") or 0)
        if existing_pid > 0 and not int(data.get("project_id") or 0):
            data["project_id"] = existing_pid
            plan_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        db_pid = import_plan_json_to_db(plan_path)
        if int(data.get("project_id") or 0) != db_pid:
            data["project_id"] = db_pid
            plan_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        if manifest_path.exists():
            m = read_json(manifest_path)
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
        m = read_json(manifest_path)
        pid = int(m.get("db_project_id") or 0)
    if pid == 0 and plan_path.exists():
        from viralforge import import_plan_json_to_db
        pid = import_plan_json_to_db(plan_path)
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


def cmd_gen(args: argparse.Namespace) -> int:
    blocked = toolkit_guard(args, "gen")
    if blocked is not None:
        return blocked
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

    worker_errors: list[str] = []
    parallel_window = max(1, int(getattr(args, "parallel_window", 5) or 5))

    def _run(scene_orders: list[int] | None, pw: int = parallel_window) -> bool:
        """Run one worker pass. False when the worker itself failed (expired login, busy/unknown account, dead
        browser...) -- a pass that skips already-existing scenes must not be reported as a success then."""
        tracker = get_user_tracker(tracker_key(1, None if step == "voice" else getattr(args, "account", None)))
        tracker.status = "idle"
        cmd_generate(
            argparse.Namespace(
                project_id=pid,
                step=step,
                scenes=",".join(str(n) for n in scene_orders) if scene_orders else args.scenes,
                with_first_frame_images=False,
                account_id=getattr(args, "account", None),
                parallel_window=pw,
                parallel_accounts=not getattr(args, "no_parallel_accounts", False),
            )
        )
        if tracker.status == "error":
            worker_errors.append(next((ln for ln in reversed(tracker.logs) if "❌" in ln or "⚠️" in ln), "Worker Google Flow báo lỗi."))
            return False
        return True

    missing: list[int] = []
    batch_size = max(0, int(getattr(args, "batch_size", 0) or 0))
    usable_accounts = list_flow_account_ids() if (step in ("image", "video") and getattr(args, "account", None) is None) else []
    multi_account_sharding = len(usable_accounts) > 1 and not getattr(args, "no_parallel_accounts", False)

    if step in ("image", "video") and batch_size > 0 and not multi_account_sharding:
        # Short browser sessions: each batch runs up to `parallel_window` scenes concurrently in one fresh Chrome session.
        effective_batch = max(batch_size, parallel_window)
        orders = _selected_scene_orders(pid, args.scenes)
        healthy = True
        for i in range(0, len(orders), effective_batch):
            healthy = _run(orders[i:i + effective_batch], pw=parallel_window)
            _sync_storage_to_project_folder(slug, pid)
            if not healthy:
                break  # expired login / busy account: the remaining batches would fail the same way
        # Flow sometimes silently drops a render: retry any remaining missing scenes in a wave.
        if healthy:
            still_missing = _missing_scene_orders(pid, orders, step)
            if still_missing:
                _run(still_missing, pw=min(parallel_window, len(still_missing)))
        _sync_storage_to_project_folder(slug, pid)
        missing = _missing_scene_orders(pid, orders, step)
    elif step in ("image", "video") and multi_account_sharding:
        # Multi-account sharding: split all target scenes across all idle Flow accounts concurrently!
        orders = _selected_scene_orders(pid, args.scenes)
        healthy = _run(orders, pw=parallel_window)
        _sync_storage_to_project_folder(slug, pid)
        if healthy:
            still_missing = _missing_scene_orders(pid, orders, step)
            if still_missing:
                _run(still_missing, pw=min(parallel_window, len(still_missing)))
                _sync_storage_to_project_folder(slug, pid)
        missing = _missing_scene_orders(pid, orders, step)
    else:
        _run(None, pw=parallel_window)
        _sync_storage_to_project_folder(slug, pid)

    ok = not missing and not worker_errors
    emit_output(
        {
            "ok": ok,
            "command": "gen",
            "summary": (
                f"Đã thực thi xong bước `{args.step}` cho dự án `projects/{slug}/`"
                if ok
                else (
                    f"Worker Google Flow dừng vì lỗi: {worker_errors[-1]}"
                    if worker_errors
                    else f"Chưa tạo được cảnh {missing} sau khi đã tự thử lại. Nếu vẫn lỗi, hãy đơn giản hoá "
                         f"`video_prompt` của cảnh đó (Flow có thể âm thầm lọc prompt) rồi chạy "
                         f"`python vf.py retry {slug} --scenes {','.join(map(str, missing))} --video-prompt \"...\"`."
                )
            ),
            "missing_scenes": missing,
            "worker_errors": worker_errors,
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
    blocked = toolkit_guard(args, "edit")
    if blocked is not None:
        return blocked
    load_dotenv_file()
    init_db()
    slug = args.slug.strip().lower()
    pid = _ensure_synced_db_project(slug)
    if pid <= 0:
        emit_output({"ok": False, "command": "edit", "summary": f"Chưa có dự án `{slug}` trong DB."}, as_json=args.json)
        return 1

    from viralforge import cmd_postprod
    post = cmd_postprod(argparse.Namespace(project_id=pid, speed=args.speed)) or {}
    _sync_storage_to_project_folder(slug, pid)
    pdir = get_project_dir(slug)
    merged_ok = bool(post.get("merged"))
    emit_output(
        {
            "ok": merged_ok,
            "command": "edit",
            "summary": (
                f"Đã hoàn tất hậu kỳ {args.speed:.2f}x & xuất gói `short-video-kit` tại `projects/{slug}/04_edit/`"
                if merged_ok
                else f"Không tạo được `merged_master.mp4` cho `{slug}`: kiểm tra clip từng cảnh (`vf status {slug}`) và ffmpeg."
            ),
            "merged_master_mp4": str(pdir / "04_edit" / "merged_master.mp4"),
            "edit_plan_md": str(pdir / "02_plan" / "edit-plan.md"),
            "plan_to_project": post.get("plan_to_project", {}),
            "issues": post.get("issues", []),
        },
        as_json=args.json,
    )
    return 0 if merged_ok else EXIT_RUNTIME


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
    blocked = toolkit_guard(args, "retry")
    if blocked is not None:
        return blocked
    load_dotenv_file()
    init_db()
    slug = args.slug.strip().lower()
    pdir = get_project_dir(slug)
    plan_path = pdir / "02_plan" / "plan.json"

    wanted_orders = [int(x.strip()) for x in (args.scenes or "").split(",") if x.strip().isdigit()]
    if not wanted_orders:
        emit_output({"ok": False, "command": "retry", "summary": "Vui lòng chỉ định số thứ tự cảnh cần tạo lại qua `--scenes <N>` (VD: `--scenes 4`)."}, as_json=args.json)
        return EXIT_INPUT

    if args.ref and not (PROJECT_ROOT / args.ref.strip()).exists():
        emit_output(
            {"ok": False, "command": "retry", "summary": f"File ảnh tham chiếu `--ref {args.ref}` không tồn tại; chưa thay đổi gì."},
            as_json=args.json,
        )
        return EXIT_INPUT

    # 1. If plan.json exists, update ref_image_relpath / video_prompt / image_prompt for the target scenes
    pid = _ensure_synced_db_project(slug)
    if plan_path.exists():
        plan_data = read_json(plan_path)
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

    parallel_window = max(1, int(getattr(args, "parallel_window", 5) or 5))
    print(
        f"🔄 [RETRY PIPELINE] Đang tạo lại Cảnh {wanted_orders} của Dự án #{pid} (`{slug}`) "
        f"với ảnh tham chiếu chuẩn (Song song: {parallel_window} cảnh/đợt)..."
    )
    retry_tracker = get_user_tracker(tracker_key(1, getattr(args, "account", None)))
    retry_tracker.status = "idle"
    run_project_scenes_worker(
        user_id=1,
        project_id=pid,
        scene_ids=scene_ids,
        gen_mode="video",
        use_first_frame=False,  # Force attaching the real product reference image (`ref_image_relpath`)!
        force_regenerate=True,
        account_id=getattr(args, "account", None),
        parallel_window=parallel_window,
    )

    # A failed or incomplete render must stop here: no voice re-mux, no post-production, a non-zero exit code.
    worker_error = ""
    if retry_tracker.status == "error":
        worker_error = next((ln for ln in reversed(retry_tracker.logs) if "❌" in ln or "⚠️" in ln), "Worker Google Flow báo lỗi.")
    still_missing = _missing_scene_orders(pid, wanted_orders, "video")
    if worker_error or still_missing:
        _sync_storage_to_project_folder(slug, pid)
        emit_output(
            {
                "ok": False,
                "command": "retry",
                "summary": (
                    f"Worker Google Flow dừng vì lỗi: {worker_error}" if worker_error
                    else f"Chưa tạo lại được cảnh {still_missing}. Hãy đơn giản hoá `--video-prompt` rồi chạy lại `retry`."
                ),
                "retried_scenes": wanted_orders,
                "missing_scenes": still_missing,
                "worker_errors": [worker_error] if worker_error else [],
            },
            as_json=args.json,
        )
        return EXIT_RUNTIME

    # Re-mux existing fitted ElevenLabs v3 voiceover into the newly regenerated scene clip(s) and re-assemble master video
    from viralforge import cmd_postprod
    spd = float(args.speed or 1.55)
    warnings: list[str] = []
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
                try:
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
                except (subprocess.CalledProcessError, OSError) as exc:
                    detail = " ".join((getattr(exc, "stderr", b"") or b"").decode("utf-8", "replace").split())[-300:] or str(exc)
                    warnings.append(f"Cảnh #{od:02d}: ffmpeg không ghép được giọng đọc vào clip mới ({detail}); giữ clip không tiếng.")

    post = cmd_postprod(argparse.Namespace(project_id=pid, speed=spd)) or {}
    _sync_storage_to_project_folder(slug, pid)
    warnings.extend(post.get("issues", []))
    merged_ok = bool(post.get("merged"))

    emit_output(
        {
            "ok": merged_ok,
            "command": "retry",
            "summary": (
                f"Đã tạo lại thành công Cảnh {wanted_orders}, ghép lại giọng đọc ElevenLabs v3 và cập nhật `merged_master.mp4`!"
                if merged_ok
                else f"Đã tạo lại Cảnh {wanted_orders} nhưng không ghép được `merged_master.mp4` (xem `warnings`)."
            ),
            "retried_scenes": wanted_orders,
            "new_first_frames": [str(pdir / "03_assets" / "images" / f"scene_{od:02d}_first_frame.jpg") for od in wanted_orders],
            "merged_master_mp4": str(pdir / "04_edit" / "merged_master.mp4"),
            "warnings": warnings,
        },
        as_json=args.json,
    )
    return 0 if merged_ok else EXIT_RUNTIME


# ==============================================================================
# 8. `vf flow-accounts list|add` & `vf batch <slug...>` — several Flow accounts rendering in parallel
# ==============================================================================
def cmd_flow_accounts(args: argparse.Namespace) -> int:
    load_dotenv_file()
    init_db()
    conn = get_db()
    if args.action == "add":
        label = args.label.strip() or "Google Flow ULTRA (tài khoản mới)"
        cur = conn.execute(
            """INSERT INTO flow_accounts
               (owner_user_id, label, project_url, cookies_raw, cookie_count, is_shared, headless, status, updated_at)
               VALUES (1, ?, ?, '', 0, 1, ?, 'empty', ?)""",
            (label, args.project_url.strip() or "https://flow.google.com", 0 if args.visible else 1, time.time()),
        )
        conn.commit()
        new_id = cur.lastrowid
        acc = dict(conn.execute("SELECT * FROM flow_accounts WHERE id = ?", (new_id,)).fetchone())
        conn.close()
        emit_output(
            {
                "ok": True,
                "command": "flow-accounts",
                "summary": f"Đã tạo tài khoản Flow #{new_id}. Chạy `python vf.py flow-login --account {new_id}` để đăng nhập 1 lần trong Chrome riêng của tài khoản này.",
                "account_id": new_id,
                "chrome_profile_dir": str(profile_dir_for(acc)),
            },
            as_json=args.json,
        )
        return 0

    rows = [dict(r) for r in conn.execute("SELECT * FROM flow_accounts ORDER BY id ASC").fetchall()]
    conn.close()
    accounts = [
        {
            "id": r["id"],
            "label": r["label"],
            "status": r["status"],
            "cookie_count": r["cookie_count"],
            "headless": bool(r["headless"]),
            "chrome_profile_dir": str(profile_dir_for(r)),
            "busy": flow_browser_busy(str(r["id"])),
        }
        for r in rows
    ]
    emit_output({"ok": True, "command": "flow-accounts", "summary": f"{len(accounts)} tài khoản Google Flow.", "accounts": accounts}, as_json=args.json)
    return 0


def _last_json(text: str) -> dict:
    """The last top-level JSON object printed by a `vf.py ... --json` subprocess (progress lines precede it)."""
    idx = text.rfind("\n{\n")
    for cand in ([text[idx + 1:]] if idx >= 0 else []) + [text]:
        try:
            data = json.loads(cand)
            return data if isinstance(data, dict) else {}
        except Exception:
            continue
    return {}


def cmd_batch(args: argparse.Namespace) -> int:
    blocked = toolkit_guard(args, "batch")
    if blocked is not None:
        return blocked
    load_dotenv_file()
    init_db()
    slugs = [s.strip().lower() for s in args.slugs if s.strip()]
    missing_plans = [s for s in slugs if not (get_project_dir(s) / "02_plan" / "plan.json").exists()]
    if missing_plans:
        emit_output({"ok": False, "command": "batch", "summary": f"Thiếu `02_plan/plan.json` cho: {missing_plans}"}, as_json=args.json)
        return 1

    wanted = [int(x) for x in args.accounts.split(",") if x.strip().isdigit()]
    usable = list_flow_account_ids()
    accounts = [a for a in wanted if a in usable] if wanted else usable
    if not accounts:
        emit_output(
            {"ok": False, "command": "batch", "summary": "Không có tài khoản Google Flow khả dụng (cần cookie). Chạy `vf.py flow-accounts list` / `flow-login --account N`."},
            as_json=args.json,
        )
        return 1

    if args.dry_run:
        plan = {str(a): slugs[i::len(accounts)] for i, a in enumerate(accounts)}
        emit_output({"ok": True, "command": "batch", "summary": f"{len(slugs)} dự án trên {len(accounts)} tài khoản (dry-run).", "initial_assignment": plan}, as_json=args.json)
        return 0

    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    if vf_paths.get_resolution().mode == "workspace":
        env[vf_paths.ENV_WORKSPACE] = str(PROJECT_ROOT)  # children must use the same workspace

    def runner(slug: str, acc_id: int) -> dict:
        t0 = time.time()
        print(f"▶️  [batch] `{slug}` bắt đầu trên tài khoản #{acc_id}", flush=True)
        gen = subprocess.run(
            [sys.executable, str(TOOLKIT_ROOT / "vf.py"), "gen", slug, "--step", args.step, "--account", str(acc_id),
             "--batch-size", str(args.batch_size), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(PROJECT_ROOT), env=env,
        )
        info = _last_json(gen.stdout)
        res: dict = {"ok": gen.returncode == 0, "summary": info.get("summary", ""), "missing_scenes": info.get("missing_scenes", [])}
        if res["ok"] and args.step == "videos" and not args.no_edit:
            ed = subprocess.run(
                [sys.executable, str(TOOLKIT_ROOT / "vf.py"), "edit", slug, "--speed", str(args.speed), "--json"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(PROJECT_ROOT), env=env,
            )
            res["ok"] = ed.returncode == 0
            res["master"] = str(get_project_dir(slug) / "04_edit" / "merged_master.mp4") if res["ok"] else ""
        res["seconds"] = int(time.time() - t0)
        print(f"{'✅' if res['ok'] else '❌'} [batch] `{slug}` trên tài khoản #{acc_id}: {res['seconds']}s {res.get('summary', '')}", flush=True)
        return res

    t_all = time.time()
    results = run_batch(slugs, accounts, runner)
    done = [s for s, r in results.items() if r.get("ok")]
    failed = [s for s, r in results.items() if not r.get("ok")]
    emit_output(
        {
            "ok": not failed,
            "command": "batch",
            "summary": f"Xong {len(done)}/{len(slugs)} dự án trên {len(accounts)} tài khoản trong {int(time.time() - t_all)}s." + (f" Lỗi: {failed}" if failed else ""),
            "results": results,
        },
        as_json=args.json,
    )
    return 0 if not failed else 2


def main() -> None:
    parser = argparse.ArgumentParser(description="vf — Unified Agent-Driven CLI for ViralForge AI Video")
    parser.add_argument("--workspace", type=str, default=None, help="Workspace folder (outside the repo) that holds all data; default: $VF_WORKSPACE, or a workspace.json found upwards from the current folder")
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
    p_doc.add_argument("--account", type=int, default=None, help="Flow account id (default: the default account)")
    p_doc.add_argument("--all", action="store_true", help="Check every usable Flow account")
    p_doc.add_argument("--json", action="store_true")

    p_log = sub.add_parser("flow-login", help="Open persistent Chrome profile window to log in to Google Flow once permanently")
    p_log.add_argument("--timeout", type=int, default=240, help="Max seconds to wait for login completion")
    p_log.add_argument("--account", type=int, default=None, help="Flow account id whose own Chrome profile to log in (default: default account)")
    p_log.add_argument("--json", action="store_true")

    p_rot = sub.add_parser("flow-rotate", help="Immediately rotate & refresh Google Flow cookies using persistent Chrome profile")
    p_rot.add_argument("--daemon-interval", type=int, default=0, help="If >0, run continuous keep-alive rotation loop every N seconds")
    p_rot.add_argument("--account", type=int, default=None, help="Rotate only this Flow account (default: default account; the daemon loop covers all)")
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
    p_pv.add_argument("--sync-db", action=argparse.BooleanOptionalAction, default=True, help="Sync plan.json into the Studio DB (default: on; use --no-sync-db to validate only)")
    p_pv.add_argument("--json", action="store_true")

    p_gen = sub.add_parser("gen", help="Run generation step: images | videos | voice | all")
    p_gen.add_argument("slug", type=str)
    p_gen.add_argument("--step", choices=["images", "image", "videos", "video", "voice", "both", "all"], default="all")
    p_gen.add_argument("--scenes", type=str, default="")
    p_gen.add_argument("--batch-size", type=int, default=5, help="Số cảnh mỗi phiên trình duyệt khi tạo ảnh/video (0 = một phiên duy nhất)")
    p_gen.add_argument("--parallel-window", type=int, default=5, help="Số cảnh gửi tạo song song cùng lúc trên Google Flow trong 1 đợt (mặc định: 5, đặt 1 nếu muốn tuần tự)")
    p_gen.add_argument("--no-parallel-accounts", action="store_true", help="Tắt tự động chia cảnh của 1 dự án qua nhiều tài khoản Flow song song")
    p_gen.add_argument("--account", type=int, default=None, help="Render with this Flow account (own Chrome profile); default: default account")
    p_gen.add_argument("--allow-dirty", action="store_true", help="Developers only: run even if tracked toolkit files are modified")
    p_gen.add_argument("--json", action="store_true")

    p_ed = sub.add_parser("edit", help="Assemble 1.55x voiced master video & export short-video-kit project")
    p_ed.add_argument("slug", type=str)
    p_ed.add_argument("--speed", type=float, default=1.55)
    p_ed.add_argument("--allow-dirty", action="store_true", help="Developers only: run even if tracked toolkit files are modified")
    p_ed.add_argument("--json", action="store_true")

    p_rt = sub.add_parser("retry", help="Force-regenerate specific scene(s) with updated product reference image & prompt, then re-mux voice & master video")
    p_rt.add_argument("slug", type=str)
    p_rt.add_argument("--scenes", type=str, required=True, help="Comma-separated scene orders to retry (e.g. '4' or '3,4')")
    p_rt.add_argument("--ref", type=str, default="", help="Optional new reference product image relpath (e.g. 'reference/product_front.png')")
    p_rt.add_argument("--video-prompt", type=str, default="", help="Optional updated video prompt")
    p_rt.add_argument("--image-prompt", type=str, default="", help="Optional updated image prompt")
    p_rt.add_argument("--speed", type=float, default=1.55)
    p_rt.add_argument("--parallel-window", type=int, default=5, help="Số cảnh retry gửi song song cùng lúc trên Google Flow (mặc định: 5)")
    p_rt.add_argument("--account", type=int, default=None, help="Render with this Flow account (default: default account)")
    p_rt.add_argument("--allow-dirty", action="store_true", help="Developers only: run even if tracked toolkit files are modified")
    p_rt.add_argument("--json", action="store_true")

    p_fa = sub.add_parser("flow-accounts", help="List / add Google Flow accounts (each gets its own persistent Chrome profile)")
    p_fa.add_argument("action", choices=["list", "add"])
    p_fa.add_argument("--label", type=str, default="")
    p_fa.add_argument("--project-url", type=str, default="https://flow.google.com")
    p_fa.add_argument("--visible", action="store_true", help="Run this account's Chrome visibly (default: headless)")
    p_fa.add_argument("--json", action="store_true")

    p_ba = sub.add_parser("batch", help="Render many projects in parallel across several Flow accounts (one project per account at a time)")
    p_ba.add_argument("slugs", nargs="+", help="Project slugs (each needs a validated 02_plan/plan.json)")
    p_ba.add_argument("--accounts", type=str, default="", help="Comma-separated Flow account ids (default: every usable account)")
    p_ba.add_argument("--step", choices=["images", "videos"], default="videos")
    p_ba.add_argument("--batch-size", type=int, default=5)
    p_ba.add_argument("--no-edit", action="store_true", help="Skip `vf.py edit` (master video) after rendering")
    p_ba.add_argument("--speed", type=float, default=1.55)
    p_ba.add_argument("--dry-run", action="store_true", help="Only print which accounts/projects would run")
    p_ba.add_argument("--allow-dirty", action="store_true", help="Developers only: run even if tracked toolkit files are modified")
    p_ba.add_argument("--json", action="store_true")

    p_cl = sub.add_parser("flow-cleanup", help="DANGEROUS: back up then delete ALL media on the Google Flow project (needs --yes)")
    p_cl.add_argument("--yes", action="store_true", help="Confirm the irreversible deletion")
    p_cl.add_argument("--allow-dirty", action="store_true", help="Developers only: run even if tracked toolkit files are modified")
    p_cl.add_argument("--json", action="store_true")

    p_ws = sub.add_parser("workspace", help="Create / inspect / migrate the workspace folder that holds all data (outside the repo)")
    ws_sub = p_ws.add_subparsers(dest="ws_cmd", required=True)
    w_init = ws_sub.add_parser("init", help="Create a workspace folder with AGENTS.md, .env, vf.cmd, ...")
    w_init.add_argument("path", type=str)
    w_init.add_argument("--set-default", action="store_true", help="Also remember it in ~/.viralforge/workspace")
    w_init.add_argument("--json", action="store_true")
    w_doc = ws_sub.add_parser("doctor", help="Check workspace, toolkit cleanliness, ffmpeg, Chrome, .env (never prints secret values)")
    w_doc.add_argument("--json", action="store_true")
    w_mig = ws_sub.add_parser("migrate", help="COPY data of an old in-repo layout into the workspace (source is never modified)")
    w_mig.add_argument("--from", dest="src", type=str, required=True, help="Old repo folder that still holds projects/, flow_studio.db, ...")
    w_mig.add_argument("--to", type=str, default=None, help="Destination workspace (default: the active workspace)")
    w_mig.add_argument("--dry-run", action="store_true")
    w_mig.add_argument("--merge", action="store_true", help="Only add files that do not exist yet in the destination")
    w_mig.add_argument("--include-chrome-profile", action="store_true", help="Also copy studio_storage/chrome_flow_profile* (logins may not survive a copy)")
    w_mig.add_argument("--sha256", action="store_true", help="Verify every copied tree with SHA-256 (slower)")
    w_mig.add_argument("--json", action="store_true")

    args = parser.parse_args()
    handlers = {
        "new": cmd_new, "status": cmd_status, "flow-doctor": cmd_flow_doctor, "flow-login": cmd_flow_login,
        "flow-rotate": cmd_flow_rotate, "research-add": cmd_research_add, "brief-validate": cmd_brief_validate,
        "plan-validate": cmd_plan_validate, "gen": cmd_gen, "edit": cmd_edit, "retry": cmd_retry,
        "flow-accounts": cmd_flow_accounts, "batch": cmd_batch, "workspace": cmd_workspace, "flow-cleanup": cmd_flow_cleanup,
    }
    try:
        code = handlers[args.cmd](args)
    except (InputError, vf_paths.WorkspaceError) as exc:
        emit_output({"ok": False, "command": args.cmd, "summary": str(exc)}, as_json=getattr(args, "json", False))
        code = EXIT_INPUT
    sys.exit(code)


if __name__ == "__main__":
    main()
