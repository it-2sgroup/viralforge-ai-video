"""`compose`: cover (3 panels + big text), subtitles, music and loudness for a finished master, with text kept off the print."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import List

from vforge.cli import common as C
from vforge.config import defaults
from vforge.media import compose as mc


def _find_source(pdir: Path, given: str) -> Path:
    if given:
        src = C.vf_paths.safe_join(C.PROJECT_ROOT, given)
        if src is None or not src.is_file():
            raise C.InputError(f"`--source {given}` không tồn tại hoặc nằm ngoài workspace.")
        return src
    for name in ("merged_master_1080p.mp4", "merged_master.mp4"):
        if (pdir / "04_edit" / name).is_file():
            return pdir / "04_edit" / name
    raise C.InputError("Chưa có `04_edit/merged_master.mp4`: chạy `vf edit <slug>` trước, hoặc chỉ `--source`.")


def _cover_frames(pdir: Path, scenes: List[dict], wanted: str, work: Path) -> List[Path]:
    count = len(scenes)
    if wanted.strip():
        orders = [int(x) for x in wanted.split(",") if x.strip().isdigit()]
    else:
        orders = sorted({1, (count + 1) // 2, count})
        orders = (orders + [o for o in range(1, count + 1) if o not in orders])[:3]
    if len(orders) != 3 or any(o < 1 or o > count for o in orders):
        raise C.InputError(f"Bìa cần đúng 3 cảnh hợp lệ trong 1..{count} (`--cover-scenes 1,4,8`).")
    from vforge.media import checklist as mk

    frames: List[Path] = []
    for o in orders:
        img = pdir / "03_assets" / "images" / f"scene_{o:02d}_first_frame.jpg"
        clip = pdir / "03_assets" / "videos" / f"scene_{o:02d}_clip.mp4"
        if img.is_file():
            frames.append(img)
        elif clip.is_file() and mk.frame_at(clip, 0.5, work / f"cover_{o:02d}.jpg"):
            frames.append(work / f"cover_{o:02d}.jpg")
        else:
            raise C.InputError(f"Cảnh {o} chưa có ảnh hay clip để ghép bìa.")
    return frames


def _music(spec: str, args: argparse.Namespace, out_dir: Path, seconds: float) -> Path:
    if spec.startswith("synth:") or spec == "synth":
        return mc.synth_music(out_dir / "music_synth.wav", seconds, spec.partition(":")[2] or "warm")
    if spec.startswith("library:"):
        return mc.library_track(C.PROJECT_ROOT, spec.split(":", 1)[1])
    path = C.vf_paths.safe_join(C.PROJECT_ROOT, spec)
    if path is None or not path.is_file():
        raise C.InputError(f"`--music {spec}`: không có tệp này trong workspace (hoặc dùng `synth:warm`, `library:<tên>`).")
    if not args.music_licensed:
        raise C.InputError("Nhạc tự mang vào phải được người dùng xác nhận được dùng thương mại: thêm `--music-licensed` (hoặc khai trong assets/music/library.json).")
    return path


def cmd_compose(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    slug = C.normalize_slug(args.slug)
    pdir = C.get_project_dir(slug)
    if not (args.cover or args.subtitles or args.music):
        raise C.InputError("Chọn việc cần làm: `--cover`, `--subtitles` và/hoặc `--music <synth:warm|library:tên|tệp>`.")
    plan_path = pdir / "02_plan" / "plan.json"
    if not plan_path.exists():
        raise C.InputError(f"Thiếu `projects/{slug}/02_plan/plan.json`.")
    scenes = C.read_json(plan_path).get("scenes") or []
    source = _find_source(pdir, args.source)
    out_dir = pdir / "04_edit" / "compose"
    out_dir.mkdir(parents=True, exist_ok=True)
    result: dict = {"source": str(source), "out_dir": str(out_dir), "notes": []}
    try:
        info = mc.probe_media(source)
        width, height = int(info["width"]), int(info["height"])
        avoid = [mc.parse_box(b) for b in args.avoid_box]
        band = mc.choose_text_band(avoid, prefer="top" if args.text_position == "top" else "bottom")
        result["text_band"] = band
        if band["overlaps"] and avoid:
            result["notes"].append("Không có dải chữ trống hoàn toàn trong vùng an toàn: chữ có thể chạm vùng hình in; xem lại `--avoid-box` hoặc rút ngắn chữ.")
        if args.cover:
            cover_band = mc.choose_text_band(avoid, prefer="top")
            cover = mc.make_cover(_cover_frames(pdir, scenes, args.cover_scenes, out_dir), out_dir / "cover.jpg", width, height, args.cover_layout,
                                  args.cover_text, top_frac=float(cover_band["top"]), font=args.font, work_dir=out_dir)
            result["cover"] = cover
            result["notes"] += cover.get("notes", [])
        ass_file = None
        if args.subtitles:
            cues = mc.build_cues(scenes)
            (out_dir / "subtitles.srt").write_text(mc.to_srt(cues), encoding="utf-8")
            result["subtitles_srt"] = str(out_dir / "subtitles.srt")
            if "ass" in mc.ffmpeg_filters():
                ass_file = out_dir / "subtitles.ass"
                ass_file.write_text(mc.to_ass(cues, width, height, float(band["top"]), font=args.font), encoding="utf-8")
            else:
                result["notes"].append("ffmpeg này không có libass: chỉ ghi `subtitles.srt`, không gắn cứng chữ vào video.")
        music = _music(args.music, args, out_dir, float(info["duration"])) if args.music else None
        if args.subtitles or args.music or args.loudnorm:
            out = C.vf_paths.ensure_in_workspace(args.out, C.PROJECT_ROOT) if args.out else out_dir / "final.mp4"
            result["video"] = mc.compose_video(source, out, ass_file, music, args.music_gain, float(defaults.get("loudness_lufs")), float(defaults.get("true_peak_db")))
    except mc.ComposeError as exc:
        C.emit_output({"ok": False, "command": "compose", "summary": str(exc)}, as_json=args.json)
        return C.EXIT_RUNTIME if str(exc).startswith("ffmpeg lỗi") else C.EXIT_INPUT
    parts = [p for p in ("bìa" if args.cover else "", "phụ đề" if args.subtitles else "", "nhạc" if args.music else "") if p]
    C.emit_output({"ok": True, "command": "compose", "summary": f"Đã dựng {', '.join(parts)} cho `{slug}` tại `{out_dir}`.", **result}, as_json=args.json)
    return 0
