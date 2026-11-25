"""`research-add` and the research commands (`research-niche`, `analyze-url`)."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import List

from vforge.cli import common as C
from vforge.cli.commands.project import cmd_new


def cmd_research_add(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug = C.normalize_slug(args.slug)
    if not slug:
        raise C.InputError(f"Tên dự án không hợp lệ: `{args.slug}` (chỉ dùng chữ, số, '-' và '_').")
    pdir = C.get_project_dir(slug)
    if not pdir.exists():
        cmd_new(argparse.Namespace(slug=slug, title=slug, product=slug, duration=args.target_duration, scenes=args.scenes, json=True))

    refs_dir = pdir / "01_research" / "refs"
    kf_dir = refs_dir / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)

    C.safe_report_step(slug, "analysis", "running", f"Đang tải video mẫu và giải phẫu ({len(args.urls or []) + len(args.videos or [])} nguồn)...")
    try:
        # Reuse cmd_analyze_url from viralforge.py writing directly to 01_research/refs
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
    except BaseException as exc:
        C.safe_report_step(slug, "analysis", "error", f"Giải phẫu video mẫu thất bại: {exc}"[:300])
        raise
    C.safe_report_step(slug, "analysis", "done", f"Đã trích {args.scenes} khung hình khóa và bóc lời thoại video mẫu.")

    # Append entry to sources.jsonl
    analysis_file = refs_dir / "01_video_keyframe_analysis.json"
    if analysis_file.exists():
        adata = C.read_json(analysis_file)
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

    C.emit_output(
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


def cmd_research_niche(args: argparse.Namespace) -> None:
    C.load_dotenv_file()
    C.init_db()

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    usps = [u.strip() for u in (args.usps or "").split("|") if u.strip()]

    print(f"🔎 [STAGE 1A] Đang nghiên cứu Content Viral đa nền tảng cho mảng/sản phẩm: '{args.idea}'...")
    profile = C.expand_idea(args.idea, custom_usps=usps)
    C.save_research_profile(profile, out_dir)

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
    C.load_dotenv_file()
    C.init_db()

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    dl_dir = out_dir / "downloaded_videos"
    kf_dir = out_dir / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)

    raw_urls = [u.strip() for u in (args.urls or []) if u.strip()]
    video_files = [v.strip() for v in (args.videos or []) if v.strip()]

    print(f"🎬 [STAGE 1B] Đang tải và giải phẫu video mẫu ({len(raw_urls)} URL, {len(video_files)} file)...")
    cands = C.collect_videos_from_inputs(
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
    dec = C.deconstruct_single_video(primary, out_dir=out_dir, whisper_lang="auto")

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
