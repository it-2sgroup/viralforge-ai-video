"""720p -> 1080p Full HD video upscaling & restoration toolkit (`vforge.media.upscale`).

Google Flow renders raw scene clips at 720p (`720x1280` vertical / `1280x720` horizontal). This module provides
deterministic, cross-platform tools to render & upscale both standalone videos and full ViralForge projects (`merged_master`
+ individual scene clips) from 720p to crisp 1080p Full HD (`1080x1920` / `1920x1080`):

Presets:
  - `crisp` (default, 100% built-in `ffmpeg`): light spatial-temporal deblock (`hqdn3d`) -> high-precision Lanczos +
    full-chroma interpolation (`lanczos+accurate_rnd+full_chroma_int`) -> Contrast Adaptive Sharpening (`cas`) +
    micro-detail luma unsharp -> High-Profile H.264 BT.709 (`crf 17`, `+faststart`).
  - `ultra` (100% built-in `ffmpeg`): stronger non-local means / 3D restoration + Lanczos + stronger edge recovery +
    `slow` preset (`crf 16`) for hero commercial exports.
  - `fast` (100% built-in `ffmpeg`): single-pass Lanczos + CAS (`veryfast`, `crf 19`) for rapid previews.
  - `realesrgan` (optional neural 2x super-resolution): uses `realesrgan-ncnn-vulkan` when installed in
    `<workspace>/tools/realesrgan/` or `PATH` (configured via `REALESRGAN_BIN`), then downsamples cleanly to 1080p.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from vforge.config import defaults
from vforge.core import database as core_db
from vforge.core import paths as core_paths
from vforge.flow import tracker as flow_tracker

PRESETS: Dict[str, dict] = {
    "crisp": {
        "label": "Crisp 1080p (Lanczos + CAS · Khuyên dùng)",
        "hint": "Khử nhiễu nén AI nhẹ + nội suy Lanczos chính xác + làm nét thích ứng tương phản (CAS), nhanh và sắc nét",
    },
    "ultra": {
        "label": "Ultra Cinema 1080p (Khử nhiễu sâu + Nét cao cấp)",
        "hint": "Khử nhiễu nlmeans/3D + Lanczos full-chroma + CAS + mã hoá chậm CRF 16 cho bản xuất quảng cáo chủ lực",
    },
    "fast": {
        "label": "Fast 1080p (Lanczos nhanh)",
        "hint": "Nâng 720p lên 1080p tốc độ cao cho bản xem thử",
    },
    "realesrgan": {
        "label": "AI Real-ESRGAN 1080p (Cần cài realesrgan-ncnn-vulkan)",
        "hint": "Siêu phân giải mạng nơ-ron 2x rồi lấy mẫu xuống 1080p (chỉ dùng khi máy đã cài realesrgan-ncnn-vulkan)",
    },
}

RESOLUTIONS = ("720p", "1080p")
_FILTER_CACHE: Optional[Dict[str, bool]] = None


class UpscaleError(Exception):
    """Raised when an input file, preset, or ffmpeg/Real-ESRGAN upscale step fails."""


def normalize_resolution(value: Optional[str]) -> str:
    raw = str(value or "").strip().lower()
    if raw in ("1080", "1080p", "fhd", "fullhd", "full-hd"):
        return "1080p"
    if raw in ("720", "720p", "hd", ""):
        return "720p" if raw else ("1080p" if str(defaults.get("render_resolution")).strip().lower() in ("1080", "1080p", "fhd") else "720p")
    raise UpscaleError(f"Độ phân giải không hợp lệ: `{value}` (chọn `720p` hoặc `1080p`).")


def normalize_preset(value: Optional[str]) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        raw = str(defaults.get("upscale_preset") or "crisp").strip().lower()
    if raw not in PRESETS:
        raise UpscaleError(f"Preset nâng nét không hợp lệ: `{value}`. Chọn một trong: {', '.join(PRESETS)}.")
    return raw


def preset_catalog() -> List[dict]:
    caps = detect_capabilities()
    out = []
    for k, meta in PRESETS.items():
        available = True if k != "realesrgan" else bool(caps["realesrgan_bin"])
        out.append({"key": k, "label": meta["label"], "hint": meta["hint"], "available": available})
    return out


def _ffmpeg_filters() -> Dict[str, bool]:
    global _FILTER_CACHE
    if _FILTER_CACHE is not None:
        return _FILTER_CACHE
    wanted = ("cas", "hqdn3d", "nlmeans", "unsharp", "zscale")
    found = {k: False for k in wanted}
    try:
        res = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        text = res.stdout or ""
        for name in wanted:
            found[name] = f" {name} " in text
    except Exception:
        pass
    _FILTER_CACHE = found
    return found


def find_realesrgan_binary() -> Optional[str]:
    """Locate `realesrgan-ncnn-vulkan` without downloading anything."""
    configured = str(defaults.get("realesrgan_bin") or "").strip()
    if configured and Path(configured).is_file():
        return str(Path(configured).resolve())
    exe_names = ("realesrgan-ncnn-vulkan.exe", "realesrgan-ncnn-vulkan")
    try:
        ws_root = core_db.PROJECT_ROOT
        for sub in ("tools/realesrgan", "tools"):
            for exe in exe_names:
                cand = ws_root / sub / exe
                if cand.is_file():
                    return str(cand.resolve())
    except Exception:
        pass
    for exe in exe_names:
        which = shutil.which(exe)
        if which:
            return which
    return None


def detect_capabilities() -> dict:
    filters = _ffmpeg_filters()
    realesrgan = find_realesrgan_binary()
    return {
        "ffmpeg_available": shutil.which("ffmpeg") is not None,
        "ffprobe_available": shutil.which("ffprobe") is not None,
        "filters": dict(filters),
        "realesrgan_available": bool(realesrgan),
        "realesrgan_bin": realesrgan or "",
        "presets_available": [k for k in PRESETS if k != "realesrgan" or realesrgan],
    }


def probe_video(path: Path) -> dict:
    """Inspect a video's width, height, fps, duration, codec and audio presence via `ffprobe`."""
    if not path or not Path(path).is_file():
        raise UpscaleError(f"Không tìm thấy file video: `{path}`")
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration,size,bit_rate:stream=index,codec_type,codec_name,width,height,r_frame_rate",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=25,
        )
        data = json.loads(res.stdout or "{}")
    except Exception as exc:
        raise UpscaleError(f"Không đọc được thông số video `{path.name}` qua ffprobe: {exc}") from exc

    streams = data.get("streams") or []
    v_streams = [s for s in streams if s.get("codec_type") == "video"]
    if not v_streams:
        raise UpscaleError(f"File `{path.name}` không chứa luồng hình ảnh (video stream).")
    vs = v_streams[0]
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    fps_raw = str(vs.get("r_frame_rate") or "24/1")
    try:
        if "/" in fps_raw:
            n, d = fps_raw.split("/", 1)
            fps = round(float(n) / max(float(d), 1.0), 2)
        else:
            fps = round(float(fps_raw), 2)
    except ValueError:
        fps = float(defaults.get("render_fps"))
    fmt = data.get("format") or {}
    return {
        "width": int(vs.get("width") or 0),
        "height": int(vs.get("height") or 0),
        "codec": str(vs.get("codec_name") or ""),
        "fps": fps,
        "has_audio": has_audio,
        "duration": round(float(fmt.get("duration") or 0.0), 2),
        "size_kb": round(Path(path).stat().st_size / 1024, 1),
    }


def target_1080p_size(src_width: int = 0, src_height: int = 0, aspect_ratio: str = "") -> Tuple[int, int]:
    """Compute even-numbered Full HD 1080p target `(width, height)` preserving orientation & aspect ratio."""
    ar = (aspect_ratio or "").strip()
    if ar == "9:16":
        return 1080, 1920
    if ar == "16:9":
        return 1920, 1080
    if ar == "1:1":
        return 1080, 1080
    if ar == "3:4":
        return 1080, 1440
    if ar == "4:3":
        return 1440, 1080

    if src_width > 0 and src_height > 0:
        if src_width == src_height:
            return 1080, 1080
        if src_height > src_width:  # portrait (e.g. 720x1280 -> 1080x1920)
            w = 1080
            h = int(round(src_height * (1080.0 / src_width) / 2.0)) * 2
            return w, max(1080, h)
        # landscape (e.g. 1280x720 -> 1920x1080)
        h = 1080
        w = int(round(src_width * (1080.0 / src_height) / 2.0)) * 2
        return max(1080, w), h

    return 1080, 1920


def build_scale_sharpen_vf(
    width: int,
    height: int,
    *,
    preset: str = "crisp",
    speed: Optional[float] = None,
    fps: Optional[int] = None,
) -> str:
    """Build the ffmpeg `-vf` filter chain for 720p -> 1080p upscaling (optionally combined with timeline speed-up)."""
    flt = _ffmpeg_filters()
    chain: List[str] = []
    if speed is not None:
        chain.append(f"setpts=PTS/{speed:.2f}")

    if preset == "ultra":
        if flt.get("nlmeans"):
            chain.append("nlmeans=s=1.2:p=7:r=9")
        elif flt.get("hqdn3d"):
            chain.append("hqdn3d=1.6:1.6:3.0:3.0")
    elif preset == "crisp" and flt.get("hqdn3d"):
        chain.append("hqdn3d=1.0:1.0:2.2:2.2")

    scale_flags = "lanczos+accurate_rnd+full_chroma_int"
    chain.append(
        f"scale={width}:{height}:flags={scale_flags}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
    )

    if preset == "ultra":
        if flt.get("cas"):
            chain.append("cas=strength=0.52")
        if flt.get("unsharp"):
            chain.append("unsharp=5:5:0.42:3:3:0.0")
    elif preset == "crisp":
        if flt.get("cas"):
            chain.append("cas=strength=0.42")
            if flt.get("unsharp"):
                chain.append("unsharp=5:5:0.28:3:3:0.0")
        elif flt.get("unsharp"):
            chain.append("unsharp=5:5:0.55:3:3:0.0")
    elif preset == "fast":
        if flt.get("cas"):
            chain.append("cas=strength=0.35")
        elif flt.get("unsharp"):
            chain.append("unsharp=5:5:0.40:3:3:0.0")

    if fps is not None and int(fps) > 0:
        chain.append(f"fps={int(fps)}")
    return ",".join(chain)


def _upscale_with_realesrgan(
    src_path: Path,
    dst_path: Path,
    target_w: int,
    target_h: int,
    info: dict,
    target_fps: Optional[int],
    crf: int,
    timeout: int,
) -> None:
    bin_path = find_realesrgan_binary()
    if not bin_path:
        raise UpscaleError(
            "Chưa tìm thấy `realesrgan-ncnn-vulkan` trên máy (đặt biến `REALESRGAN_BIN` hoặc chép vào `<workspace>/tools/realesrgan/`). "
            "Hãy dùng `--preset crisp` hoặc `--preset ultra` (tích hợp sẵn trong ffmpeg, không cần cài thêm)."
        )
    fps_out = int(target_fps) if target_fps else max(24, int(round(info["fps"] or float(defaults.get("render_fps")))))
    with tempfile.TemporaryDirectory(prefix="vf_esrgan_") as tmp:
        tmp_root = Path(tmp)
        in_frames = tmp_root / "in_frames"
        out_frames = tmp_root / "out_frames"
        in_frames.mkdir()
        out_frames.mkdir()

        subprocess.run(
            ["ffmpeg", "-y", "-i", str(src_path), "-qscale:v", "2", str(in_frames / "frame_%06d.jpg")],
            capture_output=True,
            check=True,
            timeout=max(60, timeout // 3),
        )
        subprocess.run(
            [bin_path, "-i", str(in_frames), "-o", str(out_frames), "-s", "2", "-f", "jpg"],
            capture_output=True,
            check=True,
            timeout=timeout,
        )
        vf_down = (
            f"scale={target_w}:{target_h}:flags=lanczos+accurate_rnd+full_chroma_int:force_original_aspect_ratio=decrease,"
            f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2"
        )
        cmd = ["ffmpeg", "-y", "-framerate", str(fps_out), "-i", str(out_frames / "frame_%06d.jpg")]
        if info["has_audio"]:
            cmd.extend(["-i", str(src_path), "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "192k", "-shortest"])
        cmd.extend([
            "-vf", vf_down,
            "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-preset", "medium", "-crf", str(crf),
            "-movflags", "+faststart",
            str(dst_path),
        ])
        subprocess.run(cmd, capture_output=True, check=True, timeout=max(90, timeout // 2))


def upscale_video_file(
    src_path: Path,
    dst_path: Path,
    *,
    aspect_ratio: str = "",
    preset: Optional[str] = None,
    target_fps: Optional[int] = None,
    crf: Optional[int] = None,
    timeout: int = 600,
) -> dict:
    """Upscale a single video file (e.g. `720x1280`) to Full HD `1080p` (`1080x1920` / `1920x1080`).

    Writes atomically via a temporary sibling file so `src_path == dst_path` (in-place upgrade) is completely safe."""
    src_path = Path(src_path).resolve()
    dst_path = Path(dst_path).resolve()
    chosen_preset = normalize_preset(preset)
    info_before = probe_video(src_path)
    target_w, target_h = target_1080p_size(info_before["width"], info_before["height"], aspect_ratio)

    base_crf = int(crf if crf is not None else defaults.get("upscale_crf"))
    eff_crf = max(14, min(23, base_crf - (1 if chosen_preset == "ultra" else (-2 if chosen_preset == "fast" else 0))))
    enc_preset = "slow" if chosen_preset == "ultra" else ("veryfast" if chosen_preset == "fast" else "medium")

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = dst_path.parent / f".tmp_1080p_{os.getpid()}_{int(time.time() * 1000)}_{dst_path.name}"
    t0 = time.time()
    try:
        if chosen_preset == "realesrgan":
            _upscale_with_realesrgan(src_path, tmp_out, target_w, target_h, info_before, target_fps, eff_crf, timeout)
        else:
            vf_chain = build_scale_sharpen_vf(target_w, target_h, preset=chosen_preset, fps=target_fps)
            cmd = ["ffmpeg", "-y", "-i", str(src_path), "-vf", vf_chain]
            cmd.extend([
                "-c:v", "libx264",
                "-profile:v", "high",
                "-pix_fmt", "yuv420p",
                "-preset", enc_preset,
                "-crf", str(eff_crf),
                "-video_track_timescale", "12288",
                "-movflags", "+faststart",
            ])
            if info_before["has_audio"]:
                cmd.extend(["-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2"])
            else:
                cmd.append("-an")
            cmd.append(str(tmp_out))
            subprocess.run(cmd, capture_output=True, check=True, timeout=timeout)

        if not tmp_out.is_file() or tmp_out.stat().st_size < 1000:
            raise UpscaleError("File đầu ra 1080p trống hoặc bị lỗi.")
        os.replace(tmp_out, dst_path)
    except subprocess.CalledProcessError as exc:
        tmp_out.unlink(missing_ok=True)
        raw_err = (exc.stderr or b"").decode("utf-8", errors="replace") if isinstance(exc.stderr, (bytes, bytearray)) else str(exc.stderr or "")
        tail = " ".join(raw_err.split())[-320:]
        raise UpscaleError(f"ffmpeg lỗi khi nâng lên 1080p: {tail}") from exc
    except subprocess.TimeoutExpired as exc:
        tmp_out.unlink(missing_ok=True)
        raise UpscaleError(f"Quá thời gian chờ ({timeout}s) khi nâng chất lượng 1080p cho `{src_path.name}`.") from exc
    except Exception:
        tmp_out.unlink(missing_ok=True)
        raise

    info_after = probe_video(dst_path)
    return {
        "input": str(src_path),
        "output": str(dst_path),
        "preset": chosen_preset,
        "from_resolution": f"{info_before['width']}x{info_before['height']}",
        "to_resolution": f"{info_after['width']}x{info_after['height']}",
        "width": info_after["width"],
        "height": info_after["height"],
        "fps": info_after["fps"],
        "duration_sec": info_after["duration"],
        "size_kb": info_after["size_kb"],
        "elapsed_sec": round(time.time() - t0, 2),
    }


def upscale_project(
    project_id: int,
    *,
    preset: Optional[str] = None,
    scene_orders: Optional[List[int]] = None,
    include_all_scenes: bool = False,
    replace_master: bool = True,
    target_fps: Optional[int] = None,
    tracker: Optional[flow_tracker.UserJobTracker] = None,
) -> dict:
    """Upscale a project's `merged_master.mp4` (and optionally scene clips) from 720p to 1080p Full HD."""
    from vforge.media import assemble as media_assemble

    chosen_preset = normalize_preset(preset)
    conn = core_db.get_db()
    try:
        proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        scenes = [
            dict(r)
            for r in conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order ASC", (project_id,)).fetchall()
        ]
    finally:
        conn.close()

    if not proj:
        raise UpscaleError(f"Không tìm thấy dự án #{project_id}.")
    p_dict = dict(proj)
    ar = p_dict.get("aspect_ratio") or "9:16"
    proj_dir = core_db.MEDIA_STORAGE_DIR / f"proj_{project_id}"
    proj_dir.mkdir(parents=True, exist_ok=True)

    wanted_set = set(scene_orders or [])
    target_scenes = [
        s for s in scenes if include_all_scenes or int(s["scene_order"]) in wanted_set
    ]

    upscaled_scenes: List[dict] = []
    for sc in target_scenes:
        sid, od = int(sc["id"]), int(sc["scene_order"])
        rel_clip = (sc.get("video_clip_relpath") or "").strip()
        clip_path = core_paths.safe_join(core_db.PROJECT_ROOT, rel_clip) if rel_clip else None
        if clip_path is None or not clip_path.is_file():
            clip_path = proj_dir / f"scene_{sid}_clip.mp4"
        if not clip_path.is_file():
            continue
        if tracker:
            tracker.log(f"✨ [Cảnh #{od:02d}] Đang nâng chất lượng 720p → 1080p ({chosen_preset})...")
        backup_720 = proj_dir / f"scene_{sid}_clip_720p.mp4"
        before = probe_video(clip_path)
        if min(before["width"], before["height"]) < 1080 and not backup_720.exists():
            shutil.copy2(clip_path, backup_720)
        src_for_sc = backup_720 if backup_720.is_file() else clip_path
        rep = upscale_video_file(src_for_sc, clip_path, aspect_ratio=ar, preset=chosen_preset, target_fps=target_fps)
        raw_silent = proj_dir / "elevenlabs_voices" / f"scene_{sid}_raw_silent.mp4"
        if raw_silent.is_file():
            raw_720 = proj_dir / "elevenlabs_voices" / f"scene_{sid}_raw_silent_720p.mp4"
            if not raw_720.exists():
                shutil.copy2(raw_silent, raw_720)
            upscale_video_file(raw_720, raw_silent, aspect_ratio=ar, preset=chosen_preset, target_fps=target_fps)
        rep["scene_order"] = od
        rep["scene_id"] = sid
        upscaled_scenes.append(rep)
        if tracker:
            tracker.completed_steps += 1
            tracker.log(f"   ✅ [Cảnh #{od:02d}] Đã lên {rep['to_resolution']} ({rep['size_kb']} KB · {rep['elapsed_sec']}s)")

    # Master video: if missing (or if scenes were just upgraded), assemble or upscale to 1080p
    merged_rel = (p_dict.get("merged_video_relpath") or "").strip()
    merged_path = core_paths.safe_join(core_db.PROJECT_ROOT, merged_rel) if merged_rel else None
    if merged_path is None or not merged_path.is_file():
        merged_path = proj_dir / "merged_master.mp4"

    master_report: Optional[dict] = None
    out_1080 = proj_dir / "merged_master_1080p.mp4"
    backup_master_720 = proj_dir / "merged_master_720p.mp4"
    if merged_path.is_file():
        m_before = probe_video(merged_path)
        if min(m_before["width"], m_before["height"]) < 1080 and not backup_master_720.exists():
            shutil.copy2(merged_path, backup_master_720)
    else:
        m_before = None

    # Prefer rendering 1080p directly from original high-bitrate raw Flow scene clips (1 generation, maximum detail!)
    # whenever every scene of the project has its clip on disk; otherwise upscale existing `merged_master.mp4`.
    all_raw_clips_present = bool(scenes) and all(
        (
            (proj_dir / "elevenlabs_voices" / f"scene_{int(s['id'])}_raw_silent.mp4").is_file()
            or (
                s.get("video_clip_relpath")
                and (core_paths.safe_join(core_db.PROJECT_ROOT, s["video_clip_relpath"]) or Path("__none__")).is_file()
            )
            or (proj_dir / f"scene_{int(s['id'])}_clip.mp4").is_file()
        )
        for s in scenes
    )

    if all_raw_clips_present:
        t_asm = time.time()
        if tracker:
            tracker.log(
                f"🚀 Đang render 1080p Full HD trực tiếp từ {len(scenes)} clip gốc Google Flow chất lượng cao (`{chosen_preset}`)..."
            )
        target_out = merged_path if replace_master else out_1080
        rel_built = media_assemble.assemble_project_video(
            project_id,
            tracker=tracker,
            resolution="1080p",
            upscale_preset=chosen_preset,
            output_path=out_1080 if not replace_master else None,
        )
        if rel_built:
            built_file = core_db.PROJECT_ROOT / rel_built
            if built_file.resolve() != out_1080.resolve():
                shutil.copy2(built_file, out_1080)
            info_m = probe_video(out_1080)
            master_report = {
                "input": str(backup_master_720 if backup_master_720.is_file() else target_out),
                "output": str(out_1080),
                "preset": chosen_preset,
                "mode": "direct_from_raw_clips",
                "from_resolution": f"{m_before['width']}x{m_before['height']}" if m_before else "720x1280",
                "to_resolution": f"{info_m['width']}x{info_m['height']}",
                "width": info_m["width"],
                "height": info_m["height"],
                "fps": info_m["fps"],
                "duration_sec": info_m["duration"],
                "size_kb": info_m["size_kb"],
                "elapsed_sec": round(time.time() - t_asm, 2),
            }
            if tracker:
                tracker.completed_steps += 1
                tracker.log(
                    f"🎉 Đã render trực tiếp Master 1080p Full HD ({master_report['to_resolution']} · {master_report['size_kb']} KB · {master_report['elapsed_sec']}s)!"
                )

    if master_report is None and merged_path.is_file():
        if tracker:
            tracker.log(f"🚀 Đang render nâng chất lượng Master Video 720p → 1080p Full HD (`{chosen_preset}`)...")
        src_master = backup_master_720 if backup_master_720.is_file() else merged_path
        master_report = upscale_video_file(
            src_master,
            out_1080,
            aspect_ratio=ar,
            preset=chosen_preset,
            target_fps=target_fps,
        )
        master_report["mode"] = "upscaled_from_master"
        if replace_master:
            shutil.copy2(out_1080, merged_path)
            rel_m = merged_path.relative_to(core_db.PROJECT_ROOT).as_posix()
            c_up = core_db.get_db()
            try:
                c_up.execute("UPDATE projects SET merged_video_relpath = ?, updated_at = ? WHERE id = ?", (rel_m, time.time(), project_id))
                c_up.commit()
            finally:
                c_up.close()
        if tracker:
            tracker.completed_steps += 1
            tracker.log(
                f"🎉 Đã nâng cấp Master Video lên {master_report['to_resolution']} ({master_report['size_kb']} KB · {master_report['elapsed_sec']}s)!"
            )

    if not master_report and not upscaled_scenes:
        raise UpscaleError("Dự án chưa có video clip hoặc `merged_master.mp4` nào để nâng lên 1080p.")

    return {
        "project_id": project_id,
        "preset": chosen_preset,
        "master": master_report,
        "merged_1080p_relpath": out_1080.relative_to(core_db.PROJECT_ROOT).as_posix() if out_1080.is_file() else "",
        "scenes": upscaled_scenes,
    }


def run_upscale_project_worker(
    user_id: int,
    project_id: int,
    preset: str = "crisp",
    include_scenes: bool = False,
    target_fps: Optional[int] = None,
) -> None:
    """Background worker invoked by the Web Studio's 1080p Full HD upscale button."""
    tracker = flow_tracker.get_user_tracker(user_id)
    conn = core_db.get_db()
    try:
        sc_cnt = conn.execute("SELECT COUNT(*) FROM scenes WHERE project_id = ? AND video_clip_relpath != ''", (project_id,)).fetchone()[0]
    finally:
        conn.close()
    steps = (int(sc_cnt) if include_scenes else 0) + 1
    tracker.start(f"✨ Nâng chất lượng Video 720p → 1080p Full HD ({preset})", max(1, steps))
    try:
        res = upscale_project(
            project_id,
            preset=preset,
            include_all_scenes=include_scenes,
            replace_master=True,
            target_fps=target_fps,
            tracker=tracker,
        )
        m = res.get("master") or {}
        tracker.completed_steps = steps
        tracker.finish(
            True,
            f"🎉 Hoàn tất nâng cấp 1080p Full HD ({m.get('to_resolution', '1080p')} · {len(res.get('scenes') or [])} cảnh lẻ)!",
        )
    except Exception as exc:
        tracker.finish(False, f"❌ Lỗi khi nâng chất lượng 1080p: {exc}")
