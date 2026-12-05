"""Finishing a master video without hand-written ffmpeg: a 3-panel cover with big text, subtitles from the script, music
under the voice, and the loudness standard, with text kept off the printed graphics.

What is here, and what is not:
- Everything is ffmpeg (a hard requirement of the toolkit anyway); the text is rendered with libass (`ass` filter), which
  every full ffmpeg build has. Without it the cover gets no text and subtitles stay an `.srt` file (reported, not hidden).
- Music: tracks come from `<workspace>/assets/music/library.json` and are used ONLY when the entry says `commercial_ok: true`
  (the person declares the licence), or the music is generated here (`synth:<style>`: a plain ambient pad made from sine
  waves, so there is nothing to license). The toolkit ships no third-party music.
- Text placement: the toolkit cannot see the picture. The agent looks at the frames and passes the region of the printed
  graphic (`--avoid-box`); `choose_text_band` then puts the text in the nearest free band, inside the platform safe zone.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

Box = Tuple[float, float, float, float]  # x, y, w, h as fractions of the frame

SAFE_TOP, SAFE_BOTTOM = 0.10, 0.82  # short-video apps cover the top and the bottom with their own UI
STYLES = {  # chord notes (Hz) of the generated pad
    "warm": (220.00, 261.63, 329.63, 392.00),
    "bright": (261.63, 329.63, 392.00, 523.25),
    "calm": (196.00, 246.94, 293.66, 392.00),
}


class ComposeError(Exception):
    """A request that cannot be fulfilled (missing track, unlicensed music, no ffmpeg ...)."""


@dataclass
class Cue:
    start: float
    end: float
    text: str


# ------------------------------------------------------------------------------------------------- text
def strip_tags(text: str) -> str:
    """Voiceover text without the ElevenLabs `[tags]`."""
    return re.sub(r"\s+", " ", re.sub(r"\[[^\]]*\]", " ", str(text or ""))).strip()


def wrap_text(text: str, max_chars: int = 22) -> List[str]:
    lines, cur = [], ""
    for word in text.split():
        if cur and len(cur) + 1 + len(word) > max_chars:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    return lines + ([cur] if cur else [])


def build_cues(scenes: Sequence[dict], max_chars: int = 22, max_lines: int = 2) -> List[Cue]:
    """One cue per chunk of at most `max_lines` lines, spread over its scene in proportion to the words; scene times are the
    running total of `duration_sec` (the master keeps each scene exactly that long)."""
    cues: List[Cue] = []
    t = 0.0
    for sc in scenes:
        dur = max(0.5, float(sc.get("duration_sec") or 3.0))
        lines = wrap_text(strip_tags(sc.get("voiceover_vi") or ""), max_chars)
        chunks = [lines[i:i + max_lines] for i in range(0, len(lines), max_lines)]
        weights = [max(1, sum(len(line.split()) for line in c)) for c in chunks]
        total = float(sum(weights)) or 1.0
        cursor = t
        for chunk, weight in zip(chunks, weights):
            span = dur * weight / total
            cues.append(Cue(round(cursor, 3), round(cursor + span - 0.04, 3), "\n".join(chunk)))
            cursor += span
        t += dur
    return cues


def _srt_time(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def to_srt(cues: Sequence[Cue]) -> str:
    return "\n".join(f"{i}\n{_srt_time(c.start)} --> {_srt_time(c.end)}\n{c.text}\n" for i, c in enumerate(cues, 1))


def _ass_time(sec: float) -> str:
    cs = int(round(max(0.0, sec) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def to_ass(cues: Sequence[Cue], width: int, height: int, top_frac: float, font: str = "Arial", size_frac: float = 0.036, bold: bool = True) -> str:
    """ASS file whose text is centred horizontally in the band starting at `top_frac` of the height (`\\an8` + margin)."""
    size = max(18, int(height * size_frac))
    margin_v = int(height * top_frac)
    head = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\nWrapStyle: 0\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{font},{size},&H00FFFFFF,&H000000FF,&H00000000,&H64000000,{-1 if bold else 0},0,0,0,100,100,0,0,1,{max(2, size // 12)},1,8,{int(width * 0.06)},{int(width * 0.06)},{margin_v},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    body = "".join(f"Dialogue: 0,{_ass_time(c.start)},{_ass_time(c.end)},Default,,0,0,0,,{c.text.replace(chr(10), chr(92) + 'N')}\n" for c in cues)
    return head + body


# ------------------------------------------------------------------------------------------------- placement
def parse_box(text: str) -> Box:
    """`x,y,w,h` as fractions of the frame (0..1)."""
    try:
        x, y, w, h = (float(p) for p in str(text).split(","))
    except ValueError:
        raise ComposeError(f"`--avoid-box {text}` phải là 4 số x,y,w,h (0..1), ví dụ 0.25,0.40,0.5,0.25.")
    if not all(0.0 <= v <= 1.0 for v in (x, y, w, h)) or w <= 0 or h <= 0:
        raise ComposeError(f"`--avoid-box {text}`: các số phải nằm trong 0..1 và w, h > 0.")
    return x, y, w, h


def choose_text_band(avoid: Sequence[Box], band_h: float = 0.14, prefer: str = "bottom") -> Dict[str, object]:
    """Top of a text band (fraction of the height) that stays clear of every region in `avoid` and inside the safe zone.

    Text spans the width, so only the vertical extent of a region matters. Candidates run from the preferred side
    towards the other; the first free one wins, else the one that overlaps least (reported as `overlaps`)."""
    bottom_first = [0.66, 0.58, 0.50, 0.42, 0.34, 0.26, 0.18, SAFE_TOP]
    candidates = [c for c in (bottom_first if prefer != "top" else list(reversed(bottom_first))) if c + band_h <= SAFE_BOTTOM + 0.001]

    def overlap(top: float) -> float:
        lo, hi = top, top + band_h
        return sum(max(0.0, min(hi, y + h) - max(lo, y)) for _x, y, _w, h in avoid)

    scored = [(overlap(c), i, c) for i, c in enumerate(candidates)]
    best = min(scored)
    free = next((c for ov, _i, c in scored if ov <= 0.005), None)
    top = free if free is not None else best[2]
    return {"top": top, "band_h": band_h, "overlaps": free is None, "position": "top" if top < 0.4 else "bottom"}


# ------------------------------------------------------------------------------------------------- ffmpeg helpers
def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise ComposeError("Không tìm thấy ffmpeg trong PATH.")
    return exe


def _run(cmd: List[str], cwd: Optional[Path] = None, timeout: int = 900) -> None:
    proc = subprocess.run(cmd, capture_output=True, cwd=str(cwd) if cwd else None, timeout=timeout)
    if proc.returncode != 0:
        raise ComposeError("ffmpeg lỗi: " + proc.stderr.decode("utf-8", "replace").strip()[-400:])


def ffmpeg_filters() -> set:
    try:
        out = subprocess.run([_ffmpeg(), "-hide_banner", "-filters"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError, ComposeError):
        return set()
    return {m.group(1) for m in re.finditer(r"^\s*[.TSC]{2,3}\s+(\w+)\s", out, flags=re.M)}


def probe_media(path: Path) -> Dict[str, object]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise ComposeError("Không tìm thấy ffprobe trong PATH.")
    data = json.loads(subprocess.run([ffprobe, "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json", str(path)],
                                     capture_output=True, text=True, timeout=60).stdout or "{}")
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    return {
        "width": int(video.get("width") or 0), "height": int(video.get("height") or 0),
        "duration": float((data.get("format") or {}).get("duration") or 0.0),
        "has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])),
    }


# ------------------------------------------------------------------------------------------------- music
def synth_music(out: Path, seconds: float, style: str = "warm") -> Path:
    """A plain ambient pad (a few sine waves, slow tremolo, low-pass, fades) written to `out`. Original audio: no licence."""
    notes = STYLES.get(style)
    if notes is None:
        raise ComposeError(f"Phong cách nhạc `{style}` không có (chọn: {', '.join(STYLES)}).")
    expr = "+".join(f"0.18*sin(2*PI*{f}*t)+0.06*sin(2*PI*{f * 2}*t)" for f in notes)
    seconds = max(1.0, float(seconds))
    af = f"lowpass=f=1800,tremolo=f=0.35:d=0.25,afade=t=in:st=0:d=1.5,afade=t=out:st={max(0.0, seconds - 2.0):.2f}:d=2"
    out.parent.mkdir(parents=True, exist_ok=True)
    _run([_ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i", f"aevalsrc={expr}:s=44100:d={seconds:.2f}", "-af", af, "-ac", "2", str(out)])
    return out


def library_track(workspace: Path, name: str) -> Path:
    """A track of `<workspace>/assets/music/library.json` that the person declared `commercial_ok: true`."""
    lib = Path(workspace) / "assets" / "music"
    try:
        entries = json.loads((lib / "library.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ComposeError(f"Chưa có thư viện nhạc: tạo `assets/music/library.json` trong workspace (mỗi bài: name, file, license, commercial_ok).")
    for e in entries if isinstance(entries, list) else []:
        if isinstance(e, dict) and str(e.get("name")) == name:
            if e.get("commercial_ok") is not True or not str(e.get("license") or "").strip():
                raise ComposeError(f"Bài `{name}` chưa được khai báo `commercial_ok: true` kèm `license`; không dùng cho video thương mại.")
            path = lib / str(e.get("file") or "")
            if not path.is_file():
                raise ComposeError(f"Bài `{name}` trỏ tới tệp không tồn tại: {path.name}.")
            return path
    raise ComposeError(f"Không có bài `{name}` trong assets/music/library.json.")


# ------------------------------------------------------------------------------------------------- cover
def make_cover(frames: Sequence[Path], out: Path, width: int, height: int, layout: str = "columns", text: str = "",
               top_frac: float = 0.12, font: str = "Arial", work_dir: Optional[Path] = None) -> Dict[str, object]:
    """Three pictures side by side (`columns`) or stacked (`rows`) in one frame, with optional big text; one JPEG."""
    if len(frames) != 3:
        raise ComposeError("Bìa ghép cần đúng 3 ảnh.")
    ffmpeg = _ffmpeg()
    out.parent.mkdir(parents=True, exist_ok=True)
    cell_w, cell_h = (width // 3, height) if layout == "columns" else (width, height // 3)
    cell_w, cell_h = cell_w - cell_w % 2, cell_h - cell_h % 2
    stack = "hstack" if layout == "columns" else "vstack"
    chains = ";".join(f"[{i}:v]scale={cell_w}:{cell_h}:force_original_aspect_ratio=increase,crop={cell_w}:{cell_h},setsar=1[c{i}]" for i in range(3))
    graph = f"{chains};[c0][c1][c2]{stack}=inputs=3,pad={width}:{height}:0:0,format=yuv420p[v]"
    notes: List[str] = []
    cwd = work_dir or out.parent
    ass_name = ""
    if text.strip():
        if "ass" in ffmpeg_filters():
            ass_name = ".cover_text.ass"
            cue = Cue(0.0, 1.0, "\n".join(wrap_text(text.strip().upper(), 14)))
            (Path(cwd) / ass_name).write_text(to_ass([cue], width, height, top_frac, font=font, size_frac=0.07), encoding="utf-8")
            graph = graph.replace("[v]", "[b];[b]ass=" + ass_name + "[v]")
        else:
            notes.append("ffmpeg này không có bộ lọc `ass` (libass): bìa không có chữ.")
    cmd = [ffmpeg, "-y", "-v", "error"]
    for f in frames:
        cmd += ["-i", str(Path(f).resolve())]
    cmd += ["-filter_complex", graph, "-map", "[v]", "-frames:v", "1", "-q:v", "2", str(out.resolve())]
    try:
        _run(cmd, cwd=Path(cwd))
    finally:
        if ass_name:
            (Path(cwd) / ass_name).unlink(missing_ok=True)
    return {"cover": str(out), "size": f"{width}x{height}", "layout": layout, "notes": notes}


# ------------------------------------------------------------------------------------------------- the video
def compose_video(
    source: Path,
    out: Path,
    ass_file: Optional[Path] = None,
    music: Optional[Path] = None,
    music_gain_db: float = -22.0,
    loudness_lufs: float = -14.0,
    true_peak_db: float = -1.0,
) -> Dict[str, object]:
    """Burn the ASS subtitles (if any), mix the music under the voice (ducked while the voice speaks), normalise loudness."""
    info = probe_media(source)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [_ffmpeg(), "-y", "-v", "error", "-i", str(Path(source).resolve())]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(Path(music).resolve())]
    loud = f"loudnorm=I={loudness_lufs:g}:TP={true_peak_db:g}:LRA=9"
    if music and info["has_audio"]:
        audio = (f"[1:a]volume={music_gain_db:g}dB[m];[0:a]asplit=2[v1][v2];[m][v2]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[duck];"
                 f"[v1][duck]amix=inputs=2:duration=first:dropout_transition=0,{loud}[a]")
    elif music:
        audio = f"[1:a]volume={music_gain_db + 8:g}dB,atrim=0:{float(info['duration']):.3f},{loud}[a]"
    elif info["has_audio"]:
        audio = f"[0:a]{loud}[a]"
    else:
        audio = ""
    vfilter = ""
    cwd = None
    if ass_file:
        cwd = Path(ass_file).parent
        vfilter = f"ass={Path(ass_file).name}"
    graph_parts = []
    if vfilter:
        graph_parts.append(f"[0:v]{vfilter}[v]")
    if audio:
        graph_parts.append(audio)
    if graph_parts:
        cmd += ["-filter_complex", ";".join(graph_parts)]
    cmd += ["-map", "[v]" if vfilter else "0:v:0"]
    if audio:
        cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k", "-ar", "44100"]
    cmd += ["-t", f"{float(info['duration']):.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(Path(out).resolve())]
    _run(cmd, cwd=cwd)
    return {"video": str(out), "audio": bool(audio), "music": bool(music), "subtitles_burned": bool(ass_file), "duration": info["duration"]}
