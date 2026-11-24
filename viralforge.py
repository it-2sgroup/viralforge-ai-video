#!/usr/bin/env python3
"""
==============================================================================
🚀 VIRALFORGE AI VIDEO — UNIFIED AGENT-DRIVEN PIPELINE CLI (viralforge.py)
==============================================================================
Designed specifically to be orchestrated by AI Coding Agents (Claude Code,
Antigravity, Cursor, Codex) WITHOUT requiring an external LLM API key.
The Agent itself acts as the "Creative Director & Visual Analyst" by inspecting
the extracted keyframes, transcripts, and structured JSON/Markdown briefs,
then feeding its crafted prompts and expressive scripts directly into the
deterministic execution stages.

4-STAGE UNIFIED PIPELINE:
  [STAGE 1] RESEARCH & DECONSTRUCT (`research-niche` | `analyze-url`)
    - Flow 1A (`research-niche`): Cross-platform viral research across TikTok VN,
      Douyin (抖音), Facebook Reels, YouTube Shorts, Instagram Reels, Xiaohongshu,
      Shopee Video & Web Articles -> Generates `01_viral_content_brief.json` & `.md`.
    - Flow 1B (`analyze-url`): Downloads 1 or more reference videos (TikTok, FB Reels,
      Douyin, Shorts, IG Reels), performs shot/cut/camera/audio/Whisper-STT
      deconstruction, and extracts high-res Golden Keyframes (`keyframes/kf_scene_01.jpg`..`kf_scene_NN.jpg`)
      plus a 3x3 contact sheet (`keyframes/contact_sheet.jpg`) so the AI Agent
      can visually read the frames (`read_file`) and craft 1:1 scene prompts.

  [STAGE 2] PROJECT PLAN DESIGN (`plan`)
    - Exports or imports a single unified `project_plan.json` (and syncs with
      `flow_studio.db` for the Web Studio UI at `http://localhost:8765/`).
    - Enforces:
      * `[CONSISTENCY LOCK: ...]` across every scene's `image_prompt` & `video_prompt`
      * Veo filter sanitizer (auto-replaces words like `"stroke"` -> `"pass"`)
      * Product Reference Image (`ref_image_relpath`) per scene
      * ElevenLabs v3 expressive audio tags (`[excited gasp]`, `[exclaims]`, `[chuckles]`, `[shouting]`...)

  [STAGE 3] SEQUENTIAL AI GENERATION (`generate`)
    - Step 3.1 (`--step image`): Generates First-Frame Images on Google Flow (`Nano Banana 2.1`, 0 credits)
    - Step 3.2 (`--step video`): Generates 9:16 Videos on Google Flow (`Omni 1.2 Flash` / Veo 720p)
      with locked model + attached Reference Image / First-Frame
    - Step 3.3 (`--step voice`): Calls ElevenLabs v3 (`eleven_v3`) TTS API with expressive tags,
      trims silence, and time-fits each line to its exact scene duration (`-14 LUFS`)

  [STAGE 4] POST-PRODUCTION & SHORT-VIDEO-KIT EDITING (`postprod`)
    - Accelerates video clips to `1.55x` (`1.5x-1.6x`), muxes fitted ElevenLabs v3 voiceover,
      assembles `merged_master.mp4`, and exports a complete `short-video-kit` package
      (`edit-plan.md` + `project.json` + `clips/shot_01.mp4..shot_NN.mp4` + `voice.mp3`)
      validated against `pacing_checker.py`.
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

sys.dont_write_bytecode = True  # until vf_boot has pointed the bytecode cache at the workspace
import time
from pathlib import Path
from typing import Dict, List, Optional

TOOLKIT_ROOT = Path(__file__).resolve().parent  # the code (this repository); data lives in the workspace
sys.path.insert(0, str(TOOLKIT_ROOT))

import vf_boot  # noqa: E402

vf_boot.configure(sys.argv)  # honours --workspace / VF_WORKSPACE, keeps bytecode out of the repo

from flow_studio_app.console import ensure_utf8_streams  # noqa: E402

ensure_utf8_streams()

from flow_studio_app.database import MEDIA_STORAGE_DIR, PROJECT_ROOT, get_db, init_db, load_dotenv_file
from flow_studio_app.flow_worker import (
    _ensure_expressive_tags,
    assemble_project_video,
    run_cleanup_flow_cloud_worker,
    run_elevenlabs_voice_worker,
    run_project_scenes_worker,
)
from flow_studio_app.genre_templates import build_default_style_bible, build_dynamic_scenes
from viral_cloner.deconstructor import KIT_ROOT, deconstruct_single_video, get_python_executable
from viral_cloner.harvester import collect_videos_from_inputs
from viral_cloner.keyword_engine import expand_idea, save_research_profile


# Words that trigger silent hangs on Google Flow Veo prompt filters
VEO_UNSAFE_WORD_MAP = {
    r"\bstroke\b": "pass",
    r"\bstrokes\b": "passes",
}


def sanitize_veo_prompt(prompt: str) -> str:
    out = (prompt or "").strip()
    for pat, repl in VEO_UNSAFE_WORD_MAP.items():
        out = re.sub(pat, repl, out, flags=re.IGNORECASE)
    return out


# ==============================================================================
# STAGE 1A: MULTI-PLATFORM VIRAL NICHE RESEARCH (When user has no specific URL)
# ==============================================================================
def cmd_research_niche(args: argparse.Namespace) -> None:
    load_dotenv_file()
    init_db()

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    usps = [u.strip() for u in (args.usps or "").split("|") if u.strip()]

    print(f"🔎 [STAGE 1A] Đang nghiên cứu Content Viral đa nền tảng cho mảng/sản phẩm: '{args.idea}'...")
    profile = expand_idea(args.idea, custom_usps=usps)
    save_research_profile(profile, out_dir)

    # Expand search URLs to 7 platforms: TikTok VN, Douyin, Facebook Reels, YouTube Shorts, Xiaohongshu, Shopee Video, Web
    import urllib.parse
    q_vi = urllib.parse.quote(profile.idea)
    q_zh = urllib.parse.quote(profile.product_name_zh)
    q_en = urllib.parse.quote(profile.product_name_en)

    multi_platform_hubs = {
        "tiktok_vn": profile.search_urls.get("tiktok_vi", []),
        "douyin_cn": profile.search_urls.get("douyin_zh", []),
        "facebook_reels": [
            f"https://www.facebook.com/search/videos/?q={q_vi}%20review",
            f"https://www.facebook.com/reels/search/?q={q_vi}",
        ],
        "youtube_shorts": [
            f"https://www.youtube.com/results?search_query={q_vi}+#shorts",
            f"https://www.youtube.com/results?search_query={q_en}+review+#shorts",
        ],
        "xiaohongshu_red": [
            f"https://www.xiaohongshu.com/search_result?keyword={q_zh}",
        ],
        "google_web_trends": [
            f"https://www.google.com/search?q={q_vi}+review+tiktok+viral",
        ],
    }

    brief_data = {
        "stage": "01_VIRAL_CONTENT_BRIEF",
        "mode": "niche_discovery",
        "idea": profile.idea,
        "category": profile.category,
        "product_name_vi": profile.product_name_vi,
        "product_name_zh": profile.product_name_zh,
        "product_name_en": profile.product_name_en,
        "usps": profile.usps,
        "pain_points": profile.pain_points,
        "visual_triggers": profile.visual_triggers,
        "visual_anchors": profile.visual_anchors,
        "multi_platform_search_urls": multi_platform_hubs,
        "recommended_viral_structures": [
            {
                "structure_id": "mirror-result-first-ugc",
                "name_vi": "Mở đầu bằng Kết Quả Hoàn Hảo (Mirror Result Hook) -> Giải Phẫu Cơ Chế 5 Giây -> Demo Thực Tế -> Lifestyle Chốt Đơn",
                "recommended_scenes": 9,
                "recommended_duration_sec": 37.5,
                "recommended_speed": 1.55,
            },
            {
                "structure_id": "extreme-stain-transformation",
                "name_vi": "Cận Cảnh Vết Bẩn Nặng -> 1 Đường Kéo Sạch Bóng -> Thử Nghiệm Hòa Tan -> Kiểm Chứng Khăn Giấy Trắng",
                "recommended_scenes": 9,
                "recommended_duration_sec": 36.0,
                "recommended_speed": 1.55,
            },
            {
                "structure_id": "ai-reverse-loop-4-scenes",
                "name_vi": "Video Ngắn 4 Cảnh (20s) Mở Cửa Phòng Sạch Bóng -> Macro Độ Bóng -> Thả Viên Sủi -> Kéo Chia Đôi Màn Hình",
                "recommended_scenes": 4,
                "recommended_duration_sec": 20.0,
                "recommended_speed": 1.50,
            },
        ],
        "agent_next_step_instructions": (
            "AI Agent: Hãy đọc file này (`01_viral_content_brief.json`), kết hợp với hình ảnh sản phẩm của người dùng "
            "(hoặc tìm thêm trên web bằng công cụ search_web/browser nếu cần), sau đó chạy lệnh "
            "`python viralforge.py plan --from-brief ...` hoặc tạo trực tiếp `project_plan.json` cho Giai đoạn 2."
        ),
    }

    brief_json = out_dir / "01_viral_content_brief.json"
    brief_md = out_dir / "01_viral_content_brief.md"
    brief_json.write_text(json.dumps(brief_data, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        f"# 📋 HỒ SƠ NGHIÊN CỨU & BRIEF CONTENT VIRAL ĐA NỀN TẢNG — {profile.product_name_vi}",
        "",
        f"- **Ý tưởng gốc:** `{profile.idea}` | **Danh mục:** `{profile.category}`",
        f"- **Tên sản phẩm (VN):** {profile.product_name_vi}",
        f"- **Từ khóa Douyin (抖音):** `{profile.product_name_zh}` | **Global:** `{profile.product_name_en}`",
        "",
        "## 1. Nỗi Đau Khách Hàng (Customer Pain Points)",
        *[f"- ❌ {p}" for p in profile.pain_points],
        "",
        "## 2. Điểm Nổ Thị Giác Giữ Chân 3 Giây Đầu (Visual Triggers)",
        *[f"- ⚡ {v}" for v in profile.visual_triggers],
        "",
        "## 3. Khóa Đồng Nhất Hình Ảnh (`[CONSISTENCY LOCK]` Visual Anchors)",
        f"- **Product Anchor:** `{profile.visual_anchors.get('product_anchor', '')}`",
        f"- **Environment Anchor:** `{profile.visual_anchors.get('environment_anchor', '')}`",
        f"- **Character Anchor:** `{profile.visual_anchors.get('character_anchor', '')}`",
        f"- **Camera Style:** `{profile.visual_anchors.get('camera_style', '')}`",
        "",
        "## 4. Link Tìm Kiếm Video Viral Trên 6 Nền Tảng",
    ]
    for plat, ulist in multi_platform_hubs.items():
        md_lines.append(f"### 🌐 {plat.upper()}")
        for u in ulist[:4]:
            md_lines.append(f"- {u}")
    brief_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(f"✅ [STAGE 1A HOÀN TẤT] Đã xuất Content Brief tại:\n   - {brief_json}\n   - {brief_md}")


# ==============================================================================
# STAGE 1B: VIRAL VIDEO URL DECONSTRUCTION & GOLDEN KEYFRAME EXTRACTION
# ==============================================================================
def build_contact_sheet(kf_dir: Path, out_path: Path, count: int, cols: int = 3) -> bool:
    """Tile keyframe_01.jpg .. keyframe_NN.jpg into one grid image. Uses ffmpeg's numbered-sequence reader
    (`keyframe_%02d.jpg`), which works on Windows, unlike `-pattern_type glob`. Returns True when the sheet exists."""
    if count <= 0 or not (kf_dir / "keyframe_01.jpg").exists():
        return False
    rows = (count + cols - 1) // cols
    try:
        res = subprocess.run(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-framerate", "1", "-start_number", "1", "-i", str(kf_dir / "keyframe_%02d.jpg"),
                "-vf", f"scale=360:640,tile={cols}x{rows}:padding=8:color=black",
                "-frames:v", "1", "-q:v", "3", str(out_path),
            ],
            capture_output=True,
        )
    except OSError:
        return False
    return res.returncode == 0 and out_path.exists()


def cmd_analyze_url(args: argparse.Namespace) -> None:
    load_dotenv_file()
    init_db()

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    dl_dir = out_dir / "downloaded_videos"
    kf_dir = out_dir / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)

    raw_urls = [u.strip() for u in (args.urls or []) if u.strip()]
    video_files = [v.strip() for v in (args.videos or []) if v.strip()]

    print(f"🎬 [STAGE 1B] Đang tải và giải phẫu video mẫu ({len(raw_urls)} URL, {len(video_files)} file)...")
    cands = collect_videos_from_inputs(
        video_files=video_files if video_files else None,
        urls=raw_urls if raw_urls else None,
        download_dir=dl_dir,
        top_k=max(1, len(raw_urls) + len(video_files)),
    )
    if not cands:
        print("❌ Không tải hoặc tìm thấy video mẫu nào. Hãy kiểm tra lại link hoặc đường dẫn file .mp4!")
        sys.exit(1)

    primary = cands[0]
    print(f"✅ Đã nạp video mẫu: {Path(primary.file_path).name} ({primary.duration_sec}s, {primary.width}x{primary.height})")
    dec = deconstruct_single_video(primary, out_dir=out_dir, whisper_lang="auto")

    # Merge ultra-short micro-cuts (< 1.3s) into target scene count (default 9 scenes for 35-40s video)
    target_scenes = int(args.scenes or 9)
    raw_shots = [s.to_dict() for s in dec.shots]

    merged_shots: List[dict] = []
    if len(raw_shots) >= target_scenes:
        # Group shots proportionally into `target_scenes` golden beats
        chunk_size = len(raw_shots) / float(target_scenes)
        for i in range(target_scenes):
            s_idx = int(round(i * chunk_size))
            e_idx = min(len(raw_shots) - 1, max(s_idx, int(round((i + 1) * chunk_size)) - 1))
            group = raw_shots[s_idx : e_idx + 1]
            start_t = float(group[0]["start"])
            end_t = float(group[-1]["end"])
            spoken = " ".join(g.get("spoken_text", "").strip() for g in group if g.get("spoken_text", "").strip()).strip()
            merged_shots.append({
                "scene_order": i + 1,
                "source_start_sec": round(start_t, 2),
                "source_end_sec": round(end_t, 2),
                "source_duration_sec": round(end_t - start_t, 2),
                "mid_timestamp_sec": round((start_t + end_t) / 2.0, 2),
                "narrative_role": group[0].get("narrative_role", "SCENE"),
                "framing_scale": group[0].get("framing_scale", "MEDIUM / POV"),
                "svk_camera": group[0].get("svk_camera", "push 1.00>1.10"),
                "svk_transition": group[0].get("svk_transition", "pushCut"),
                "spoken_text_original": spoken,
                "visual_observation": group[0].get("visual_observation", ""),
            })
    else:
        # Divide video duration evenly into target_scenes golden keyframes
        step_sec = max(1.0, dec.duration / float(target_scenes))
        for i in range(target_scenes):
            st = round(i * step_sec, 2)
            et = round(min(dec.duration, (i + 1) * step_sec), 2)
            merged_shots.append({
                "scene_order": i + 1,
                "source_start_sec": st,
                "source_end_sec": et,
                "source_duration_sec": round(et - st, 2),
                "mid_timestamp_sec": round((st + et) / 2.0, 2),
                "narrative_role": "HOOK" if i == 0 else ("CTA-CLOSE" if i == target_scenes - 1 else f"SCENE-{i+1:02d}"),
                "framing_scale": "MEDIUM / POV",
                "svk_camera": "push 1.00>1.10",
                "svk_transition": "pushCut",
                "spoken_text_original": "",
                "visual_observation": "",
            })

    # Extract high-resolution Golden Keyframe images for each scene so the AI Agent can view them with `read_file`
    src_mp4 = Path(primary.file_path)
    target_total_dur = float(args.target_duration or 37.5)
    scale_factor = target_total_dur / max(dec.duration, 1.0)

    for shot in merged_shots:
        od = shot["scene_order"]
        ts = shot["mid_timestamp_sec"]
        kf_file = kf_dir / f"keyframe_{od:02d}.jpg"
        kf_run = subprocess.run(
            ["ffmpeg", "-y", "-ss", str(ts), "-i", str(src_mp4), "-frames:v", "1", "-q:v", "2", str(kf_file)],
            capture_output=True,
        )
        if kf_run.returncode != 0 or not kf_file.exists():
            print(f"  ⚠️ [Cảnh #{od:02d}] ffmpeg không trích được khung hình tại {ts}s.")
        shot["keyframe_image_path"] = str(kf_file)
        shot["recommended_ai_duration_sec"] = round(max(3.0, min(5.5, shot["source_duration_sec"] * scale_factor)), 1)
        print(f"  🖼️ [Cảnh #{od:02d}] Đã trích xuất Khung Hình Khóa ({shot['source_start_sec']}s-{shot['source_end_sec']}s @ {ts}s) -> {kf_file.name}")

    # Also build a contact sheet grid of the extracted keyframes for quick 1-shot Agent visual inspection
    contact_sheet = kf_dir / "keyframes_contact_sheet.jpg"
    if not build_contact_sheet(kf_dir, contact_sheet, count=len(merged_shots)):
        print("  ⚠️ Không tạo được `keyframes_contact_sheet.jpg` (xem từng `keyframe_NN.jpg` thay thế).")

    analysis_report = {
        "stage": "01B_VIRAL_VIDEO_DECONSTRUCTION",
        "source_video_path": str(src_mp4),
        "author": primary.author,
        "title": primary.title,
        "source_duration_sec": dec.duration,
        "target_duration_sec": target_total_dur,
        "recommended_speed_multiplier": float(args.speed or 1.55),
        "full_transcript_original": dec.full_transcript,
        "keyframes_dir": str(kf_dir),
        "scenes_anatomy": merged_shots,
        "agent_visual_inspection_instructions": (
            "QUAN TRỌNG CHO AI AGENT (Claude / Antigravity): "
            "Hãy dùng công cụ `read_file` để xem trực tiếp các ảnh `keyframes/keyframe_01.jpg` .. `keyframe_NN.jpg` "
            "(cùng ảnh sản phẩm tham chiếu của người dùng). Từ các khung hình khóa này, hãy mô tả chính xác góc máy, "
            "bối cảnh, chuyển động tay/nhân vật và viết `image_prompt` + `video_prompt` có tiền tố `[CONSISTENCY LOCK: ...]` "
            "vào file `project_plan.json` ở Giai đoạn 2!"
        ),
    }

    report_json = out_dir / "01_video_keyframe_analysis.json"
    report_md = out_dir / "01_video_keyframe_analysis.md"
    report_json.write_text(json.dumps(analysis_report, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        f"# 🎬 BÁO CÁO GIẢI PHẪU VIDEO MẪU & KHUNG HÌNH KHÓA (KEYFRAMES)",
        f"- **File video gốc:** `{src_mp4}` (`{dec.duration}s`, `@{primary.author}`)",
        f"- **Lời thoại gốc (Whisper STT):** {dec.full_transcript or '(Không có lời thoại hoặc nhạc nền)'}",
        f"- **Thư mục chứa ảnh Keyframe để AI Agent đọc (`read_file`):** `{kf_dir}`",
        "",
        "| Cảnh | Mốc gốc | Thời lượng đích | Góc máy & Camera | Ảnh Keyframe | Thoại gốc trong cảnh |",
        "|---|---|---|---|---|---|",
    ]
    for s in merged_shots:
        md_lines.append(
            f"| **#{s['scene_order']:02d}** (`{s['narrative_role']}`) | `{s['source_start_sec']}s-{s['source_end_sec']}s` | `{s['recommended_ai_duration_sec']}s` | `{s['framing_scale']}` · `{s['svk_camera']}` | `{Path(s['keyframe_image_path']).name}` | {s['spoken_text_original'] or '-'} |"
        )
    report_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(f"\n✅ [STAGE 1B HOÀN TẤT] Đã trích xuất {len(merged_shots)} Khung Hình Khóa & Báo cáo giải phẫu tại:")
    print(f"   - JSON: {report_json}")
    print(f"   - Markdown: {report_md}")
    print(f"   - Keyframes: {kf_dir}")


# ==============================================================================
# STAGE 2: PROJECT PLAN DESIGN (Export / Import Unified `project_plan.json` <-> DB)
# ==============================================================================
def export_project_to_plan_json(project_id: int, out_json_path: Path) -> dict:
    conn = get_db()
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
        "speed_multiplier": float(p_dict.get("speed_multiplier") or 1.55),
        "topic_or_product": p_dict["topic_or_product"],
        "ref_video_url": p_dict.get("ref_video_url", ""),
        "locked_models": {
            "image_model": os.environ.get("FLOW_IMAGE_MODEL", "Nano Banana"),
            "video_model": os.environ.get("FLOW_VIDEO_MODEL", "Omni 1.2 Flash"),
            "voice_model": os.environ.get("ELEVENLABS_MODEL_ID", "eleven_v3"),
            "voice_id": os.environ.get("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB"),
        },
        "style_bible": json.loads(p_dict.get("style_bible_json") or "{}"),
        "reference_assets": json.loads(p_dict.get("reference_assets_json") or "[]"),
        "scenes": [],
    }
    for idx, sc in enumerate(scenes):
        s_dict = dict(sc)
        plan["scenes"].append({
            "scene_id": s_dict["id"],
            "scene_order": s_dict["scene_order"],
            "phase_label": s_dict["phase_label"],
            "duration_sec": float(s_dict["duration_sec"]),
            "framing": s_dict["framing"],
            "camera_move": s_dict["camera_move"],
            "transition_type": s_dict["transition_type"],
            "description_vi": s_dict["description_vi"],
            "voiceover_vi": _ensure_expressive_tags(s_dict["voiceover_vi"], idx),
            "on_screen_text": s_dict["on_screen_text"],
            "ref_image_relpath": s_dict["ref_image_relpath"],
            "ref_keyframe_relpath": s_dict.get("ref_keyframe_relpath", ""),
            "image_prompt": sanitize_veo_prompt(s_dict["image_prompt"]),
            "video_prompt": sanitize_veo_prompt(s_dict["video_prompt"]),
        })

    out_json_path.parent.mkdir(parents=True, exist_ok=True)
    out_json_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan


def import_plan_json_to_db(plan_json_path: Path) -> int:
    """Import or update a project and all its scenes in flow_studio.db from a project_plan.json file
    authored or edited by an AI Agent (Claude / Antigravity)."""
    data = json.loads(plan_json_path.read_text(encoding="utf-8"))
    now = time.time()
    conn = get_db()
    cur = conn.cursor()

    pid = int(data.get("project_id") or 0)
    existing = cur.execute("SELECT id FROM projects WHERE id = ?", (pid,)).fetchone() if pid > 0 else None

    title = data.get("title") or "Dự Án Video ViralForge"
    genre = data.get("video_genre") or "viral-url-clone"
    ar = data.get("aspect_ratio") or "9:16"
    spd = float(data.get("speed_multiplier") or 1.55)
    topic = data.get("topic_or_product") or title
    ref_url = data.get("ref_video_url") or ""
    bible_json = json.dumps(data.get("style_bible") or {}, ensure_ascii=False)
    refs_json = json.dumps(data.get("reference_assets") or [], ensure_ascii=False)
    scenes_list = data.get("scenes") or []
    total_dur = round(sum(float(s.get("duration_sec") or 4.0) for s in scenes_list), 2)

    if existing:
        cur.execute(
            """UPDATE projects
               SET title = ?, video_genre = ?, aspect_ratio = ?, target_duration = ?,
                   speed_multiplier = ?, topic_or_product = ?, ref_video_url = ?,
                   style_bible_json = ?, reference_assets_json = ?, updated_at = ?
               WHERE id = ?""",
            (title, genre, ar, total_dur, spd, topic, ref_url, bible_json, refs_json, now, pid),
        )
    else:
        cur.execute(
            """INSERT INTO projects
               (user_id, title, video_genre, aspect_ratio, target_duration, topic_or_product,
                style_bible_json, reference_assets_json, merged_video_relpath, speed_multiplier, ref_video_url, created_at, updated_at)
               VALUES (1, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?)""",
            (title, genre, ar, total_dur, topic, bible_json, refs_json, spd, ref_url, now, now),
        )
        pid = cur.lastrowid

    # Sync scenes
    default_refs = data.get("reference_assets") or []
    default_ref_0 = default_refs[0] if default_refs else ""

    for idx, sc in enumerate(scenes_list):
        sc_order = int(sc.get("scene_order") or (idx + 1))
        sc_id = int(sc.get("scene_id") or 0)
        vo_tagged = _ensure_expressive_tags(sc.get("voiceover_vi", ""), idx)
        img_p = sanitize_veo_prompt(sc.get("image_prompt", ""))
        vid_p = sanitize_veo_prompt(sc.get("video_prompt", ""))
        ref_img = sc.get("ref_image_relpath") or default_ref_0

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
                    float(sc.get("duration_sec") or 4.0),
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
                    float(sc.get("duration_sec") or 4.0),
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

    conn.commit()
    conn.close()
    return pid


def cmd_plan(args: argparse.Namespace) -> None:
    load_dotenv_file()
    init_db()

    if args.import_json:
        in_path = Path(args.import_json).resolve()
        pid = import_plan_json_to_db(in_path)
        print(f"✅ [STAGE 2] Đã nạp `project_plan.json` vào Database -> Project #{pid} sẵn sàng tạo Ảnh/Video/Voice!")
        return

    conn = get_db()
    if args.project_id > 0:
        row = conn.execute("SELECT id FROM projects WHERE id = ?", (args.project_id,)).fetchone()
    else:
        row = conn.execute("SELECT id FROM projects ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    if not row:
        print("❌ Không tìm thấy dự án nào trong DB.")
        sys.exit(1)

    pid = row["id"]
    out_path = Path(args.export_json or f"studio_storage/proj_{pid}/project_plan.json").resolve()
    plan = export_project_to_plan_json(pid, out_path)
    print(f"✅ [STAGE 2] Đã xuất Kế hoạch Dự án #{pid} ({len(plan['scenes'])} cảnh, tốc độ {plan['speed_multiplier']}x) ra file:\n   - {out_path}")


# ==============================================================================
# STAGE 3: SEQUENTIAL AI GENERATION (1. Image -> 2. Video -> 3. Voice)
# ==============================================================================
def cmd_generate(args: argparse.Namespace) -> None:
    load_dotenv_file()
    init_db()

    conn = get_db()
    if args.project_id > 0:
        proj = conn.execute("SELECT * FROM projects WHERE id = ?", (args.project_id,)).fetchone()
    else:
        proj = conn.execute("SELECT * FROM projects ORDER BY id DESC LIMIT 1").fetchone()

    if not proj:
        conn.close()
        print("❌ Không tìm thấy dự án nào trong flow_studio.db")
        sys.exit(1)

    pid = proj["id"]
    scenes = conn.execute("SELECT id, scene_order FROM scenes WHERE project_id = ? ORDER BY scene_order ASC", (pid,)).fetchall()
    conn.close()

    if args.scenes:
        wanted_orders = {int(x.strip()) for x in args.scenes.split(",") if x.strip().isdigit()}
        scene_ids = [s["id"] for s in scenes if s["scene_order"] in wanted_orders]
    else:
        scene_ids = [s["id"] for s in scenes]

    account_id = getattr(args, "account_id", None)
    parallel_window = int(getattr(args, "parallel_window", 5) or 5)
    parallel_accounts = bool(getattr(args, "parallel_accounts", True))
    step = (args.step or "all").lower()
    print(
        f"🚀 [STAGE 3] Bắt đầu tạo Media cho Dự án #{pid}: {proj['title']} "
        f"(Chế độ: {step.upper()}, {len(scene_ids)} cảnh, Song song: {parallel_window} cảnh/đợt)"
    )

    if step == "image":
        run_project_scenes_worker(
            user_id=1, project_id=pid, scene_ids=scene_ids, gen_mode="image",
            use_first_frame=True, account_id=account_id,
            parallel_window=parallel_window, parallel_accounts=parallel_accounts,
        )
    elif step == "video":
        run_project_scenes_worker(
            user_id=1, project_id=pid, scene_ids=scene_ids, gen_mode="video",
            use_first_frame=True, account_id=account_id,
            parallel_window=parallel_window, parallel_accounts=parallel_accounts,
        )
    elif step in ("image-and-video", "both"):
        run_project_scenes_worker(
            user_id=1, project_id=pid, scene_ids=scene_ids, gen_mode="both",
            use_first_frame=True, account_id=account_id,
            parallel_window=parallel_window, parallel_accounts=parallel_accounts,
        )
    elif step == "voice":
        run_elevenlabs_voice_worker(user_id=1, project_id=pid)
    elif step == "all":
        # Sequential pipeline: 1. Image / Video on Google Flow -> 2. Expressive Voiceover on ElevenLabs v3
        gen_m = "both" if args.with_first_frame_images else "video"
        run_project_scenes_worker(
            user_id=1, project_id=pid, scene_ids=scene_ids, gen_mode=gen_m,
            use_first_frame=True, account_id=account_id,
            parallel_window=parallel_window, parallel_accounts=parallel_accounts,
        )
        run_elevenlabs_voice_worker(user_id=1, project_id=pid)


# ==============================================================================
# STAGE 4: POST-PRODUCTION & SHORT-VIDEO-KIT EDIT PACKAGE EXPORT
# ==============================================================================
def cmd_postprod(args: argparse.Namespace) -> dict:
    load_dotenv_file()
    init_db()

    conn = get_db()
    if args.project_id > 0:
        proj = conn.execute("SELECT * FROM projects WHERE id = ?", (args.project_id,)).fetchone()
    else:
        proj = conn.execute("SELECT * FROM projects ORDER BY id DESC LIMIT 1").fetchone()
    if not proj:
        conn.close()
        print("❌ Không tìm thấy dự án nào trong flow_studio.db")
        sys.exit(1)

    pid = proj["id"]
    p_dict = dict(proj)
    scenes = conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order ASC", (pid,)).fetchall()
    conn.close()

    speed = float(args.speed or p_dict.get("speed_multiplier") or 1.55)
    proj_dir = MEDIA_STORAGE_DIR / f"proj_{pid}"
    proj_dir.mkdir(parents=True, exist_ok=True)

    print(f"🎞️ [STAGE 4] Đang xử lý Hậu kỳ & Xuất gói dựng `short-video-kit` cho Dự án #{pid} (Tốc độ {speed:.2f}x)...")

    # 1. Re-assemble master video (preserving ElevenLabs v3 voiceover if present)
    issues: List[str] = []
    rel_merged = assemble_project_video(pid, speed_override=speed, issues=issues)
    for issue in issues:
        print(f"  {issue}")
    if rel_merged:
        print(f"  ✅ Video tổng hợp (`merged_master.mp4`): {PROJECT_ROOT / rel_merged}")
    else:
        print("  ❌ Không tạo được `merged_master.mp4` (không có clip hợp lệ hoặc ffmpeg lỗi).")

    # 2. Build short-video-kit compatible directory: clips/shot_01.mp4..shot_NN.mp4, voice.mp3, edit-plan.md, project.json
    svk_dir = proj_dir / "short_video_kit_pack"
    svk_clips_dir = svk_dir / "clips"
    svk_clips_dir.mkdir(parents=True, exist_ok=True)

    t_cursor = 0.0
    shot_rows_md = []
    overlay_rows_md = []

    for sc in scenes:
        od = sc["scene_order"]
        sid = sc["id"]
        dur = round(float(sc["duration_sec"] or 4.0), 2)
        st = round(t_cursor, 2)
        et = round(t_cursor + dur, 2)
        t_cursor = et

        clip_name = f"shot_{od:02d}.mp4"
        src_clip = proj_dir / f"scene_{sid}_clip.mp4"
        if src_clip.exists():
            shutil.copy2(src_clip, svk_clips_dir / clip_name)

        trans = "–" if od == 1 else (sc["transition_type"] or "pushCut")
        cam = sc["camera_move"] or "push 1.00>1.10"
        desc = (sc["description_vi"] or "").replace("|", "-")
        ost = (sc["on_screen_text"] or "").strip()

        shot_rows_md.append(f"| {od} | `{clip_name}` | {st:.2f}–{et:.2f}s | – | {trans} | {cam} | {desc} |")
        if ost:
            role = "hook" if od == 1 else ("cta" if od == len(scenes) else "label")
            pos = "center" if od == 1 else "bottom"
            overlay_rows_md.append(f"| {st:.2f}–{et:.2f}s | {role} | \"{ost}\" | {pos} | pop |")

    full_vo_src = proj_dir / "full_voiceover_elevenlabs_v3.mp3"
    if full_vo_src.exists():
        shutil.copy2(full_vo_src, svk_dir / "voice.mp3")

    edit_plan_md = svk_dir / "edit-plan.md"
    full_vo_text = " ".join((s["voiceover_vi"] or "").strip() for s in scenes if (s["voiceover_vi"] or "").strip())

    plan_lines = [
        f"# Edit Plan — {p_dict['title']}",
        "",
        "## Niche & Style",
        "- **Playbook**: `product-demo`",
        f"- **Target duration**: `{t_cursor:.2f}s` (`9:16` vertical `1080x1920`, `30fps`)",
        f"- **Playback Speed Multiplier**: `{speed:.2f}x`",
        "- **Audio**: Expressive ElevenLabs v3 voiceover (`voice.mp3`, `-14 LUFS`)",
        "",
        "## Voiceover Script",
        f"> {full_vo_text}",
        "",
        "## Shot List",
        "| # | Clip | Timeline | Trim | Transition | Camera | Notes |",
        "|---|------|----------|------|------------|--------|-------|",
        *shot_rows_md,
        "",
        "## Text Overlays",
        "| Timeline | Role | Text | Position | Animation |",
        "|----------|------|------|----------|-----------|",
        *overlay_rows_md,
        "",
    ]
    edit_plan_md.write_text("\n".join(plan_lines), encoding="utf-8")
    print(f"  📄 Đã xuất `edit-plan.md` chuẩn short-video-kit: {edit_plan_md}")

    # 3. If short-video-kit is installed, compile edit-plan.md -> project.json via plan_to_project.py
    plan_to_proj_script = KIT_ROOT / "skill" / "short-video-editing" / "scripts" / "plan_to_project.py"
    p2p: dict = {"ran": False, "ok": None, "returncode": None, "reason": ""}
    if plan_to_proj_script.exists():
        py_exe = get_python_executable()
        proj_json_out = svk_dir / "project.json"
        res = subprocess.run(
            [
                py_exe,
                str(plan_to_proj_script),
                str(edit_plan_md),
                "--clips",
                str(svk_clips_dir),
                "--out",
                str(proj_json_out),
            ],
            capture_output=True,
            text=True,
        )
        p2p.update(ran=True, returncode=res.returncode, ok=bool(res.returncode == 0 and proj_json_out.exists()))
        if p2p["ok"]:
            print(f"  🎬 Đã biên dịch sang dự án Remotion (`project.json`): {proj_json_out}")
        else:
            p2p["reason"] = " ".join((res.stderr or res.stdout or "").split())[-300:]
            print(f"  ⚠️ `plan_to_project.py` lỗi (mã {res.returncode}): {p2p['reason']}")
    else:
        p2p["reason"] = f"Không thấy short-video-kit tại {KIT_ROOT}; bỏ qua bước biên dịch `project.json`."
        print(f"  ⚠️ {p2p['reason']}")

    return {"merged": rel_merged, "plan_to_project": p2p, "issues": issues}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="ViralForge AI Video — Unified 4-Stage Pipeline CLI for AI Agents (Claude / Antigravity)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # 1A. research-niche
    p_res = sub.add_parser("research-niche", help="[Stage 1A] Research viral content across 6 platforms for an idea/niche")
    p_res.add_argument("--idea", type=str, required=True, help="Product or niche idea (e.g. 'miếng lau sàn')")
    p_res.add_argument("--usps", type=str, default="", help="Optional pipe-separated USPs")
    p_res.add_argument("--out", type=str, default="work_viral_research", help="Output workspace directory")

    # 1B. analyze-url
    p_url = sub.add_parser("analyze-url", help="[Stage 1B] Download reference viral video URLs, deconstruct & extract Golden Keyframes")
    p_url.add_argument("--urls", nargs="*", default=[], help="1 or more TikTok / Facebook Reel / Douyin / Shorts URLs")
    p_url.add_argument("--videos", nargs="*", default=[], help="1 or more local .mp4 files")
    p_url.add_argument("--scenes", type=int, default=9, help="Number of golden scenes/keyframes to extract (default: 9)")
    p_url.add_argument("--target-duration", type=float, default=37.5, help="Target output video duration in seconds (default: 37.5)")
    p_url.add_argument("--speed", type=float, default=1.55, help="Recommended AI video playback speed (default: 1.55)")
    p_url.add_argument("--out", type=str, default="work_url_analysis", help="Output analysis & keyframes directory")

    # 2. plan
    p_plan = sub.add_parser("plan", help="[Stage 2] Export or import unified project_plan.json (Prompts + Reference Images + Expressive VO)")
    p_plan.add_argument("--project-id", type=int, default=0, help="Project ID in flow_studio.db (0 = latest)")
    p_plan.add_argument("--export-json", type=str, default="", help="Export project from DB to project_plan.json")
    p_plan.add_argument("--import-json", type=str, default="", help="Import Agent-crafted project_plan.json into DB")

    # 3. generate
    p_gen = sub.add_parser("generate", help="[Stage 3] Generate Images -> Videos -> Expressive ElevenLabs v3 Voiceover")
    p_gen.add_argument("--project-id", type=int, default=0, help="Project ID in flow_studio.db (0 = latest)")
    p_gen.add_argument("--step", choices=["image", "video", "both", "voice", "all"], default="all", help="Which generation step to run")
    p_gen.add_argument("--scenes", type=str, default="", help="Optional comma-separated scene orders (e.g. '1,2,3')")
    p_gen.add_argument("--parallel-window", type=int, default=5, help="Max scenes submitted concurrently per parallel wave on Google Flow (default: 5, 1 = sequential)")
    p_gen.add_argument("--with-first-frame-images", action="store_true", help="When --step all, generate Nano Banana images before Veo videos")

    # 4. postprod
    p_post = sub.add_parser("postprod", help="[Stage 4] Assemble 1.55x voiced master video & export short-video-kit project")
    p_post.add_argument("--project-id", type=int, default=0, help="Project ID in flow_studio.db (0 = latest)")
    p_post.add_argument("--speed", type=float, default=1.55, help="Playback speed multiplier (default: 1.55)")

    args = parser.parse_args()
    if args.command == "research-niche":
        cmd_research_niche(args)
    elif args.command == "analyze-url":
        cmd_analyze_url(args)
    elif args.command == "plan":
        cmd_plan(args)
    elif args.command == "generate":
        cmd_generate(args)
    elif args.command == "postprod":
        cmd_postprod(args)


if __name__ == "__main__":
    main()
