"""Self-check of the pictures and clips of a video: contact sheets the agent can LOOK at, plus every check a machine can do.

What the machine checks (no guessing): the file exists, the format is genuine, the ratio and size are right, no two scenes
share a picture, the clip is as long as the plan says. What only eyes can check (a printed graphic present, left and right
sides of a garment the same colour, the number of drawstrings, the packaging text): the toolkit builds the sheets that put the
reference image next to each scene's frames, and a checklist of the questions to answer; `color_similarity` merely ranks
which scenes to look at first and is NOT a verdict. The questions come from `brief.json` (`checklist`), `--expect` and
generic defaults, so nothing here depends on a product.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

DEFAULT_QUESTIONS = [
    "Sản phẩm giống ảnh gốc: hình dáng, màu, bao bì, chữ và logo đọc được",
    "Hình in / chi tiết nhận dạng của sản phẩm có mặt đủ và đúng vị trí (không thiếu, không bịa thêm)",
    "Hai bên trái và phải của sản phẩm cùng màu, cùng chi tiết (không lệch màu, không đổi bên)",
    "Số lượng chi tiết đếm được (dây, nút, túi, quai...) đúng như ảnh gốc",
    "Người / tay / mặt không méo; cùng một nhân vật và bối cảnh ở mọi cảnh",
]


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("Không tìm thấy ffmpeg trong PATH.")
    return exe


def _run(cmd: List[str]) -> bool:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=300).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def frame_at(video: Path, seconds: float, out: Path) -> bool:
    out.parent.mkdir(parents=True, exist_ok=True)
    return _run([_ffmpeg(), "-y", "-v", "error", "-ss", f"{max(0.0, seconds):.2f}", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(out)]) and out.is_file()


def video_duration(video: Path) -> Optional[float]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        out = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video)], capture_output=True, text=True, timeout=30).stdout.strip()
        return float(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def contact_sheet(items: Sequence[Tuple[str, Path]], out: Path, cols: int = 4, cell_w: int = 270, cell_h: int = 480, labels: bool = True) -> bool:
    """One JPEG with every picture in a grid, numbered. Labels need drawtext; without it the sheet is made unlabelled."""
    items = [(label, p) for label, p in items if Path(p).is_file()]
    if not items:
        return False
    out.parent.mkdir(parents=True, exist_ok=True)

    def build(with_labels: bool) -> bool:
        cmd = [_ffmpeg(), "-y", "-v", "error"]
        chains = []
        for i, (label, path) in enumerate(items):
            cmd += ["-i", str(path)]
            chain = f"[{i}:v]scale={cell_w}:{cell_h}:force_original_aspect_ratio=decrease,pad={cell_w}:{cell_h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
            if with_labels:
                safe = str(label).replace("'", "").replace(":", "-").replace("\\", "")
                chain += f",drawtext=text='{safe}':x=8:y=8:fontsize=26:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=5"
            chains.append(chain + f"[t{i}]")
        n = len(items)
        rows = (n + cols - 1) // cols
        if n == 1:
            graph = chains[0].replace("[t0]", "[v]")
        else:
            layout = "|".join(f"{(i % cols) * cell_w}_{(i // cols) * cell_h}" for i in range(n))
            graph = ";".join(chains) + ";" + "".join(f"[t{i}]" for i in range(n)) + f"xstack=inputs={n}:layout={layout}:fill=black[v]"
        cmd += ["-filter_complex", graph, "-map", "[v]", "-frames:v", "1", "-q:v", "3", str(out)]
        return _run(cmd) and out.is_file()

    return (labels and build(True)) or build(False)


def color_similarity(a: Path, b: Path) -> Optional[float]:
    """0..1 overlap of the colour distributions of two pictures (16-level histogram of a 24x24 version). A ranking aid
    for "look at this scene first", never a verdict on whether a print or a colour is right."""
    def hist(p: Path) -> Optional[List[float]]:
        try:
            raw = subprocess.run([_ffmpeg(), "-v", "error", "-i", str(p), "-frames:v", "1", "-vf", "scale=24:24:flags=area,format=rgb24", "-f", "rawvideo", "-"],
                                 capture_output=True, timeout=60).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        if len(raw) < 24 * 24 * 3:
            return None
        bins = [0.0] * 4096
        for i in range(0, 24 * 24 * 3, 3):
            bins[((raw[i] >> 4) << 8) | ((raw[i + 1] >> 4) << 4) | (raw[i + 2] >> 4)] += 1.0
        total = sum(bins) or 1.0
        return [v / total for v in bins]

    ha, hb = hist(a), hist(b)
    if ha is None or hb is None:
        return None
    return round(sum(min(x, y) for x, y in zip(ha, hb)), 3)


def questions(brief: dict, extra: Sequence[str]) -> List[str]:
    """Generic defaults, then the ones the brief lists under `checklist`, then `--expect`; duplicates removed, order kept."""
    out: List[str] = []
    for q in [*DEFAULT_QUESTIONS, *[str(x) for x in (brief.get("checklist") or [])], *[str(x) for x in extra]]:
        q = q.strip()
        if q and q not in out:
            out.append(q)
    return out
