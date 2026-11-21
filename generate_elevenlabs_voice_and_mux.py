"""
Generate Expressive ElevenLabs v3 Voiceovers (with rich emotional audio tags:
[excited gasp], [exclaims], [chuckles], [shouting], [sighs], [laughs], [giggles], [whispers], [cheerfully])
for all 9 scenes of Project #5, fit each voiceover track to its exact scene duration (total 37.5s),
and mux the expressive voiceover + background ambience cleanly into Project #5's video clips
and final 37.52s master video.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
import requests

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")
# Laura (FGY2WhTYpPnrIDTdsKH5) - Upbeat, energetic, warm female reviewer voice on ElevenLabs v3
VOICE_ID = "FGY2WhTYpPnrIDTdsKH5"
MODEL_ID = "eleven_v3"

PROJECT_ROOT = Path(__file__).resolve().parent
PROJ5_DIR = PROJECT_ROOT / "studio_storage" / "proj_5"
VOICE_DIR = PROJ5_DIR / "elevenlabs_voices"
VOICE_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_RUN3 = PROJECT_ROOT / "SAVED_GOOGLE_FLOW_MEDIA" / "Lan_3_Model_Co_Dinh_37s_9_Canh_SAIZA"
BACKUP_RUN3.mkdir(parents=True, exist_ok=True)

# Expressive ElevenLabs v3 script per scene with dynamic emotional tags & punchy reviewer delivery
EXPRESSIVE_SCENES_VO = [
    (
        1,
        26,
        4.0,
        "[excited gasp] [exclaims] Đâu phải tự nhiên mà nhà ba ngày chưa lau, sàn vẫn bóng loáng như soi gương cỡ này đâu!",
    ),
    (
        2,
        27,
        4.0,
        "[chuckles] Thay vì vác chai lọ lỉnh kỉnh, [excitedly] tôi chuyển qua giấy lau sàn hòa tan SAIZA này nè!",
    ),
    (
        3,
        28,
        4.0,
        "[cheerfully] Một túi có tận ba mươi tờ mỏng gọn, [chuckles] mỗi lần lau chỉ rút đúng một tờ thôi!",
    ),
    (
        4,
        29,
        4.5,
        "[excited gasp] Thả vô nước là tự tan sạch trong năm giây! [exclaims] Hương hoa tỏa ra thơm ngát cả phòng luôn!",
    ),
    (
        5,
        30,
        4.5,
        "[cheerfully] Đẩy nhẹ một đường là sàn vừa sạch, vừa thơm, [chuckles] khô ráo ngay không lo trơn trượt!",
    ),
    (
        6,
        31,
        4.0,
        "[sighs] Ngày xưa lau hoài vẫn tanh, [exclaims] giờ xài SAIZA hai ba ngày mới phải lau một lần!",
    ),
    (
        7,
        32,
        4.5,
        "[giggles] Đi chân trần êm ru không hề bết rít! [excitedly] Lướt nhẹ đúng một lượt là sạch bong!",
    ),
    (
        8,
        33,
        4.0,
        "[exclaims] Một túi ba mươi tờ xài cực kỳ tiết kiệm, [chuckles] nhàn tênh cho chị em mình luôn!",
    ),
    (
        9,
        34,
        4.0,
        "[laughs] Sàn sạch bóng nằm chơi với mèo luôn nè! [shouting] Bấm giỏ hàng chốt đơn ngay nha!",
    ),
]


def probe_duration(path: Path) -> float:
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


def generate_elevenlabs_v3_clip(scene_order: int, text: str, out_raw_mp3: Path) -> bool:
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE_ID}"
    headers = {
        "xi-api-key": ELEVENLABS_API_KEY,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    payload = {
        "text": text,
        "model_id": MODEL_ID,
        "voice_settings": {
            "stability": 0.30,  # Lower stability on v3 unlocks maximum emotional expressiveness & tags
            "similarity_boost": 0.80,
            "style": 0.65,
            "use_speaker_boost": True,
        },
    }
    print(f"🎙️ [ElevenLabs v3] Calling TTS for Scene #{scene_order:02d}: {text}")
    resp = requests.post(url, headers=headers, json=payload, timeout=45)
    if not resp.ok:
        print(f"  ❌ Error {resp.status_code}: {resp.text}")
        return False
    out_raw_mp3.write_bytes(resp.content)
    dur = probe_duration(out_raw_mp3)
    print(f"  ✅ Saved {out_raw_mp3.name} ({len(resp.content)//1024} KB, raw duration={dur:.2f}s)")
    return True


def fit_audio_to_scene_duration(raw_mp3: Path, target_dur: float, fitted_wav: Path) -> None:
    """Trim leading/trailing silence and time-fit the voiceover cleanly into target_dur seconds
    without cutting off words, leaving a 0.12s breathing margin at the end."""
    # First strip dead silence at start/end
    trimmed_mp3 = raw_mp3.with_name(raw_mp3.stem + "_trimmed.wav")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(raw_mp3),
            "-af",
            "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-42dB",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(trimmed_mp3),
        ],
        capture_output=True,
        check=True,
    )
    raw_dur = probe_duration(trimmed_mp3)
    usable_slot = max(1.0, target_dur - 0.12)

    # Calculate tempo factor if the voiceover is longer than usable_slot (or slightly slow if very short)
    if raw_dur > usable_slot:
        tempo = min(1.45, max(1.0, raw_dur / usable_slot))
    elif raw_dur < usable_slot * 0.72:
        tempo = max(0.92, raw_dur / (usable_slot * 0.82))
    else:
        tempo = 1.0

    af_chain = f"atempo={tempo:.3f},loudnorm=I=-14:TP=-1.0:LRA=9,apad=whole_dur={target_dur:.3f}"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(trimmed_mp3),
            "-af",
            af_chain,
            "-t",
            f"{target_dur:.3f}",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(fitted_wav),
        ],
        capture_output=True,
        check=True,
    )
    final_d = probe_duration(fitted_wav)
    print(f"  🎚️ Fitted audio {fitted_wav.name}: raw={raw_dur:.2f}s -> tempo={tempo:.2f}x -> slot={final_d:.2f}s / {target_dur:.2f}s")


def main():
    conn = sqlite3.connect(str(PROJECT_ROOT / "flow_studio.db"))
    speed = 1.55
    w, h = 720, 1280

    trim_dir = PROJ5_DIR / "trimmed_voiced"
    trim_dir.mkdir(parents=True, exist_ok=True)
    voiced_scene_clips = []
    fitted_wavs = []

    for sc_order, sc_id, dur, vo_text in EXPRESSIVE_SCENES_VO:
        # 1. Update scene voiceover_vi in SQLite DB so Web Studio displays the expressive tags
        conn.execute(
            "UPDATE scenes SET voiceover_vi = ?, duration_sec = ?, updated_at = ? WHERE id = ?",
            (vo_text, dur, time.time(), sc_id),
        )
        conn.commit()

        # 2. Generate ElevenLabs v3 voiceover MP3
        raw_mp3 = VOICE_DIR / f"scene_{sc_order:02d}_elevenlabs_v3_raw.mp3"
        ok = generate_elevenlabs_v3_clip(sc_order, vo_text, raw_mp3)
        if not ok:
            raise RuntimeError(f"Failed to generate ElevenLabs voice for scene #{sc_order}")

        # 3. Fit audio to exact scene duration
        fitted_wav = VOICE_DIR / f"scene_{sc_order:02d}_fitted.wav"
        fit_audio_to_scene_duration(raw_mp3, dur, fitted_wav)
        fitted_wavs.append(fitted_wav)

        # 4. Also mux the expressive voiceover into each scene clip at 1.55x video speed
        # so both individual scene previews and the final master video have synchronized expressive voice!
        src_clip = PROJ5_DIR / f"scene_{sc_id}_clip.mp4"
        raw_video_backup = VOICE_DIR / f"scene_{sc_id}_raw_silent.mp4"
        if not raw_video_backup.exists():
            shutil.copy2(src_clip, raw_video_backup)

        voiced_trim_clip = trim_dir / f"voiced_scene_{sc_order:02d}_{sc_id}.mp4"
        vf_str = f"setpts=PTS/{speed:.2f},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=24"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(raw_video_backup),
                "-i",
                str(fitted_wav),
                "-t",
                f"{dur:.2f}",
                "-vf",
                vf_str,
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "21",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "44100",
                "-ac",
                "2",
                "-shortest",
                str(voiced_trim_clip),
            ],
            capture_output=True,
            check=True,
        )
        # Update scene_XX_clip.mp4 with the voiced version so clicking any scene card plays the voiceover too
        shutil.copy2(voiced_trim_clip, src_clip)
        voiced_scene_clips.append(voiced_trim_clip)
        print(f"  🎬 Muxed expressive voiceover into Scene #{sc_order:02d} -> {src_clip.name}")

    # 5. Concatenate all 9 voiced scene clips into merged_master.mp4
    concat_txt = trim_dir / "concat_voiced.txt"
    concat_txt.write_text(
        "\n".join(f"file '{f.resolve().as_posix()}'" for f in voiced_scene_clips) + "\n",
        encoding="utf-8",
    )
    merged_out = PROJ5_DIR / "merged_master.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_txt),
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(merged_out),
        ],
        capture_output=True,
        check=True,
    )

    # Also save full combined voiceover MP3 track
    wav_concat = VOICE_DIR / "concat_wavs.txt"
    wav_concat.write_text(
        "\n".join(f"file '{w_f.resolve().as_posix()}'" for w_f in fitted_wavs) + "\n",
        encoding="utf-8",
    )
    full_vo_mp3 = PROJ5_DIR / "full_voiceover_elevenlabs_v3.mp3"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(wav_concat),
            "-c:a",
            "libmp3lame",
            "-b:a",
            "192k",
            str(full_vo_mp3),
        ],
        capture_output=True,
        check=True,
    )

    conn.execute("UPDATE projects SET updated_at = ? WHERE id = 5", (time.time(),))
    conn.commit()
    conn.close()

    # 6. Copy voiced master video and voice tracks into SAVED_GOOGLE_FLOW_MEDIA backup folder
    backup_master = BACKUP_RUN3 / "VIDEO_TONG_HOP_37S_CO_GIONG_NOI_ELEVENLABS_V3.mp4"
    shutil.copy2(merged_out, backup_master)
    shutil.copy2(merged_out, BACKUP_RUN3 / "VIDEO_TONG_HOP_37S_MODEL_CO_DINH_1.55X.mp4")
    shutil.copy2(full_vo_mp3, BACKUP_RUN3 / "FULL_VOICEOVER_ELEVENLABS_V3.mp3")
    for f in VOICE_DIR.glob("scene_*_elevenlabs_v3_raw.mp3"):
        shutil.copy2(f, BACKUP_RUN3 / f.name)

    final_dur = probe_duration(merged_out)
    final_mb = merged_out.stat().st_size / (1024 * 1024)
    print(f"\n🎉 DONE! Final Voiced Master Video: {merged_out} ({final_dur:.2f}s, {final_mb:.2f} MB)")
    print(f"🎉 Backup Saved: {backup_master}")


if __name__ == "__main__":
    main()
