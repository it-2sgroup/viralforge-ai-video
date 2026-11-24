"""Brand-neutral, self-generated fixtures (no real product data, no secrets)."""
from __future__ import annotations

import subprocess
from pathlib import Path

LOCK = (
    "[CONSISTENCY LOCK: Same demo character (30 years old, short black hair, grey hoodie); "
    "same environment (bright minimal studio with a white desk); "
    "same product (matte blue demo bottle with a white cap)] "
)

SCENE_DURATIONS = [4.0, 2.0, 6.0]


def _ffmpeg(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True, capture_output=True)


def make_clip(path: Path, seconds: float = 8.0, size: str = "720x1280") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg([
        "-f", "lavfi", "-i", f"testsrc=size={size}:rate=24:duration={seconds}",
        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(path),
    ])
    return path


def make_wav(path: Path, seconds: float = 5.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg(["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", str(path)])
    return path


def make_ref_png(path: Path, text: str = "DEMO") -> Path:
    """Solid-colour PNG written with the standard library only (cv2/numpy are not guaranteed to be installed)."""
    import struct
    import zlib

    path.parent.mkdir(parents=True, exist_ok=True)
    width = height = 64
    colour = (200, 120, 40)
    raw = b"".join(b"\x00" + bytes(colour) * width for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)
    return path


def make_plan(ref_relpath: str, durations: list[float] | None = None) -> dict:
    durations = durations or SCENE_DURATIONS
    voices = [
        "[excited gasp] Xin chào, đây là sản phẩm demo!",
        "Sản phẩm này rất dễ dùng.",  # deliberately no emotion tag -> produces a warning
        "[cheerfully] Đặt hàng ngay hôm nay nhé!",
    ]
    scenes = []
    for i, dur in enumerate(durations, 1):
        scenes.append({
            "scene_order": i,
            "phase_label": f"SCENE-{i:02d}",
            "duration_sec": dur,
            "framing": "MEDIUM / POV",
            "camera_move": "push 1.00>1.10",
            "transition_type": "pushCut",
            "description_vi": f"Cảnh demo số {i}",
            "voiceover_vi": voices[(i - 1) % len(voices)],
            "on_screen_text": "",
            "ref_image_relpath": ref_relpath,
            "image_prompt": LOCK + f"Scene {i}: the character holds the blue demo bottle in a bright studio.",
            "video_prompt": LOCK + f"Scene {i}: the character raises the bottle and smiles, smooth handheld camera.",
        })
    return {
        "title": "Fixture Demo",
        "video_genre": "product-demo",
        "aspect_ratio": "9:16",
        "speed_multiplier": 1.55,
        "topic_or_product": "Demo Product",
        "reference_assets": [ref_relpath],
        "scenes": scenes,
    }


def make_bad_plan(ref_relpath_missing: str) -> dict:
    plan = make_plan(ref_relpath_missing)
    plan["scenes"][0]["image_prompt"] = "no lock prefix here"
    plan["scenes"][1]["video_prompt"] = plan["scenes"][1]["video_prompt"] + " Then a long stroke across the table."
    plan["scenes"][2]["duration_sec"] = 12.0
    return plan
