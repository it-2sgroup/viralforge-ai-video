"""`retry`: regenerate defective scenes."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess

from vforge.config import defaults
from vforge.cli import common as C
from vforge.core import scene_media
from vforge.flow import image_models, video_models


def cmd_retry(args: argparse.Namespace) -> int:
    """Retry 1 or more defective scenes (e.g. hallucinated product packaging),
    optionally updating their reference image and prompt in plan.json + DB,
    wiping the old cached clip/first-frame/silent-backup, regenerating on Google Flow
    with force_regenerate=True, re-muxing the existing fitted ElevenLabs v3 voiceover,
    and re-assembling the sped-up master video."""
    C.load_dotenv_file()
    C.init_db()
    slug = args.slug.strip().lower()
    pdir = C.get_project_dir(slug)
    plan_path = pdir / "02_plan" / "plan.json"

    wanted_orders = [int(x.strip()) for x in (args.scenes or "").split(",") if x.strip().isdigit()]
    if not wanted_orders:
        C.emit_output({"ok": False, "command": "retry", "summary": "Vui lòng chỉ định số thứ tự cảnh cần tạo lại qua `--scenes <N>` (VD: `--scenes 4`)."}, as_json=args.json)
        return C.EXIT_INPUT

    max_refs = int(defaults.get("max_ref_images"))
    if args.ref:
        ref_parts = [p.strip() for p in args.ref.split("|") if p.strip()]
        if len(ref_parts) > max_refs:
            C.emit_output(
                {"ok": False, "command": "retry", "summary": f"Tối đa {max_refs} ảnh tham chiếu qua `--ref` (đang truyền {len(ref_parts)} ảnh)."},
                as_json=args.json,
            )
            return C.EXIT_INPUT
        for rp in ref_parts:
            resolved_ref = C.vf_paths.safe_join(C.PROJECT_ROOT, rp)
            if resolved_ref is None or not resolved_ref.exists():
                C.emit_output(
                    {"ok": False, "command": "retry", "summary": f"File ảnh tham chiếu `--ref {rp}` không tồn tại hoặc nằm ngoài workspace; chưa thay đổi gì."},
                    as_json=args.json,
                )
                return C.EXIT_INPUT

    input_mode_arg = getattr(args, "input_mode", "") or ""
    if input_mode_arg and not video_models.is_valid_input_mode(input_mode_arg):
        C.emit_output(
            {"ok": False, "command": "retry", "summary": f"`--input-mode {input_mode_arg}` không hợp lệ (chọn: {', '.join(video_models.INPUT_MODES)})."},
            as_json=args.json,
        )
        return C.EXIT_INPUT

    video_model_arg = getattr(args, "video_model", "") or ""
    if video_model_arg and not video_models.is_valid(video_model_arg):
        C.emit_output(
            {"ok": False, "command": "retry", "summary": f"`--video-model {video_model_arg}` không hợp lệ (chọn: auto, {', '.join(video_models.MODELS)})."},
            as_json=args.json,
        )
        return C.EXIT_INPUT

    image_model_arg = getattr(args, "image_model", "") or ""
    if image_model_arg and not image_models.is_valid(image_model_arg):
        C.emit_output(
            {"ok": False, "command": "retry", "summary": f"`--image-model {image_model_arg}` không hợp lệ (chọn: auto, {', '.join(image_models.MODELS)})."},
            as_json=args.json,
        )
        return C.EXIT_INPUT

    start_frame_arg = (getattr(args, "start_frame", "") or "").strip()
    end_frame_arg = (getattr(args, "end_frame", "") or "").strip()
    end_prompt_arg = (getattr(args, "end_image_prompt", "") or "").strip()
    for flag_name, fp in (("--start-frame", start_frame_arg), ("--end-frame", end_frame_arg)):
        if fp:
            resolved_fp = C.vf_paths.safe_join(C.PROJECT_ROOT, fp)
            if resolved_fp is None or not resolved_fp.exists():
                C.emit_output(
                    {"ok": False, "command": "retry", "summary": f"File `{flag_name} {fp}` không tồn tại hoặc nằm ngoài workspace."},
                    as_json=args.json,
                )
                return C.EXIT_INPUT

    # 1. If plan.json exists, update ref_image_relpath / prompts / input-mode / frames for the target scenes
    pid = C._ensure_synced_db_project(slug)
    if plan_path.exists():
        plan_data = C.read_json(plan_path)
        if pid > 0:
            plan_data["project_id"] = pid
        if any((args.ref, args.video_prompt, args.image_prompt, input_mode_arg, video_model_arg, image_model_arg, start_frame_arg, end_frame_arg, end_prompt_arg)):
            for sc in plan_data.get("scenes", []):
                if int(sc.get("scene_order") or 0) in wanted_orders:
                    if args.ref:
                        sc["ref_image_relpath"] = args.ref.strip()
                    if args.video_prompt:
                        sc["video_prompt"] = args.video_prompt.strip()
                    if args.image_prompt:
                        sc["image_prompt"] = args.image_prompt.strip()
                    if input_mode_arg:
                        sc["video_input_mode"] = video_models.normalize_input_mode(input_mode_arg)
                    if video_model_arg:
                        sc["video_model"] = video_models.normalize(video_model_arg)
                    if image_model_arg:
                        sc["image_model"] = image_models.normalize(image_model_arg)
                    if start_frame_arg:
                        sc["start_frame_relpath"] = start_frame_arg
                    if end_frame_arg:
                        sc["end_frame_relpath"] = end_frame_arg
                    if end_prompt_arg:
                        sc["end_image_prompt"] = end_prompt_arg
        plan_path.write_text(json.dumps(plan_data, ensure_ascii=False, indent=2), encoding="utf-8")
        from vforge.cli.commands.plan_io import import_plan_json_to_db
        pid = import_plan_json_to_db(plan_path)

    conn = C.get_db()
    placeholders = ",".join("?" for _ in wanted_orders)
    rows = conn.execute(
        f"SELECT id, scene_order, duration_sec, first_frame_relpath, image_model_used, video_clip_relpath, status FROM scenes WHERE project_id = ? AND scene_order IN ({placeholders}) ORDER BY scene_order ASC",
        [pid, *wanted_orders],
    ).fetchall()

    if not rows:
        conn.close()
        C.emit_output({"ok": False, "command": "retry", "summary": f"Không tìm thấy cảnh {wanted_orders} trong dự án #{pid}."}, as_json=args.json)
        return 1

    sdir = C.PROJECT_ROOT / "studio_storage" / f"proj_{pid}"
    voice_dir = sdir / "elevenlabs_voices"
    trim_dir = sdir / "trimmed_voiced"
    # Projects made without voiceover never created these folders; the silent-backup copy below needs them.
    voice_dir.mkdir(parents=True, exist_ok=True)
    trim_dir.mkdir(parents=True, exist_ok=True)
    scene_ids = []
    images_only = bool(getattr(args, "images_only", False))
    force_images = bool(getattr(args, "force_images", False)) or images_only
    needs_image_regen = bool(args.image_prompt or image_model_arg or end_prompt_arg or force_images)
    had_ai_first_frame = False

    for r in rows:
        sid, od = r["id"], r["scene_order"]
        scene_ids.append(sid)
        r_dict = dict(r)
        ff_cur = (r_dict.get("first_frame_relpath") or "").strip()
        scene_has_ai_img = bool(
            ff_cur
            and (C.PROJECT_ROOT / ff_cur).is_file()
            and (
                (r_dict.get("image_model_used") or "").strip()
                or (r_dict.get("status") or "") == "image_ready"
                or not (r_dict.get("video_clip_relpath") or "").strip()
            )
        )
        if scene_has_ai_img:
            had_ai_first_frame = True

        if args.ref:
            conn.execute("UPDATE scenes SET ref_image_relpath = ? WHERE id = ?", (args.ref.strip(), sid))
        if args.video_prompt:
            conn.execute("UPDATE scenes SET video_prompt = ? WHERE id = ?", (args.video_prompt.strip(), sid))
        if args.image_prompt:
            conn.execute("UPDATE scenes SET image_prompt = ? WHERE id = ?", (args.image_prompt.strip(), sid))
        if input_mode_arg:
            norm_m = video_models.normalize_input_mode(input_mode_arg)
            conn.execute("UPDATE scenes SET video_input_mode = ? WHERE id = ?", ("" if norm_m == video_models.MODE_AUTO else norm_m, sid))
        if video_model_arg:
            norm_v = video_models.normalize(video_model_arg)
            conn.execute("UPDATE scenes SET video_model = ? WHERE id = ?", ("" if norm_v == video_models.AUTO else norm_v, sid))
        if image_model_arg:
            norm_i = image_models.normalize(image_model_arg)
            conn.execute("UPDATE scenes SET image_model = ? WHERE id = ?", ("" if norm_i == image_models.AUTO else norm_i, sid))
        if start_frame_arg:
            conn.execute("UPDATE scenes SET start_frame_relpath = ? WHERE id = ?", (start_frame_arg, sid))
        if end_frame_arg:
            conn.execute("UPDATE scenes SET end_frame_relpath = ? WHERE id = ?", (end_frame_arg, sid))
        if end_prompt_arg:
            conn.execute("UPDATE scenes SET end_image_prompt = ? WHERE id = ?", (end_prompt_arg, sid))

        wipe_first_frame = bool(needs_image_regen or args.ref or not scene_has_ai_img)
        cache_leftovers = list((sdir / ".png_cache").glob(f"scene_{sid}_*")) if wipe_first_frame else []
        if wipe_first_frame and images_only:  # pictures only: keep the clip the scene already has
            has_clip = bool((r_dict.get("video_clip_relpath") or "").strip())
            conn.execute("UPDATE scenes SET first_frame_relpath = '', image_model_used = '', status = ? WHERE id = ?", ("completed" if has_clip else "draft", sid))
        elif wipe_first_frame:
            conn.execute("UPDATE scenes SET first_frame_relpath = '', image_model_used = '', video_clip_relpath = '', status = 'draft' WHERE id = ?", (sid,))
        else:
            conn.execute("UPDATE scenes SET video_clip_relpath = '', status = 'image_ready' WHERE id = ?", (sid,))

        stale_list = [] if images_only else [
            sdir / f"scene_{sid}_clip.mp4",
            voice_dir / f"scene_{sid}_raw_silent.mp4",
            trim_dir / f"voiced_scene_{od:02d}_{sid}.mp4",
            pdir / "03_assets" / "videos" / f"scene_{od:02d}_clip.mp4",
        ]
        if wipe_first_frame:
            stale_list.extend([
                sdir / f"scene_{sid}_first_frame.jpg",
                pdir / "03_assets" / "images" / f"scene_{od:02d}_first_frame.jpg",
                *cache_leftovers,  # the PNG upload cache must not bring the old picture back
            ])
        if end_prompt_arg and not end_frame_arg:
            conn.execute("UPDATE scenes SET end_frame_relpath = '' WHERE id = ? AND end_frame_relpath LIKE 'studio_storage/%'", (sid,))
            stale_list.extend([
                sdir / f"scene_{sid}_end_frame.jpg",
                pdir / "03_assets" / "images" / f"scene_{od:02d}_end_frame.jpg",
            ])
        for stale in stale_list:
            if stale.exists():
                stale.unlink(missing_ok=True)

    conn.commit()
    conn.close()

    # If the scene used Step 1 AI Images AND the user changed `--ref` or `--image-prompt`, regenerate BOTH AI image -> video;
    # if only retrying video on a scene that already has an AI image, keep & use that AI image (`use_first_frame=True`)!
    retry_gen_mode = "both" if (needs_image_regen or (args.ref and had_ai_first_frame)) else "video"
    if images_only:
        retry_gen_mode = "image"
    retry_use_ff = True if (retry_gen_mode == "both" or (had_ai_first_frame and not args.ref)) else False

    parallel_window = max(1, int(getattr(args, "parallel_window", 0) or defaults.get("parallel_window")))
    print(
        f"🔄 [RETRY PIPELINE] Đang tạo lại Cảnh {wanted_orders} của Dự án #{pid} (`{slug}`) "
        f"(Chế độ: {retry_gen_mode.upper()}, ưu tiên Ảnh AI: {retry_use_ff}, song song: {parallel_window} cảnh/đợt)..."
    )
    retry_tracker = C.get_user_tracker(C.tracker_key(1, getattr(args, "account", None)))
    retry_tracker.status = "idle"
    C.run_project_scenes_worker(
        user_id=1,
        project_id=pid,
        scene_ids=scene_ids,
        gen_mode=retry_gen_mode,
        use_first_frame=retry_use_ff,
        force_regenerate=True,
        account_id=getattr(args, "account", None),
        parallel_window=parallel_window,
        force_images=force_images,
    )

    # A failed or incomplete render must stop here: no voice re-mux, no post-production, a non-zero exit code.
    worker_error = ""
    if retry_tracker.status == "error":
        worker_error = next((ln for ln in reversed(retry_tracker.logs) if "❌" in ln or "⚠️" in ln), "Worker Google Flow báo lỗi.")
    still_missing = C._missing_scene_orders(pid, wanted_orders, "image" if images_only else "video")
    if worker_error or still_missing:
        C._sync_storage_to_project_folder(slug, pid)
        C.emit_output(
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
        return C.EXIT_RUNTIME

    if images_only:
        C._sync_storage_to_project_folder(slug, pid)
        issues = scene_media.audit_project(pid, wanted_orders, ("image",))
        bad = sorted({int(i["scene"]) for i in issues if i.get("severity") == "error"})
        C.emit_output(
            {
                "ok": not bad,
                "command": "retry",
                "summary": f"Đã tạo lại ảnh cảnh {wanted_orders}; chưa chạy video. Xem ảnh rồi `vf retry {slug} --scenes ...` hoặc `vf gen {slug} --step videos`." if not bad else f"Ảnh cảnh {bad} chưa đạt kiểm tra tự động (xem `media_issues`).",
                "retried_scenes": wanted_orders,
                "new_first_frames": [str(pdir / "03_assets" / "images" / f"scene_{od:02d}_first_frame.jpg") for od in wanted_orders],
                "media_issues": issues,
            },
            as_json=args.json,
        )
        return 0 if not bad else C.EXIT_RUNTIME

    # Re-mux existing fitted ElevenLabs v3 voiceover into the newly regenerated scene clip(s) and re-assemble master video
    from vforge.cli.commands.edit import cmd_postprod
    conn = C.get_db()
    try:
        proj_row = conn.execute("SELECT speed_multiplier FROM projects WHERE id = ?", (pid,)).fetchone()
    finally:
        conn.close()
    spd = defaults.speed(args.speed or (proj_row["speed_multiplier"] if proj_row else None))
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
    C._sync_storage_to_project_folder(slug, pid)
    warnings.extend(post.get("issues", []))
    merged_ok = bool(post.get("merged"))

    C.emit_output(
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
    return 0 if merged_ok else C.EXIT_RUNTIME
