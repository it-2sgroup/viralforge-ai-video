"""ffmpeg timeline assembly: speed up each scene clip, trim it, merge the master video."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import List
from typing import Optional

from vforge.config import defaults
from vforge.core import database as core_db
from vforge.flow import tracker as flow_tracker


def aspect_to_size(aspect_ratio, resolution: str = "720p") -> tuple:
    """Output size (width, height) of a project: one table for 720p (default) and 1080p Full HD."""
    ratio = (aspect_ratio or "9:16").strip()
    is_1080 = str(resolution or "720p").strip().lower() in ("1080", "1080p", "fhd", "fullhd")
    if is_1080:
        if ratio == "16:9":
            return 1920, 1080
        if ratio == "4:3":
            return 1440, 1080
        if ratio == "3:4":
            return 1080, 1440
        if ratio == "1:1":
            return 1080, 1080
        return 1080, 1920
    if ratio in ("16:9", "4:3"):
        return 1280, 720
    if ratio == "1:1":
        return 1080, 1080
    return 720, 1280  # 9:16, 3:4 and anything unknown: portrait


def _ffmpeg_error_tail(exc: BaseException) -> str:
    if isinstance(exc, subprocess.CalledProcessError):
        raw = exc.stderr or b""
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
        text = " ".join(text.split())
        return text[-300:] or f"mã thoát {exc.returncode}"
    if isinstance(exc, subprocess.TimeoutExpired):
        return "quá thời gian chờ"
    return str(exc)[-300:]


def assemble_project_video(
    project_id: int,
    tracker: Optional[flow_tracker.UserJobTracker] = None,
    speed_override: Optional[float] = None,
    issues: Optional[List[str]] = None,
    resolution: Optional[str] = None,
    upscale_preset: Optional[str] = None,
    output_path: Optional[Path] = None,
) -> Optional[str]:
    """Dynamically speed-up each scene clip by `speed_multiplier` (default 1.55x), trim to `duration_sec`, and merge.

    Scenes whose clip cannot be processed by ffmpeg are skipped but reported: appended to `issues` (when given) and
    logged on `tracker`, instead of silently disappearing from the master video."""
    def _note(msg: str) -> None:
        if issues is not None:
            issues.append(msg)
        if tracker:
            tracker.log(msg)

    conn = core_db.get_db()
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    scenes = conn.execute(
        "SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order ASC",
        (project_id,),
    ).fetchall()
    conn.close()
    if not proj or not scenes:
        return None

    proj_dict = dict(proj)
    speed = defaults.speed(speed_override or proj_dict.get("speed_multiplier"))
    speed = max(0.5, min(2.5, round(speed, 2)))

    from vforge.media import upscale as media_upscale

    res_mode = media_upscale.normalize_resolution(resolution)
    is_1080 = res_mode == "1080p"
    w, h = aspect_to_size(proj["aspect_ratio"], res_mode)
    fps = int(defaults.get("render_fps"))

    proj_dir = core_db.MEDIA_STORAGE_DIR / f"proj_{project_id}"
    trim_dir = proj_dir / ("_trimmed_1080p" if is_1080 else "_trimmed")
    trim_dir.mkdir(parents=True, exist_ok=True)

    trimmed_files: List[Path] = []
    voice_dir = proj_dir / "elevenlabs_voices"
    for sc in scenes:
        rel = sc["video_clip_relpath"]
        if not rel:
            continue
        raw_silent_cand = voice_dir / f"scene_{sc['id']}_raw_silent.mp4"
        src = raw_silent_cand if raw_silent_cand.exists() and raw_silent_cand.stat().st_size > 5000 else (core_db.PROJECT_ROOT / rel)
        if not src.exists() or src.stat().st_size < 5000:
            continue
        dur = max(0.5, float(sc["duration_sec"] or 4.0))
        t_out = trim_dir / f"trim_{sc['scene_order']:03d}_{sc['id']}_spd{int(speed*100)}.mp4"

        fitted_wav = voice_dir / f"scene_{sc['scene_order']:02d}_fitted.wav"
        if is_1080:
            eff_preset = media_upscale.normalize_preset(upscale_preset)
            vf_str = media_upscale.build_scale_sharpen_vf(w, h, preset=eff_preset, speed=speed, fps=fps)
            enc_preset = "slow" if eff_preset == "ultra" else ("veryfast" if eff_preset == "fast" else "medium")
            clip_crf = "16" if eff_preset == "ultra" else ("19" if eff_preset == "fast" else "17")
            color_flags = ["-profile:v", "high", "-pix_fmt", "yuv420p", "-video_track_timescale", "12288"]
            seg_timeout = 120
        else:
            vf_str = f"setpts=PTS/{speed:.2f},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps={fps}"
            enc_preset, clip_crf, color_flags, seg_timeout = "veryfast", "21", [], 45

        if fitted_wav.exists() and fitted_wav.stat().st_size > 1000:
            cmd_voiced = [
                "ffmpeg", "-y",
                "-i", str(src),
                "-i", str(fitted_wav),
                "-t", f"{dur:.2f}",
                "-vf", vf_str,
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "libx264", *color_flags, "-preset", enc_preset, "-crf", clip_crf,
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                "-shortest",
                str(t_out),
            ]
            try:
                subprocess.run(cmd_voiced, capture_output=True, check=True, timeout=seg_timeout)
            except Exception as exc:
                _note(f"⚠️ Cảnh #{sc['scene_order']} (id {sc['id']}): ffmpeg lỗi khi ghép giọng đọc: {_ffmpeg_error_tail(exc)}")
        else:
            # Apply speed-up filter (setpts=PTS/speed for video, atempo=speed for audio) and trim to target duration_sec
            cmd = [
                "ffmpeg", "-y",
                "-i", str(src),
                "-t", f"{dur:.2f}",
                "-vf", vf_str,
                "-af", f"atempo={speed:.2f}",
                "-c:v", "libx264", *color_flags, "-preset", enc_preset, "-crf", clip_crf if is_1080 else "22",
                "-c:a", "aac", "-ar", "44100", "-ac", "2",
                str(t_out),
            ]
            try:
                subprocess.run(cmd, capture_output=True, check=True, timeout=seg_timeout)
            except Exception:
                cmd_no_aud = [
                    "ffmpeg", "-y",
                    "-i", str(src),
                    "-t", f"{dur:.2f}",
                    "-vf", vf_str,
                    "-an",
                    "-c:v", "libx264", *color_flags, "-preset", enc_preset, "-crf", clip_crf if is_1080 else "22",
                    str(t_out),
                ]
                try:
                    subprocess.run(cmd_no_aud, capture_output=True, check=True, timeout=seg_timeout)
                except Exception as exc:
                    _note(f"⚠️ Cảnh #{sc['scene_order']} (id {sc['id']}): ffmpeg lỗi khi tăng tốc/cắt clip: {_ffmpeg_error_tail(exc)}")
        if t_out.exists() and t_out.stat().st_size > 1000:
            trimmed_files.append(t_out)

    if not trimmed_files:
        return None

    # Concatenate trimmed clips
    concat_txt = trim_dir / "concat.txt"
    concat_txt.write_text(
        "\n".join(f"file '{f.resolve().as_posix()}'" for f in trimmed_files) + "\n",
        encoding="utf-8",
    )
    merged_out = Path(output_path) if output_path is not None else (proj_dir / "merged_master.mp4")
    try:
        if is_1080:
            # All 1080p segments share identical H.264 High BT.709 24fps stream params -> lossless stream copy (-c:v copy)!
            concat_cmd = [
                "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                "-movflags", "+faststart",
                str(merged_out),
            ]
        else:
            concat_cmd = [
                "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-movflags", "+faststart",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                str(merged_out),
            ]
        subprocess.run(
            concat_cmd,
            capture_output=True,
            check=True,
            timeout=180 if is_1080 else 60,
        )
        if is_1080 and merged_out.is_file() and merged_out.resolve() != (proj_dir / "merged_master_1080p.mp4").resolve():
            import shutil as _shutil

            _shutil.copy2(merged_out, proj_dir / "merged_master_1080p.mp4")
        rel_merged = merged_out.relative_to(core_db.PROJECT_ROOT).as_posix()
        if output_path is None:
            c2 = core_db.get_db()
            c2.execute("UPDATE projects SET merged_video_relpath = ?, speed_multiplier = ?, updated_at = ? WHERE id = ?",
                       (rel_merged, speed, time.time(), project_id))
            c2.commit()
            c2.close()
        if tracker:
            tracker.log(f"🎞️ Đã tăng tốc {speed:.2f}x và ghép {len(trimmed_files)} cảnh thành video hoàn chỉnh ({w}x{h})!")
        return rel_merged
    except Exception as e:
        _note(f"⚠️ Lỗi khi ghép video: {_ffmpeg_error_tail(e)}")
        return None
