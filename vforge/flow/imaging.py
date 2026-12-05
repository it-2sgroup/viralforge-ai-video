"""What gets saved from Google Flow must be checked: real picture format, full resolution, the right aspect ratio, and
never the same picture under two scenes.

Flow was seen to (a) hand out a 286x512 thumbnail, (b) serve WebP bytes that were saved as `.jpg`, (c) return a
landscape 1376x768 sheet with three copies of the picture side by side, (d) give one scene's result to another scene when
several renders ran at once. `process_scene_image` repairs what can be repaired (format, tiles, a small aspect error) and
reports the rest; `verify_scene_media` is the after-the-run audit (missing, too small, wrong ratio, duplicates).

Only the standard library and `ffmpeg`/`ffprobe` are used (the toolkit already requires them).
"""
from __future__ import annotations

import hashlib
import re
import shutil
import struct
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

PNG_SIG = b"\x89PNG\r\n\x1a\n"
ASPECT_TOLERANCE = 0.08  # relative difference of w/h that is repaired by a centre crop instead of rejected
TILE_TOLERANCE = 0.12  # how close one tile of a repeated sheet must be to the wanted ratio
TILE_MAX_DIFF = 14.0  # mean grey difference (0-255) under which two tiles count as the same picture
CLIP_SAME_BITS = 4  # all of start / middle / end within this many bits of 64: the same clip
NEAR_DUPLICATE_BITS = 2  # average-hash distance (of 64) under which two different scenes count as the same picture


# ------------------------------------------------------------------------------------------------- format / size
def sniff_format(data: bytes) -> str:
    """`png` | `jpeg` | `webp` | `gif` | `unknown`, from the first bytes (never from the file name)."""
    head = bytes(data[:16])
    if head.startswith(PNG_SIG):
        return "png"
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return "unknown"


def extension_for(fmt: str) -> str:
    return {"png": ".png", "jpeg": ".jpg", "webp": ".webp", "gif": ".gif"}.get(fmt, "")


def image_size(data: bytes) -> Optional[Tuple[int, int]]:
    """(width, height) read from the header of a PNG / JPEG / WebP; None when it cannot be read."""
    fmt = sniff_format(data)
    try:
        if fmt == "png" and len(data) >= 24:
            w, h = struct.unpack(">II", data[16:24])
            return int(w), int(h)
        if fmt == "jpeg":
            i, n = 2, len(data)
            while i + 9 < n:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker == 0xFF:
                    i += 1
                    continue
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                    i += 2
                    continue
                seg = struct.unpack(">H", data[i + 2:i + 4])[0]
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return int(w), int(h)
                i += 2 + seg
            return None
        if fmt == "webp" and len(data) >= 30:
            kind = data[12:16]
            if kind == b"VP8 ":
                return struct.unpack("<H", data[26:28])[0] & 0x3FFF, struct.unpack("<H", data[28:30])[0] & 0x3FFF
            if kind == b"VP8L":
                b0, b1, b2, b3 = data[21], data[22], data[23], data[24]
                return 1 + (b0 | ((b1 & 0x3F) << 8)), 1 + ((b1 >> 6) | (b2 << 2) | ((b3 & 0x0F) << 10))
            if kind == b"VP8X":
                return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
    except (struct.error, IndexError):
        return None
    return None


def probe_size(path: Path) -> Optional[Tuple[int, int]]:
    """(width, height) of an image or video file via ffprobe; None when ffprobe is missing or cannot read it."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not Path(path).is_file():
        return None
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(path)],
            capture_output=True, text=True, timeout=30,
        ).stdout.strip().splitlines()
        m = re.match(r"^(\d+)x(\d+)$", out[0].strip()) if out else None
        return (int(m.group(1)), int(m.group(2))) if m else None
    except (OSError, subprocess.SubprocessError):
        return None


def aspect_value(aspect: str) -> float:
    """`9:16` -> width / height (0.5625). A malformed value means 9:16."""
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*[:/x]\s*(\d+(?:\.\d+)?)\s*$", str(aspect or ""))
    if not m or float(m.group(2)) <= 0 or float(m.group(1)) <= 0:
        return 9 / 16
    return float(m.group(1)) / float(m.group(2))


# ------------------------------------------------------------------------------------------------- URLs
_FIFE_SUFFIX = re.compile(r"=[swh]\d+[^/?#=]*$", re.IGNORECASE)


def full_res_candidates(url: str) -> List[str]:
    """URLs to try, best first. A thumbnail URL ends in a size option (`=w286-h512...`, `=s286`); `=s0` asks for the
    original. The URL as found is always the last candidate, so nothing is lost when Flow ignores the option."""
    url = str(url or "").strip()
    if not url.startswith(("http://", "https://")):
        return []
    out: List[str] = []
    m = _FIFE_SUFFIX.search(url)
    if m:
        out.append(url[:m.start()] + "=s0")
    out.append(url)
    return list(dict.fromkeys(out))


# ------------------------------------------------------------------------------------------------- one saved picture
@dataclass
class ImageResult:
    ok: bool
    path: Optional[Path] = None
    width: int = 0
    height: int = 0
    source_format: str = "unknown"
    source_size: Tuple[int, int] = (0, 0)
    actions: List[str] = field(default_factory=list)
    issues: List[str] = field(default_factory=list)

    def summary(self) -> str:
        return "; ".join(self.issues) if self.issues else ("đã xử lý: " + ", ".join(self.actions) if self.actions else "ổn")


def _crop_box_for_aspect(w: int, h: int, target: float) -> Tuple[int, int, int, int]:
    """Largest centred box of ratio `target` inside w x h, even-sized: (cw, ch, x, y)."""
    if w / h > target:
        ch = h
        cw = int(round(h * target))
    else:
        cw = w
        ch = int(round(w / target))
    cw, ch = max(2, cw - cw % 2), max(2, ch - ch % 2)
    return cw, ch, (w - cw) // 2, (h - ch) // 2


def _tiles_repeat(path: Path, w: int, h: int, k: int) -> bool:
    """True when the first two of `k` side-by-side tiles of the picture are (nearly) the same picture. A genuine 16:9 photo
    has the same ratio as a sheet of three portraits, so the ratio alone cannot tell them apart; the pixels can."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    tile_w = w // k
    samples = []
    for i in (0, 1):
        try:
            raw = subprocess.run(
                [ffmpeg, "-v", "error", "-i", str(path), "-frames:v", "1", "-vf", f"crop={tile_w}:{h}:{i * tile_w}:0,scale=16:28:flags=area,format=gray", "-f", "rawvideo", "-"],
                capture_output=True, timeout=60,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return False
        if len(raw) < 16 * 28:
            return False
        samples.append(raw[:16 * 28])
    diff = sum(abs(a - b) for a, b in zip(*samples)) / float(16 * 28)
    return diff <= TILE_MAX_DIFF


def process_scene_image(raw: bytes, dest: Path, aspect: str = "9:16", min_short_side: int = 540) -> ImageResult:
    """Turn the bytes Flow gave into a real JPEG at `dest` (the `.jpg` name stays truthful), in the right ratio.

    Repairs: any format -> JPEG; a sheet of 2-4 side-by-side copies -> the first copy; an aspect error up to 8% -> centre
    crop. Rejects (`ok=False`, nothing written): not an image, unreadable size, a ratio that is far off and is not a sheet
    of copies, or a short side under `min_short_side` (a thumbnail)."""
    res = ImageResult(ok=False)
    fmt = sniff_format(raw)
    res.source_format = fmt
    if fmt in ("unknown", "gif") or len(raw) < 1000:
        res.issues.append(f"không phải ảnh hợp lệ (định dạng `{fmt}`, {len(raw)} byte)")
        return res
    size = image_size(raw)
    ffmpeg = shutil.which("ffmpeg")
    tmp = Path(dest).with_name(f".{Path(dest).stem}.incoming{extension_for(fmt)}")
    try:
        tmp.write_bytes(raw)
        if size is None:
            size = probe_size(tmp)
        if size is None:
            res.issues.append("không đọc được kích thước ảnh")
            return res
        w, h = size
        res.source_size = size
        target = aspect_value(aspect)
        crop: Optional[Tuple[int, int, int, int]] = None

        if h > 0 and w / h > target * (1 + ASPECT_TOLERANCE) and target < 1:
            for k in (3, 2, 4):  # a landscape sheet that repeats the portrait picture
                tile_w = w // k
                if abs((tile_w / h) / target - 1) <= TILE_TOLERANCE and _tiles_repeat(tmp, w, h, k):
                    tw = tile_w - tile_w % 2
                    cw, ch, x, y = _crop_box_for_aspect(tw, h, target)
                    crop = (cw, ch, x, y)  # x is relative to the first tile, which starts at 0
                    res.actions.append(f"cắt bản đầu của ảnh ghép {k} bản lặp ({w}x{h})")
                    break
        if crop is None and abs((w / h) / target - 1) > ASPECT_TOLERANCE:
            res.issues.append(f"sai tỉ lệ khung: {w}x{h} (cần {aspect})")
            return res
        if crop is None and abs((w / h) / target - 1) > 0.005:
            crop = _crop_box_for_aspect(w, h, target)
            res.actions.append(f"cắt giữa về tỉ lệ {aspect}")

        out_w, out_h = (crop[0], crop[1]) if crop else (w, h)
        if min(out_w, out_h) < int(min_short_side):
            res.issues.append(f"ảnh quá nhỏ ({out_w}x{out_h}, cạnh ngắn tối thiểu {int(min_short_side)}); có thể là bản thu nhỏ")
            return res

        if fmt == "jpeg" and crop is None:
            Path(dest).write_bytes(raw)
        else:
            if not ffmpeg:
                res.issues.append("cần ffmpeg để chuẩn hoá ảnh về JPEG/đúng tỉ lệ nhưng không tìm thấy")
                return res
            cmd = [ffmpeg, "-y", "-v", "error", "-i", str(tmp)]
            if crop:
                cmd += ["-vf", f"crop={crop[0]}:{crop[1]}:{crop[2]}:{crop[3]}"]
            cmd += ["-frames:v", "1", "-q:v", "2", "-pix_fmt", "yuvj420p", str(dest)]
            proc = subprocess.run(cmd, capture_output=True, timeout=60)
            if proc.returncode != 0 or not Path(dest).is_file():
                res.issues.append("ffmpeg không chuyển được ảnh sang JPEG: " + proc.stderr.decode("utf-8", "replace").strip()[-160:])
                return res
            if fmt != "jpeg":
                res.actions.append(f"đổi {fmt.upper()} → JPEG thật")
        res.ok, res.path, res.width, res.height = True, Path(dest), out_w, out_h
        return res
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


# ------------------------------------------------------------------------------------------------- the audit
def file_md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_duration(path: Path) -> Optional[float]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not Path(path).is_file():
        return None
    try:
        out = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True, timeout=30).stdout.strip()
        return float(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def clip_hashes(path: Path) -> Optional[List[int]]:
    """Perceptual hashes of a clip at its start, middle and end. Two DIFFERENT scenes often start alike (same table, same
    product: the consistency lock makes them so) but never look alike all the way through."""
    dur = probe_duration(path)
    if not dur:
        return None
    hashes = [average_hash(path, is_video=True, at=t) for t in (min(0.5, dur / 4), dur / 2, max(0.0, dur - 0.5))]
    return None if any(h is None for h in hashes) else hashes  # type: ignore[return-value]


def average_hash(path: Path, is_video: bool = False, at: float = 0.5) -> Optional[int]:
    """64-bit perceptual hash (8x8 grey, above/below the mean) of an image or of the frame at `at` seconds of a video."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not Path(path).is_file():
        return None
    cmd = [ffmpeg, "-v", "error"]
    if is_video:
        cmd += ["-ss", f"{max(0.0, at):.2f}"]
    cmd += ["-i", str(path), "-frames:v", "1", "-vf", "scale=8:8:flags=area,format=gray", "-f", "rawvideo", "-"]
    try:
        data = subprocess.run(cmd, capture_output=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    if len(data) < 64:
        return None
    px = data[:64]
    mean = sum(px) / 64.0
    return sum(1 << i for i, v in enumerate(px) if v >= mean)


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def verify_scene_media(
    entries: Dict[int, Path],
    kind: str = "image",
    aspect: str = "9:16",
    min_short_side: int = 540,
    near_duplicates: bool = True,
) -> List[dict]:
    """Audit saved media (`{scene_order: file}`): missing/unreadable, wrong extension for the bytes, too small, wrong ratio,
    identical files (md5) and near-identical pictures under different scenes. Returns issue dicts
    `{scene, code, severity, detail}`; `severity` is `error` for anything that means a scene must be redone."""
    issues: List[dict] = []
    target = aspect_value(aspect)

    def add(scene: int, code: str, detail: str, severity: str = "error") -> None:
        issues.append({"scene": int(scene), "code": code, "severity": severity, "detail": detail})

    present: Dict[int, Path] = {}
    for order, path in sorted(entries.items()):
        p = Path(path)
        if not p.is_file() or p.stat().st_size == 0:
            add(order, "missing", f"không có tệp `{p.name}`")
            continue
        present[int(order)] = p
        size: Optional[Tuple[int, int]] = None
        if kind == "image":
            with open(p, "rb") as fh:
                head = fh.read(64 * 1024)
            fmt = sniff_format(head)
            size = image_size(head) or probe_size(p)
            if fmt == "unknown":
                add(order, "unreadable", f"`{p.name}` không phải ảnh hợp lệ")
                continue
            ext = p.suffix.lower()
            if extension_for(fmt) and ext in (".jpg", ".jpeg", ".png", ".webp") and ext != extension_for(fmt):
                add(order, "wrong_extension", f"`{p.name}` thực chất là {fmt.upper()} nhưng đuôi là `{ext}`", "warning")
        else:
            size = probe_size(p)
        if size is None:
            add(order, "unreadable", f"không đọc được kích thước của `{p.name}`")
            continue
        w, h = size
        if min(w, h) < int(min_short_side) and kind == "image":
            add(order, "too_small", f"`{p.name}` chỉ {w}x{h} (cạnh ngắn tối thiểu {int(min_short_side)}): có thể là bản thu nhỏ")
        if h and abs((w / h) / target - 1) > ASPECT_TOLERANCE:
            add(order, "wrong_aspect", f"`{p.name}` là {w}x{h}, tỉ lệ không phải {aspect}")

    by_md5: Dict[str, List[int]] = {}
    for order, p in present.items():
        by_md5.setdefault(file_md5(p), []).append(order)
    dup_scenes: set = set()
    for group in by_md5.values():
        if len(group) > 1:
            dup_scenes.update(group)
            for order in group:
                others = ", ".join(f"#{o:02d}" for o in group if o != order)
                add(order, "duplicate", f"trùng hệt (md5) với cảnh {others}: gần như chắc chắn bị gán nhầm kết quả")

    if near_duplicates and kind != "image":
        # The same clip fetched twice is not byte-identical (Flow re-encodes / re-signs it), so md5 misses it: compare how the
        # clips look at start, middle AND end. All three alike = the same video under two scenes (an error).
        sets = {o: clip_hashes(p) for o, p in present.items() if o not in dup_scenes}
        keys = sorted(k for k, v in sets.items() if v)
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                if all(hamming(x, y) <= CLIP_SAME_BITS for x, y in zip(sets[a], sets[b])):
                    for me, other in ((a, b), (b, a)):
                        add(me, "duplicate_clip", f"clip giống cảnh #{other:02d} từ đầu tới cuối (cùng một video được gán cho hai cảnh)")
    elif near_duplicates:
        hashes = {o: average_hash(p, is_video=False) for o, p in present.items() if o not in dup_scenes}
        keys = sorted(k for k, v in hashes.items() if v is not None)
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                if hamming(hashes[a], hashes[b]) <= NEAR_DUPLICATE_BITS:
                    add(a, "near_duplicate", f"hình gần như giống cảnh #{b:02d}; kiểm tra bằng mắt xem có bị gán nhầm không", "warning")
                    add(b, "near_duplicate", f"hình gần như giống cảnh #{a:02d}; kiểm tra bằng mắt xem có bị gán nhầm không", "warning")
    return issues


def errors_only(issues: Iterable[dict]) -> List[dict]:
    return [i for i in issues if i.get("severity") == "error"]


def scenes_with_errors(issues: Iterable[dict]) -> List[int]:
    return sorted({int(i["scene"]) for i in errors_only(issues)})
