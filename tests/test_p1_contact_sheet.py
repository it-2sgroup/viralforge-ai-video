"""C-04: the keyframe contact sheet must be buildable on Windows (ffmpeg's `-pattern_type glob` is not supported there)."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from vforge.cli.commands import research as research_cmd


def _make_keyframes(folder: Path, count: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(1, count + 1):
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=size=720x1280:rate=1:duration=1",
             "-frames:v", "1", "-pix_fmt", "yuvj420p", str(folder / f"keyframe_{i:02d}.jpg")],
            check=True, capture_output=True,
        )


def _size(path: Path) -> tuple[int, int]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    w, h = out.split("x")
    return int(w), int(h)


class ContactSheetTests(unittest.TestCase):
    def test_builds_a_grid_for_a_partial_last_row(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kf = Path(tmp) / "keyframes"
            _make_keyframes(kf, 5)
            out = kf / "keyframes_contact_sheet.jpg"
            self.assertTrue(research_cmd.build_contact_sheet(kf, out, count=5, cols=3))
            self.assertTrue(out.is_file())
            w, h = _size(out)
            self.assertGreater(w, 3 * 360)  # 3 columns of 360px (+ padding)
            self.assertGreater(h, 2 * 640)  # 2 rows of 640px (+ padding)

    def test_returns_false_when_there_are_no_keyframes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kf = Path(tmp) / "keyframes"
            kf.mkdir()
            self.assertFalse(research_cmd.build_contact_sheet(kf, kf / "sheet.jpg", count=3))


if __name__ == "__main__":
    unittest.main()
