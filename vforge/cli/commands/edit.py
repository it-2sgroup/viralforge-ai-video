"""`edit` and the lower-level `postprod` (master video + short-video-kit pack)."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from typing import List

from vforge.cli import common as C


def cmd_edit(args: argparse.Namespace) -> int:
    blocked = C.toolkit_guard(args, "edit")
    if blocked is not None:
        return blocked
    C.load_dotenv_file()
    C.init_db()
    slug = args.slug.strip().lower()
    pid = C._ensure_synced_db_project(slug)
    if pid <= 0:
        C.emit_output({"ok": False, "command": "edit", "summary": f"Chưa có dự án `{slug}` trong DB."}, as_json=args.json)
        return 1

    post = cmd_postprod(argparse.Namespace(project_id=pid, speed=args.speed)) or {}
    C._sync_storage_to_project_folder(slug, pid)
    pdir = C.get_project_dir(slug)
    merged_ok = bool(post.get("merged"))
    C.emit_output(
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
    return 0 if merged_ok else C.EXIT_RUNTIME


def cmd_postprod(args: argparse.Namespace) -> dict:
    C.load_dotenv_file()
    C.init_db()

    conn = C.get_db()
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
    proj_dir = C.MEDIA_STORAGE_DIR / f"proj_{pid}"
    proj_dir.mkdir(parents=True, exist_ok=True)

    print(f"🎞️ [STAGE 4] Đang xử lý Hậu kỳ & Xuất gói dựng `short-video-kit` cho Dự án #{pid} (Tốc độ {speed:.2f}x)...")

    # 1. Re-assemble master video (preserving ElevenLabs v3 voiceover if present)
    issues: List[str] = []
    rel_merged = C.assemble_project_video(pid, speed_override=speed, issues=issues)
    for issue in issues:
        print(f"  {issue}")
    if rel_merged:
        print(f"  ✅ Video tổng hợp (`merged_master.mp4`): {C.PROJECT_ROOT / rel_merged}")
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
    plan_to_proj_script = C.KIT_ROOT / "skill" / "short-video-editing" / "scripts" / "plan_to_project.py"
    p2p: dict = {"ran": False, "ok": None, "returncode": None, "reason": ""}
    if plan_to_proj_script.exists():
        py_exe = C.get_python_executable()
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
        p2p["reason"] = f"Không thấy short-video-kit tại {C.KIT_ROOT}; bỏ qua bước biên dịch `project.json`."
        print(f"  ⚠️ {p2p['reason']}")

    return {"merged": rel_merged, "plan_to_project": p2p, "issues": issues}
