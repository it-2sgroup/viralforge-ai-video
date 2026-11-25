"""The "Mở editor" button: manifest of a video's clips for the external editor, editor status / start, CORS and the UI."""
from __future__ import annotations

import json
import os
import socket
import unittest
from pathlib import Path
from unittest import mock

import vforge.core.database as db
import vforge.studio.server as srv
from vforge.studio import editor_bridge as eb
from tests.parity import fixtures as fx
from tests.parity import harness as H

ADMIN = {"id": 1, "role": "admin", "display_name": "Admin"}
STATIC = Path(srv.__file__).resolve().parent / "static"


def vf(*argv: str) -> tuple:
    code, out = H.run_vf(*argv, "--json")
    return code, H.extract_json(out)


def make_video(sb, slug="v1") -> int:
    vf("new", slug)
    fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
    (sb.projects / slug / "02_plan" / "plan.json").write_text(json.dumps(fx.make_plan("reference/demo_ref.png")), encoding="utf-8")
    assert vf("plan-validate", slug)[0] == 0
    return int(json.loads((sb.projects / slug / "project.json").read_text(encoding="utf-8"))["db_project_id"])


def scenes_of(pid: int):
    conn = db.get_db()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order", (pid,)).fetchall()]
    finally:
        conn.close()


def give_clip(sb, pid: int, sc: dict, trimmed: bool = False) -> None:
    rel = f"studio_storage/proj_{pid}/scene_{sc['id']}_clip.mp4"
    (sb.root / rel).parent.mkdir(parents=True, exist_ok=True)
    (sb.root / rel).write_bytes(b"raw-clip")
    conn = db.get_db()
    conn.execute("UPDATE scenes SET video_clip_relpath = ? WHERE id = ?", (rel, sc["id"]))
    conn.commit()
    conn.close()
    if trimmed:
        t = sb.root / "studio_storage" / f"proj_{pid}" / "_trimmed" / f"trim_{sc['scene_order']:03d}_{sc['id']}_spd155.mp4"
        t.parent.mkdir(parents=True, exist_ok=True)
        t.write_bytes(b"trimmed-clip")


def manifest(pid: int):
    conn = db.get_db()
    try:
        return eb.build_manifest(conn, pid)
    finally:
        conn.close()


class ManifestTests(unittest.TestCase):
    def test_not_ready_until_every_scene_has_a_clip(self) -> None:
        with H.sandbox() as sb:
            pid = make_video(sb)
            scenes = scenes_of(pid)
            m = manifest(pid)
            self.assertEqual((False, [1, 2, 3], []), (m["ready"], m["missing_scenes"], m["clips"]))
            give_clip(sb, pid, scenes[0])
            give_clip(sb, pid, scenes[2])
            m = manifest(pid)
            self.assertEqual((False, [2], [1, 3]), (m["ready"], m["missing_scenes"], [c["scene"] for c in m["clips"]]))
            give_clip(sb, pid, scenes[1])
            m = manifest(pid)
            self.assertEqual((True, [], [1, 2, 3]), (m["ready"], m["missing_scenes"], [c["scene"] for c in m["clips"]]))
            self.assertEqual({"raw"}, {c["kind"] for c in m["clips"]})
            self.assertTrue(all(c["url"].startswith("/media/studio_storage/proj_") for c in m["clips"]))

    def test_trimmed_shots_win_over_raw_clips_per_scene(self) -> None:
        with H.sandbox() as sb:
            pid = make_video(sb)
            scenes = scenes_of(pid)
            give_clip(sb, pid, scenes[0], trimmed=True)
            give_clip(sb, pid, scenes[1])  # no trimmed shot for this one
            give_clip(sb, pid, scenes[2], trimmed=True)
            m = manifest(pid)
            self.assertEqual(["trimmed", "raw", "trimmed"], [c["kind"] for c in m["clips"]])
            self.assertIn("/_trimmed/trim_001_", m["clips"][0]["url"])
            self.assertEqual(["scene_01.mp4", "scene_02.mp4", "scene_03.mp4"], [c["name"] for c in m["clips"]])

    def test_a_missing_file_counts_as_missing_even_if_the_db_row_has_a_path(self) -> None:
        with H.sandbox() as sb:
            pid = make_video(sb)
            scenes = scenes_of(pid)
            conn = db.get_db()
            conn.execute("UPDATE scenes SET video_clip_relpath = 'nope/missing.mp4' WHERE id = ?", (scenes[0]["id"],))
            conn.commit()
            conn.close()
            self.assertEqual([1, 2, 3], manifest(pid)["missing_scenes"])

    def test_unknown_video_is_none_and_the_api_says_404(self) -> None:
        with H.sandbox():
            self.assertIsNone(manifest(9999))
            with self.assertRaises(Exception) as ctx:
                srv.api_editor_manifest(9999, user=ADMIN)
            self.assertEqual(404, getattr(ctx.exception, "status_code", None))

    def test_api_returns_the_manifest(self) -> None:
        with H.sandbox() as sb:
            pid = make_video(sb)
            res = srv.api_editor_manifest(pid, user=ADMIN)
            self.assertTrue(res["ok"])
            self.assertEqual((pid, False), (res["manifest"]["project_id"], res["manifest"]["ready"]))


class StatusAndStartTests(unittest.TestCase):
    def test_unconfigured_editor_explains_the_setup_and_never_starts(self) -> None:
        with H.sandbox(), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OPENCUT_DIR", None)
            st = eb.status()
            self.assertEqual((False, False), (st["configured"], st["installed"]))
            self.assertIn("integrations/opencut/README.md", st["hint"])
            res = eb.start()
            self.assertFalse(res["started"])
            self.assertTrue(res["error"])
            self.assertFalse(srv.api_editor_start(user=ADMIN)["ok"])

    def test_settings_come_from_editor_json_and_env_overrides(self) -> None:
        with H.sandbox() as sb:
            (sb.root / "editor.json").write_text(json.dumps({"opencut_dir": "X:/nowhere", "port": 4123}), encoding="utf-8")
            os.environ.pop("OPENCUT_DIR", None)
            os.environ.pop("OPENCUT_PORT", None)
            st = eb.status()
            self.assertEqual((True, False, 4123, "http://localhost:4123"), (st["configured"], st["installed"], st["port"], st["url"]))
            self.assertIn("X:/nowhere", st["hint"])
            self.assertEqual(["http://localhost:4123", "http://127.0.0.1:4123"], eb.origins())
            with mock.patch.dict(os.environ, {"OPENCUT_PORT": "5000"}):
                self.assertEqual(5000, eb.status()["port"])

    def test_corrupt_editor_json_is_ignored(self) -> None:
        with H.sandbox() as sb:
            (sb.root / "editor.json").write_text("{not json", encoding="utf-8")
            os.environ.pop("OPENCUT_DIR", None)
            self.assertEqual((False, 3100), (eb.status()["configured"], eb.status()["port"]))

    def test_running_is_detected_by_the_port(self) -> None:
        with H.sandbox() as sb:
            srv_sock = socket.socket()
            srv_sock.bind(("127.0.0.1", 0))
            srv_sock.listen(1)
            port = srv_sock.getsockname()[1]
            try:
                (sb.root / "editor.json").write_text(json.dumps({"opencut_dir": "", "port": port}), encoding="utf-8")
                os.environ.pop("OPENCUT_DIR", None)
                st = eb.status()
                self.assertTrue(st["running"])
                self.assertEqual({"started": False}, {"started": eb.start()["started"]})  # already up: nothing to start
            finally:
                srv_sock.close()

    def test_start_launches_a_detached_dev_server_when_installed(self) -> None:
        with H.sandbox() as sb:
            app = sb.root / "oc" / "apps" / "web" / "node_modules" / "next" / "dist" / "bin"
            app.mkdir(parents=True)
            (app / "next").write_text("// stub", encoding="utf-8")
            (sb.root / "editor.json").write_text(json.dumps({"opencut_dir": str(sb.root / "oc"), "port": 45871}), encoding="utf-8")
            os.environ.pop("OPENCUT_DIR", None)
            self.assertTrue(eb.status()["installed"])
            calls = {}

            def fake_popen(cmd, **kw):
                calls["cmd"], calls["kw"] = cmd, kw
                return mock.Mock()

            ports = iter([False, False, True, True, True, True])
            with mock.patch.object(eb.subprocess, "Popen", side_effect=fake_popen), \
                    mock.patch.object(eb, "_port_open", side_effect=lambda p: next(ports)), \
                    mock.patch.object(eb.time, "sleep"), \
                    mock.patch.object(eb.shutil, "which", return_value="node"):
                res = eb.start()
            self.assertTrue(res["started"], res)
            self.assertEqual(["dev", "--turbopack", "-p", "45871"], calls["cmd"][2:])
            self.assertTrue(str(calls["kw"]["cwd"]).endswith(os.path.join("apps", "web")))
            self.assertTrue((sb.root / "debug" / "opencut.log").exists())

    def test_start_reports_a_missing_node(self) -> None:
        with H.sandbox() as sb:
            app = sb.root / "oc" / "apps" / "web" / "node_modules" / "next" / "dist" / "bin"
            app.mkdir(parents=True)
            (app / "next").write_text("// stub", encoding="utf-8")
            (sb.root / "editor.json").write_text(json.dumps({"opencut_dir": str(sb.root / "oc"), "port": 45872}), encoding="utf-8")
            os.environ.pop("OPENCUT_DIR", None)
            with mock.patch.object(eb, "_port_open", return_value=False), mock.patch.object(eb.shutil, "which", return_value=None):
                res = eb.start()
            self.assertFalse(res["started"])
            self.assertIn("Node.js", res["error"])


class CorsAndUiTests(unittest.TestCase):
    def test_only_the_editor_origin_may_call_the_api_from_another_port(self) -> None:
        from fastapi.testclient import TestClient

        client = TestClient(srv.app)
        allowed = eb.origins()[0]
        ok = client.options("/api/editor/status", headers={"Origin": allowed, "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization"})
        self.assertEqual(allowed, ok.headers.get("access-control-allow-origin"))
        self.assertIn("authorization", ok.headers.get("access-control-allow-headers", "").lower())
        self.assertNotIn("POST", ok.headers.get("access-control-allow-methods", ""))
        evil = client.options("/api/editor/status", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
        self.assertIsNone(evil.headers.get("access-control-allow-origin"))
        self.assertNotEqual("true", ok.headers.get("access-control-allow-credentials"))

    def test_the_editor_endpoints_need_a_login(self) -> None:
        from fastapi.testclient import TestClient

        client = TestClient(srv.app)
        for method, path in (("get", "/api/editor/status"), ("post", "/api/editor/start"), ("get", "/api/projects/1/editor-manifest")):
            self.assertEqual(401, getattr(client, method)(path).status_code, path)

    def test_ui_has_the_button_the_handler_and_the_import_link(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        js = (STATIC / "js" / "studio.js").read_text(encoding="utf-8")
        camp = (STATIC / "js" / "campaigns.js").read_text(encoding="utf-8")
        self.assertIn('id="openEditorBtn"', html)
        self.assertIn('data-ui="openEditorFromStudio"', html)
        for needle in ("/api/editor/status", "/api/editor/start", "/studio-import#api=", "openEditor"):
            self.assertIn(needle, js)
        self.assertIn('data-action="open-editor"', camp)

    def test_the_opencut_page_matches_the_link_format_the_ui_builds(self) -> None:
        page = (Path(__file__).resolve().parents[1] / "integrations" / "opencut" / "studio-import-page.tsx").read_text(encoding="utf-8")
        for needle in ("params.get(\"api\")", "params.get(\"project\")", "params.get(\"token\")", "/editor-manifest", "Authorization", "replaceState"):
            self.assertIn(needle, page)


if __name__ == "__main__":
    unittest.main()
