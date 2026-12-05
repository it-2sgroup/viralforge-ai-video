"""ElevenLabs v3 expressive voiceover: tags, fitting to the scene length, muxing."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import List

from vforge.config import defaults
from vforge.core import autonomy
from vforge.core import database as core_db
from vforge.core import paths as core_paths
from vforge.media import assemble as media_assemble
from vforge.flow import tracker as flow_tracker


_EXPRESSIVE_TAGS_CYCLE = [
    "[excited gasp] [exclaims]",
    "[chuckles] [excitedly]",
    "[cheerfully] [chuckles]",
    "[excited gasp] [exclaims]",
    "[cheerfully] [chuckles]",
    "[sighs] [exclaims]",
    "[giggles] [excitedly]",
    "[exclaims] [chuckles]",
    "[laughs] [shouting]",
]


def _ensure_expressive_tags(text: str, idx: int) -> str:
    """Ensure every scene voiceover includes ElevenLabs v3 expressive audio tags."""
    clean = (text or "").strip()
    if not clean:
        return ""
    if "[" in clean and "]" in clean:
        return clean
    tag_prefix = _EXPRESSIVE_TAGS_CYCLE[idx % len(_EXPRESSIVE_TAGS_CYCLE)]
    return f"{tag_prefix} {clean}"


def _probe_audio_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def run_elevenlabs_voice_worker(
    user_id: int,
    project_id: int,
    api_key_override: str = "",
    voice_id_override: str = "",
) -> None:
    """Generate ElevenLabs v3 expressive voiceovers for ANY project in the database,
    time-fit each voiceover to its scene duration_sec, mux into each scene clip at the project's
    speed_multiplier, and assemble the final voiced merged_master.mp4."""
    import os
    import shutil
    import requests
    from vforge.core.database import load_dotenv_file

    load_dotenv_file()
    tracker = flow_tracker.get_user_tracker(user_id)

    api_key = (api_key_override or os.environ.get("ELEVENLABS_API_KEY") or "").strip()
    voice_id = (voice_id_override or defaults.get("voice_id")).strip()
    model_id = defaults.get("voice_model").strip()

    if not api_key:
        tracker.start("Tạo Giọng Đọc Biểu Cảm ElevenLabs v3", 1)
        tracker.finish(False, "❌ Thiếu ELEVENLABS_API_KEY trong file .env hoặc trên giao diện!")
        return

    conn = core_db.get_db()
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not proj:
        conn.close()
        tracker.finish(False, f"❌ Không tìm thấy dự án #{project_id}")
        return

    scenes = conn.execute(
        "SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order ASC, id ASC",
        (project_id,),
    ).fetchall()
    conn.close()

    if not scenes:
        tracker.finish(False, "⚠️ Dự án chưa có cảnh nào.")
        return

    p_dict = dict(proj)
    speed = defaults.speed(p_dict.get("speed_multiplier"))
    ar = p_dict.get("aspect_ratio") or "9:16"
    w, h = media_assemble.aspect_to_size(ar)

    proj_dir = core_db.MEDIA_STORAGE_DIR / f"proj_{project_id}"
    voice_dir = proj_dir / "elevenlabs_voices"
    trim_dir = proj_dir / "trimmed_voiced"
    voice_dir.mkdir(parents=True, exist_ok=True)
    trim_dir.mkdir(parents=True, exist_ok=True)

    tracker.start(f"🎙️ ElevenLabs v3 Expressive Voiceover + Mux Video ({len(scenes)} cảnh · Tốc độ {speed:.2f}x)", len(scenes) + 1)

    voiced_clips: List[Path] = []
    fitted_wavs: List[Path] = []

    try:
        for idx, sc in enumerate(scenes):
            sc_id = sc["id"]
            sc_order = sc["scene_order"]
            dur = max(1.5, float(sc["duration_sec"] or 4.0))
            raw_vo = (sc["voiceover_vi"] or sc["description_vi"] or "").strip()
            expressive_vo = _ensure_expressive_tags(raw_vo, idx)

            if expressive_vo != raw_vo:
                c_up = core_db.get_db()
                c_up.execute("UPDATE scenes SET voiceover_vi = ?, updated_at = ? WHERE id = ?", (expressive_vo, time.time(), sc_id))
                c_up.commit()
                c_up.close()

            tracker.log(f"🎙️ [Cảnh #{sc_order:02d}] Đang gọi ElevenLabs ({model_id}): {expressive_vo}")
            url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
            headers = {
                "xi-api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            }
            payload = {
                "text": expressive_vo,
                "model_id": model_id,
                "voice_settings": {
                    "stability": 0.30,
                    "similarity_boost": 0.80,
                    "style": 0.65,
                    "use_speaker_boost": True,
                },
            }
            resp = requests.post(url, headers=headers, json=payload, timeout=45)
            fallback_voice = autonomy.get("fallback_voice_id")
            if not resp.ok and resp.status_code in (400, 402, 403, 404) and fallback_voice and fallback_voice != voice_id:
                # The configured voice was refused (not found / needs a paid plan): the person pre-approved a substitute.
                tracker.log(f"⚠️ ElevenLabs từ chối giọng `{voice_id}` ({resp.status_code}); dùng giọng dự phòng `fallback_voice_id` trong autonomy.json.")
                voice_id = fallback_voice
                resp = requests.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}", headers=headers, json=payload, timeout=45)
            if not resp.ok:
                tracker.finish(False, f"❌ Lỗi ElevenLabs API ở Cảnh #{sc_order:02d} ({resp.status_code}): {resp.text[:160]}")
                return

            raw_mp3 = voice_dir / f"scene_{sc_order:02d}_elevenlabs_v3_raw.mp3"
            raw_mp3.write_bytes(resp.content)

            # Trim silence and fit to exact scene duration
            trimmed_wav = voice_dir / f"scene_{sc_order:02d}_trimmed.wav"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(raw_mp3),
                    "-af", "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-42dB",
                    "-ar", "44100", "-ac", "2", str(trimmed_wav),
                ],
                capture_output=True, check=True, timeout=180,
            )
            raw_dur = _probe_audio_duration(trimmed_wav)
            usable_slot = max(1.0, dur - 0.12)
            if raw_dur > usable_slot:
                tempo = min(1.85, max(1.0, raw_dur / usable_slot))
            elif raw_dur < usable_slot * 0.72:
                tempo = max(0.92, raw_dur / (usable_slot * 0.82))
            else:
                tempo = 1.0

            fitted_wav = voice_dir / f"scene_{sc_order:02d}_fitted.wav"
            af_chain = f"atempo={tempo:.3f},loudnorm=I={defaults.get('loudness_lufs'):g}:TP={defaults.get('true_peak_db'):g}:LRA=9,apad=whole_dur={dur:.3f}"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(trimmed_wav),
                    "-af", af_chain, "-t", f"{dur:.3f}",
                    "-ar", "44100", "-ac", "2", str(fitted_wav),
                ],
                capture_output=True, check=True, timeout=180,
            )
            fitted_wavs.append(fitted_wav)
            tracker.log(f"   🎚️ Đã khớp thời lượng Cảnh #{sc_order:02d}: gốc {raw_dur:.2f}s -> tempo {tempo:.2f}x -> chuẩn {dur:.2f}s")

            # If scene has a video clip, mux the fitted voiceover into the scene clip at `speed`x
            db_clip = core_paths.safe_join(core_db.PROJECT_ROOT, sc["video_clip_relpath"])  # never outside the workspace
            src_clip = db_clip if db_clip is not None and db_clip.exists() else (proj_dir / f"scene_{sc_id}_clip.mp4")
            if src_clip.exists() and src_clip.stat().st_size > 5000:
                raw_silent = voice_dir / f"scene_{sc_id}_raw_silent.mp4"
                if not raw_silent.exists():
                    shutil.copy2(src_clip, raw_silent)

                voiced_clip = trim_dir / f"voiced_scene_{sc_order:02d}_{sc_id}.mp4"
                vf_str = f"setpts=PTS/{speed:.2f},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=24"
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-i", str(raw_silent), "-i", str(fitted_wav),
                        "-t", f"{dur:.2f}", "-vf", vf_str,
                        "-map", "0:v:0", "-map", "1:a:0",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                        "-shortest", str(voiced_clip),
                    ],
                    capture_output=True, check=True, timeout=180,
                )
                shutil.copy2(voiced_clip, src_clip)
                voiced_clips.append(voiced_clip)

            tracker.completed_steps = idx + 1

        # Save combined voiceover MP3
        if fitted_wavs:
            wav_concat = voice_dir / "concat_wavs.txt"
            wav_concat.write_text("\n".join(f"file '{wf.resolve().as_posix()}'" for wf in fitted_wavs) + "\n", encoding="utf-8")
            full_vo_mp3 = proj_dir / "full_voiceover_elevenlabs_v3.mp3"
            subprocess.run(
                ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(wav_concat), "-c:a", "libmp3lame", "-b:a", "192k", str(full_vo_mp3)],
                capture_output=True, check=True, timeout=180,
            )

        # Concatenate all voiced scene clips into merged_master.mp4
        if voiced_clips:
            concat_txt = trim_dir / "concat_voiced.txt"
            concat_txt.write_text("\n".join(f"file '{vc.resolve().as_posix()}'" for vc in voiced_clips) + "\n", encoding="utf-8")
            merged_out = proj_dir / "merged_master.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                    "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                    str(merged_out),
                ],
                capture_output=True, check=True, timeout=180,
            )
            rel_merged = merged_out.relative_to(core_db.PROJECT_ROOT).as_posix()
            c_m = core_db.get_db()
            c_m.execute("UPDATE projects SET merged_video_relpath = ?, updated_at = ? WHERE id = ?", (rel_merged, time.time(), project_id))
            c_m.commit()
            c_m.close()

        tracker.completed_steps = len(scenes) + 1
        tracker.finish(True, f"🎉 Đã tạo xong Giọng Đọc Biểu Cảm ElevenLabs v3 và ghép vào {len(voiced_clips)} cảnh video hoàn chỉnh!")
    except Exception as e:
        tracker.finish(False, f"❌ Lỗi khi tạo/ghép giọng đọc ElevenLabs: {e}")
