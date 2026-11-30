"""`new` and `status`: project folders under <workspace>/projects."""
from __future__ import annotations

import argparse
import json
import time

from vforge.config import defaults
from vforge.cli import common as C
from vforge.core import campaigns as campaign_helpers


def cmd_new(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug = C.normalize_slug(args.slug)
    if not slug:
        raise C.InputError(f"Tên dự án không hợp lệ: `{args.slug}` (chỉ dùng chữ, số, '-' và '_').")
    pdir = C.get_project_dir(slug)

    campaign_slug = ""
    if (getattr(args, "campaign", "") or "").strip():  # validate before creating anything on disk
        conn = C.get_db()
        try:
            row = campaign_helpers.resolve(conn, args.campaign)
        finally:
            conn.close()
        if not row:
            raise C.InputError(f"Không tìm thấy chiến dịch `{args.campaign}`. Xem `vf campaign list`, hoặc tạo bằng `vf campaign new <slug> --title \"...\"`.")
        campaign_slug = row["slug"]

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
        "aspect_ratio": defaults.get("aspect_ratio"),
        "speed_multiplier": defaults.speed(),
        "target_duration_sec": float(args.duration or defaults.get("target_duration_sec")),
        "target_scene_count": int(args.scenes or defaults.get("scene_count")),
        "locked_models": defaults.locked_models(),
        "db_project_id": 0,
    }
    if campaign_slug:
        manifest["campaign"] = campaign_slug  # linked in the DB by the next `plan-validate`
    if not manifest_path.exists():
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # Seed template brief.json if not exists
    brief_path = pdir / "01_research" / "brief.json"
    if not brief_path.exists():
        brief_template = {
            "product_name_vi": manifest["product_or_topic"],
            "category": "product-demo",
            "mode": "discover_or_clone",
            "_hint": "Thay mọi giá trị mẫu bằng dữ liệu thật từ nghiên cứu (insights.json, concepts.json); xoá khoá _hint.",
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
                "Điểm nổ thị giác 3 giây đầu (lấy từ ý tưởng được chọn trong concepts.json)",
                "Khoảnh khắc nhìn thấy sản phẩm hoạt động hoặc bằng chứng kết quả",
            ],
            "visual_anchors": {
                "character_anchor": "Same <person: age, look, outfit> in every scene (or 'no person' / 'hands only')",
                "environment_anchor": "Same <place: room or setting, light, key surfaces> in every scene",
                "product_anchor": f"Exact reference product ({manifest['product_or_topic']})",
                "camera_style": f"{manifest['aspect_ratio']} vertical short-video look, natural light, handheld UGC",
            },
            "reference_images": [],
        }
        brief_path.write_text(json.dumps(brief_template, ensure_ascii=False, indent=2), encoding="utf-8")

    sources_path = pdir / "01_research" / "sources.jsonl"
    if not sources_path.exists():
        sources_path.write_text("", encoding="utf-8")

    db_pid = C.register_video(slug)  # the video shows up in the Web Studio (research phase) from now on

    C.emit_output(
        {
            "ok": True,
            "command": "new",
            "summary": f"Đã khởi tạo khung dự án chuẩn Agent tại `projects/{slug}/`" + (f" (video của chiến dịch `{campaign_slug}`)" if campaign_slug else ""),
            "project_dir": str(pdir),
            "campaign": campaign_slug or None,
            "db_project_id": db_pid,
            "brief_json": str(brief_path),
            "next_step": f"Báo tiến độ lên Web Studio bằng `vf step {slug} sources --status running --note \"...\"`, rồi `python vf.py research-add {slug} --urls <link_tiktok>` hoặc biên tập `projects/{slug}/01_research/brief.json`",
        },
        as_json=args.json,
    )
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug = args.slug.strip().lower()
    pdir = C.get_project_dir(slug)
    if not pdir.exists():
        C.emit_output({"ok": False, "command": "status", "summary": f"Không tìm thấy dự án `projects/{slug}`"}, as_json=args.json)
        return 1

    manifest = C.read_json((pdir / "project.json")) if (pdir / "project.json").exists() else {}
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
            "scene_count": len(C.read_json(plan_path).get("scenes", [])) if plan_path.exists() else 0,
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
        next_action = f"Ghép hậu kỳ (tăng tốc) & xuất gói short-video-kit: `python vf.py edit {slug}`"
    else:
        next_action = f"Dự án đã hoàn tất 100%! File xuất: `{master_mp4}`"

    campaign = None
    conn = C.get_db()
    try:
        db_pid = int(manifest.get("db_project_id") or 0)
        row = None
        if db_pid > 0:
            row = conn.execute(
                "SELECT c.id, c.slug, c.title FROM projects p JOIN campaigns c ON c.id = p.campaign_id WHERE p.id = ?", (db_pid,)
            ).fetchone()
        if row is None and manifest.get("campaign"):
            found = campaign_helpers.resolve(conn, manifest["campaign"])
            row = found and {"id": found["id"], "slug": found["slug"], "title": found["title"]}
        if row is not None:
            campaign = {"id": row["id"], "slug": row["slug"], "title": row["title"]}
    finally:
        conn.close()

    C.emit_output(
        {
            "ok": True,
            "command": "status",
            "summary": f"Trạng thái dự án `{slug}` (DB ID: {manifest.get('db_project_id', 0)})",
            "campaign": campaign,
            "stages": stages,
            "next_action": next_action,
        },
        as_json=args.json,
    )
    return 0
