"""C-00: emoji log lines must never crash a worker/CLI when stdout is a cp1252 Windows console or a pipe."""
from __future__ import annotations

import io
import sys
import unittest
from unittest import mock

from flow_studio_app import flow_worker as fw
from flow_studio_app.console import ensure_utf8_streams, safe_print


def _cp1252_stream() -> io.TextIOWrapper:
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")


class Utf8Tests(unittest.TestCase):
    def test_tracker_log_survives_cp1252_stdout(self) -> None:
        tracker = fw.UserJobTracker()
        with mock.patch.object(sys, "stdout", _cp1252_stream()):
            tracker.log("🚀 Bắt đầu: dự án thử")
        self.assertIn("🚀", tracker.logs[-1])  # the in-memory log keeps the original text

    def test_safe_print_replaces_unencodable_characters(self) -> None:
        stream = _cp1252_stream()
        with mock.patch.object(sys, "stdout", stream):
            safe_print("✅ xong 🚀")
            stream.flush()
        self.assertIn(b"xong", stream.buffer.getvalue())

    def test_ensure_utf8_streams_switches_stdout_and_stderr(self) -> None:
        out, err = _cp1252_stream(), _cp1252_stream()
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            ensure_utf8_streams()
            print("✅ 🚀")
            print("❌ lỗi", file=sys.stderr)
            self.assertEqual("utf-8", sys.stdout.encoding.lower())
            self.assertEqual("utf-8", sys.stderr.encoding.lower())

    def test_ensure_utf8_streams_ignores_streams_without_reconfigure(self) -> None:
        with mock.patch.object(sys, "stdout", io.StringIO()), mock.patch.object(sys, "stderr", io.StringIO()):
            ensure_utf8_streams()  # must not raise


if __name__ == "__main__":
    unittest.main()
