"""C-01: /media must only serve project media, never secrets, and must not be fooled by prefix-sharing folders."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException

import vforge.studio.server as srv


def _touch(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class MediaAllowlistTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.root = base / "app"
        self.root.mkdir()
        for rel in (
            ".env", "flow_cookies.txt", "flow_cookies.example.txt", "flow_studio.db", "flow_studio.db-wal", "vf.py",
            ".git/config", "studio_storage/chrome_flow_profile/Default/Cookies",
            "studio_storage/chrome_flow_profile_2/Default/Cookies", "studio_storage/.flow_browser.lock",
            "projects/p1/04_edit/merged_master.mp4", "projects/p1/.hidden/secret.txt",
            "reference/ref.png", "work_demo/pouch.png",
            "studio_storage/proj_7/scene_1_clip.mp4", "studio_storage/quick_playground/quick_1.mp4",
            "studio_storage/viral_refs_123/ref.mp4", "SAVED_GOOGLE_FLOW_MEDIA/backup.png",
        ):
            _touch(self.root / rel)
        # a sibling folder that shares the textual prefix of the root (".../app-secrets")
        _touch(base / "app-secrets" / "leak.txt", b"secret")
        self._patch = mock.patch.object(srv, "PROJECT_ROOT", self.root)
        self._patch.start()

    def tearDown(self) -> None:
        self._patch.stop()
        self._tmp.cleanup()

    def _status(self, rel: str) -> int:
        try:
            resp = srv.serve_media_file(rel)
        except HTTPException as exc:
            return exc.status_code
        self.assertTrue(Path(resp.path).is_file())
        return 200

    def test_project_media_is_served(self) -> None:
        for rel in (
            "projects/p1/04_edit/merged_master.mp4", "reference/ref.png", "work_demo/pouch.png",
            "studio_storage/proj_7/scene_1_clip.mp4", "studio_storage/quick_playground/quick_1.mp4",
            "studio_storage/viral_refs_123/ref.mp4",
        ):
            self.assertEqual(200, self._status(rel), rel)

    def test_secrets_and_runtime_state_are_never_served(self) -> None:
        for rel in (
            ".env", "flow_cookies.txt", "flow_cookies.example.txt", "flow_studio.db", "flow_studio.db-wal", "vf.py",
            ".git/config", "studio_storage/chrome_flow_profile/Default/Cookies",
            "studio_storage/chrome_flow_profile_2/Default/Cookies", "studio_storage/.flow_browser.lock",
            "projects/p1/.hidden/secret.txt", "SAVED_GOOGLE_FLOW_MEDIA/backup.png",
        ):
            self.assertEqual(404, self._status(rel), rel)

    def test_traversal_and_prefix_sharing_folders_are_rejected(self) -> None:
        for rel in ("../app-secrets/leak.txt", "projects/../.env", "projects/p1/../../.env", "..", ""):
            self.assertEqual(404, self._status(rel), rel)

    def test_directories_and_missing_files_are_404(self) -> None:
        self.assertEqual(404, self._status("projects"))
        self.assertEqual(404, self._status("projects/p1/nope.mp4"))


if __name__ == "__main__":
    unittest.main()
