"""`upscale`: render & upgrade video quality from 720p to 1080p Full HD (`1080x1920` / `1920x1080`)."""
from __future__ import annotations

import argparse
from pathlib import Path

from vforge.cli import common as C
from vforge.media import upscale as media_upscale


def _parse_scene_orders(raw: str) -> list[int]:
    out: list[int] = []
    for part in str(raw or "").split(","):
        p = part.strip()
        if not p:
            continue
        if not p.isdigit() or int(p) < 1:
            raise C.InputError(f"Số thứ tự cảnh không hợp lệ: `{p}` (dùng dạng `1,3,5`).")
        val = int(p)
        if val not in out:
            out.append(val)
    return out


def cmd_upscale(args: argparse.Namespace) -> int:
    C.load_dotenv_file()

    if getattr(args, "check", False):
        caps = media_upscale.detect_capabilities()
        C.emit_output(
            {
                "ok": bool(caps["ffmpeg_available"] and caps["ffprobe_available"]),
                "command": "upscale",
                "summary": (
                    f"Sẵn sàng nâng cấp 720p → 1080p Full HD (presets: {', '.join(caps['presets_available'])})"
                    if caps["ffmpeg_available"]
                    else "Thiếu ffmpeg trên máy."
                ),
                **caps,
            },
            as_json=args.json,
        )
        return C.EXIT_OK if caps["ffmpeg_available"] else C.EXIT_RUNTIME

    try:
        preset = media_upscale.normalize_preset(args.preset)
    except media_upscale.UpscaleError as exc:
        raise C.InputError(str(exc)) from exc

    target_fps = int(args.fps) if getattr(args, "fps", None) else None
    if target_fps is not None and not (12 <= target_fps <= 120):
        raise C.InputError(f"`--fps {target_fps}` không hợp lệ (chọn trong khoảng 12..120).")

    # Mode A: standalone file inside the workspace (`--file <input.mp4> [--out <output_1080p.mp4>]`)
    if getattr(args, "file", ""):
        C.vf_paths.require_workspace()
        raw_in = Path(args.file)
        in_cand = raw_in if raw_in.is_absolute() else (C.PROJECT_ROOT / raw_in)
        src = C.vf_paths.ensure_in_workspace(in_cand, root=C.PROJECT_ROOT)
        if not src.is_file():
            raise C.InputError(f"Không tìm thấy file video `{args.file}` trong workspace.")

        if getattr(args, "out", ""):
            raw_out = Path(args.out)
            out_cand = raw_out if raw_out.is_absolute() else (C.PROJECT_ROOT / raw_out)
            dst = C.vf_paths.ensure_in_workspace(out_cand, root=C.PROJECT_ROOT)
        else:
            dst = src.with_name(f"{src.stem}_1080p{src.suffix or '.mp4'}")
            dst = C.vf_paths.ensure_in_workspace(dst, root=C.PROJECT_ROOT)

        try:
            rep = media_upscale.upscale_video_file(
                src,
                dst,
                aspect_ratio=getattr(args, "aspect_ratio", "") or "",
                preset=preset,
                target_fps=target_fps,
            )
        except media_upscale.UpscaleError as exc:
            C.emit_output({"ok": False, "command": "upscale", "summary": str(exc)}, as_json=args.json)
            return C.EXIT_RUNTIME

        C.emit_output(
            {
                "ok": True,
                "command": "upscale",
                "summary": f"Đã nâng chất lượng `{src.name}` ({rep['from_resolution']}) → `{dst.name}` ({rep['to_resolution']}, preset `{preset}`)!",
                **rep,
            },
            as_json=args.json,
        )
        return C.EXIT_OK

    # Mode B: project slug (`vf upscale <slug> [--scenes 1,3 | --all-scenes] [--keep-720p]`)
    if not getattr(args, "slug", ""):
        raise C.InputError("Chỉ định `<slug>` dự án (VD: `vf upscale demo-product`) hoặc `--file <duong-dan.mp4>`, hoặc `--check`.")

    C.init_db()
    slug = C.normalize_slug(args.slug)
    pdir = C.get_project_dir(slug)
    pid = C._ensure_synced_db_project(slug)
    if pid <= 0:
        raise C.InputError(f"Chưa tìm thấy dự án `{slug}` trong DB.")

    scene_orders = _parse_scene_orders(args.scenes) if getattr(args, "scenes", "") else []
    try:
        res = media_upscale.upscale_project(
            pid,
            preset=preset,
            scene_orders=scene_orders,
            include_all_scenes=bool(getattr(args, "all_scenes", False)),
            replace_master=not bool(getattr(args, "keep_720p", False)),
            target_fps=target_fps,
        )
    except media_upscale.UpscaleError as exc:
        C.emit_output({"ok": False, "command": "upscale", "summary": str(exc)}, as_json=args.json)
        return C.EXIT_RUNTIME

    C._sync_storage_to_project_folder(slug, pid)
    master = res.get("master") or {}
    out_1080_proj = pdir / "04_edit" / "merged_master_1080p.mp4"
    C.emit_output(
        {
            "ok": True,
            "command": "upscale",
            "summary": (
                f"Đã nâng cấp dự án `{slug}` lên 1080p Full HD ({master.get('to_resolution', '1080p')}, preset `{preset}`, "
                f"{len(res.get('scenes') or [])} cảnh lẻ)!"
            ),
            "slug": slug,
            "preset": preset,
            "merged_master_1080p_mp4": str(out_1080_proj) if out_1080_proj.exists() else "",
            "merged_master_mp4": str(pdir / "04_edit" / "merged_master.mp4"),
            "master": master,
            "upscaled_scenes": res.get("scenes") or [],
        },
        as_json=args.json,
    )
    return C.EXIT_OK
