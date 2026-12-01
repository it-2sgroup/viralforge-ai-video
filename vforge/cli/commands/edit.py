"""`edit` and the lower-level `postprod` (master video + short-video-kit pack)."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from typing import List

from vforge.config import defaults
from vforge.cli import common as C
from vforge.cli import svk_plan


def cmd_edit(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug = args.slug.strip().lower()
    pid = C._ensure_synced_db_project(slug)
    if pid <= 0:
        C.emit_output({"ok": False, "command": "edit", "summary": f"Chưa có dự án `{slug}` trong DB."}, as_json=args.json)
        return 1

    res_arg = getattr(args, "resolution", None)
    if res_arg:
        from vforge.media import upscale as media_upscale

        try:
            res_arg = media_upscale.normalize_resolution(res_arg)
        except media_upscale.UpscaleError as exc:
            raise C.InputError(str(exc)) from exc

    post = cmd_postprod(argparse.Namespace(project_id=pid, speed=args.speed, resolution=res_arg)) or {}
    C._sync_storage_to_project_folder(slug, pid)
    pdir = C.get_project_dir(slug)
    merged_ok = bool(post.get("merged"))
    res_label = post.get("resolution") or "720p"
    C.emit_output(
        {
            "ok": merged_ok,
            "command": "edit",
            "summary": (
                f"Đã hoàn tất hậu kỳ {float(post.get('speed') or 0):.2f}x ({res_label}) & xuất gói `short-video-kit` tại `projects/{slug}/04_edit/`"
                if merged_ok
                else f"Không tạo được `merged_master.mp4` cho `{slug}`: kiểm tra clip từng cảnh (`vf status {slug}`) và ffmpeg."
            ),
            "resolution": res_label,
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

    from vforge.media import upscale as media_upscale

    res_mode = media_upscale.normalize_resolution(getattr(args, "resolution", None))
    speed = defaults.speed(args.speed or p_dict.get("speed_multiplier"))  # --speed, else the project's own speed
    proj_dir = C.MEDIA_STORAGE_DIR / f"proj_{pid}"
    proj_dir.mkdir(parents=True, exist_ok=True)

    print(f"🎞️ [STAGE 4] Đang xử lý Hậu kỳ ({res_mode}) & Xuất gói dựng `short-video-kit` cho Dự án #{pid} (Tốc độ {speed:.2f}x)...")

    # 1. Re-assemble master video (preserving ElevenLabs v3 voiceover if present)
    issues: List[str] = []
    rel_merged = C.assemble_project_video(pid, speed_override=speed, issues=issues, resolution=res_mode)
    for issue in issues:
        print(f"  {issue}")
    if rel_merged:
        print(f"  ✅ Video tổng hợp (`merged_master.mp4` · {res_mode}): {C.PROJECT_ROOT / rel_merged}")
    else:
        print("  ❌ Không tạo được `merged_master.mp4` (không có clip hợp lệ hoặc ffmpeg lỗi).")

    # 2. Build short-video-kit compatible directory: clips/shot_01.mp4..shot_NN.mp4, voice.mp3, edit-plan.md, project.json
    svk_dir = proj_dir / "short_video_kit_pack"
    svk_clips_dir = svk_dir / "clips"
    svk_clips_dir.mkdir(parents=True, exist_ok=True)

    trim_subdir = "_trimmed_1080p" if res_mode == "1080p" else "_trimmed"
    scene_dicts = [dict(sc) for sc in scenes]
    clip_names: List[str] = []
    raw_flags: List[bool] = []
    for sc in scene_dicts:
        od, sid = sc["scene_order"], sc["id"]
        clip_name = f"shot_{od:02d}.mp4"
        # the speed-adjusted shot cut to the planned length (what the master is built from); else the raw clip
        trimmed = next(iter(sorted((proj_dir / trim_subdir).glob(f"trim_*_{sid}_spd*.mp4"))), None) if (proj_dir / trim_subdir).is_dir() else None
        raw = proj_dir / f"scene_{sid}_clip.mp4"
        src_clip = trimmed if trimmed is not None and trimmed.stat().st_size > 0 else raw
        if src_clip.exists():
            shutil.copy2(src_clip, svk_clips_dir / clip_name)
        clip_names.append(clip_name)
        raw_flags.append(src_clip == raw)

    has_voice = False
    full_vo_src = proj_dir / "full_voiceover_elevenlabs_v3.mp3"
    if full_vo_src.exists():
        shutil.copy2(full_vo_src, svk_dir / "voice.mp3")
        has_voice = True

    edit_plan_md = svk_dir / "edit-plan.md"
    edit_plan_md.write_text(svk_plan.build_edit_plan(p_dict["title"], scene_dicts, clip_names, speed, has_voice, raw_flags), encoding="utf-8")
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
                "--out",
                str(proj_json_out),
                "--platform",
                "tiktok",
                "--playbook",
                svk_plan.PLAYBOOK,
                "--auto-camera",
                *(["--voice", "audio/voice.mp3"] if has_voice else []),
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

    return {"merged": rel_merged, "plan_to_project": p2p, "issues": issues, "speed": speed, "resolution": res_mode}
