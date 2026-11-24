"""Phase 6: Web Studio hardening. Written before the fixes: authenticated media, ownership, login throttling, logout and
password change, upload limits, duplicate-scene order, a viral-link import that cannot leave the tracker "running"."""
from __future__ import annotations

import io
import json
import os
import re
import sqlite3
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException, Response, UploadFile
from starlette.requests import Request

import vforge.core.database as db
import vforge.studio.server as srv
from vforge.flow import tracker as flow_tracker
from tests.parity import fixtures as fx
from tests.parity import harness as H

REPO = H.REPO
ADMIN = {"id": 1, "role": "admin", "display_name": "Admin"}


def make_request(headers: dict | None = None) -> Request:
    scope = {
        "type": "http", "method": "GET", "path": "/", "query_string": b"",
        "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
        "client": ("127.0.0.1", 5000),
    }
    return Request(scope)


def add_member(username: str = "member") -> dict:
    res = srv._create_user(username, username.title(), "member-pass-1", "member")
    return {"id": res["user"]["id"], "role": "member", "display_name": username.title()}


def make_project(sb, slug: str = "fx") -> int:
    H.run_vf("new", slug, "--title", "FX", "--json")
    fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
    pdir = sb.projects / slug
    (pdir / "02_plan" / "plan.json").write_text(json.dumps(fx.make_plan("reference/demo_ref.png")), encoding="utf-8")
    H.run_vf("plan-validate", slug, "--json")
    return int(json.loads((pdir / "project.json").read_text(encoding="utf-8"))["db_project_id"])


def scene_rows(pid: int) -> list:
    conn = db.get_db()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order, id", (pid,))]
    finally:
        conn.close()


class MediaAuthTests(unittest.TestCase):
    def test_media_requires_a_session_cookie_or_bearer_token(self) -> None:
        with mock.patch.dict(os.environ, {"VF_ADMIN_PASSWORD": "pw-admin-123"}), H.sandbox() as sb:
            media = sb.root / "projects" / "p" / "clip.mp4"
            media.parent.mkdir(parents=True)
            media.write_bytes(b"video")
            token = db.create_session(1)

            def status(headers):
                try:
                    srv.serve_media("projects/p/clip.mp4", make_request(headers))
                    return 200
                except HTTPException as exc:
                    return exc.status_code

            self.assertEqual(401, status({}))
            self.assertEqual(401, status({"cookie": "vf_session=not-a-real-token"}))
            self.assertEqual(200, status({"cookie": f"vf_session={token}"}))
            self.assertEqual(200, status({"authorization": f"Bearer {token}"}))
            conn = db.get_db()
            conn.execute("DELETE FROM sessions")
            conn.commit()
            conn.close()
            self.assertEqual(401, status({"cookie": f"vf_session={token}"}))

    def test_served_files_are_marked_nosniff(self) -> None:
        with H.sandbox() as sb:
            f = sb.root / "reference" / "a.png"
            f.parent.mkdir(parents=True)
            f.write_bytes(b"png")
            resp = srv.serve_media_file("reference/a.png")
            self.assertEqual("nosniff", resp.headers["x-content-type-options"])

    def test_login_register_and_me_set_a_path_restricted_http_only_cookie(self) -> None:
        with mock.patch.dict(os.environ, {"VF_ADMIN_PASSWORD": "pw-admin-123"}), H.sandbox():
            srv._LOGIN_FAILURES.clear()
            for response in (Response(), Response()):
                pass
            r1 = Response()
            out = srv.api_login(srv.LoginReq(username="admin", password="pw-admin-123"), request=make_request(), response=r1)
            cookie = r1.headers["set-cookie"].lower()
            self.assertIn("vf_session=" + out["token"].lower(), cookie)
            self.assertIn("httponly", cookie)
            self.assertIn("samesite=strict", cookie)
            self.assertIn("path=/media", cookie)
            r2 = Response()
            srv.api_register(srv.RegisterReq(username="newbie", display_name="N", password="pw-newbie-1"), response=r2)
            self.assertIn("vf_session=", r2.headers["set-cookie"].lower())
            r3 = Response()
            srv.api_me(request=make_request({"authorization": f"Bearer {out['token']}"}), response=r3, user=ADMIN)
            self.assertIn("vf_session=" + out["token"].lower(), r3.headers["set-cookie"].lower())


class LoginAndPasswordTests(unittest.TestCase):
    def setUp(self) -> None:
        srv._LOGIN_FAILURES.clear()

    def test_five_wrong_passwords_lock_the_account_for_that_client_even_with_the_right_password(self) -> None:
        with mock.patch.dict(os.environ, {"VF_ADMIN_PASSWORD": "pw-admin-123"}), H.sandbox():
            req = make_request()
            for _ in range(5):
                with self.assertRaises(HTTPException) as ctx:
                    srv.api_login(srv.LoginReq(username="admin", password="wrong"), request=req)
                self.assertEqual(401, ctx.exception.status_code)
            with self.assertRaises(HTTPException) as ctx:
                srv.api_login(srv.LoginReq(username="admin", password="pw-admin-123"), request=req)
            self.assertEqual(429, ctx.exception.status_code)
            other = make_request()
            other.scope["client"] = ("10.0.0.9", 1)
            self.assertTrue(srv.api_login(srv.LoginReq(username="admin", password="pw-admin-123"), request=other)["ok"])

    def test_a_successful_login_resets_the_failure_counter(self) -> None:
        with mock.patch.dict(os.environ, {"VF_ADMIN_PASSWORD": "pw-admin-123"}), H.sandbox():
            req = make_request()
            for _ in range(4):
                with self.assertRaises(HTTPException):
                    srv.api_login(srv.LoginReq(username="admin", password="wrong"), request=req)
            self.assertTrue(srv.api_login(srv.LoginReq(username="admin", password="pw-admin-123"), request=req)["ok"])
            for _ in range(4):
                with self.assertRaises(HTTPException) as ctx:
                    srv.api_login(srv.LoginReq(username="admin", password="wrong"), request=req)
                self.assertEqual(401, ctx.exception.status_code)

    def test_logout_deletes_the_session_and_clears_the_cookie(self) -> None:
        with mock.patch.dict(os.environ, {"VF_ADMIN_PASSWORD": "pw-admin-123"}), H.sandbox():
            token = db.create_session(1)
            response = Response()
            srv.api_logout(request=make_request({"authorization": f"Bearer {token}"}), response=response, user=ADMIN)
            self.assertIsNone(db.get_user_by_token(token))
            self.assertIn("vf_session=", response.headers["set-cookie"].lower())

    def test_change_password_checks_the_old_one_and_revokes_other_sessions(self) -> None:
        with mock.patch.dict(os.environ, {"VF_ADMIN_PASSWORD": "pw-admin-123"}), H.sandbox():
            current, other = db.create_session(1), db.create_session(1)
            req = make_request({"authorization": f"Bearer {current}"})
            with self.assertRaises(HTTPException) as ctx:
                srv.api_change_password(srv.ChangePasswordReq(old_password="nope", new_password="brand-new-pass-1"), request=req, user=ADMIN)
            self.assertEqual(400, ctx.exception.status_code)
            with self.assertRaises(HTTPException) as ctx:
                srv.api_change_password(srv.ChangePasswordReq(old_password="pw-admin-123", new_password="short"), request=req, user=ADMIN)
            self.assertEqual(400, ctx.exception.status_code)
            srv.api_change_password(srv.ChangePasswordReq(old_password="pw-admin-123", new_password="brand-new-pass-1"), request=req, user=ADMIN)
            self.assertIsNotNone(db.get_user_by_token(current))
            self.assertIsNone(db.get_user_by_token(other))
            with self.assertRaises(HTTPException):
                srv.api_login(srv.LoginReq(username="admin", password="pw-admin-123"), request=make_request())
            self.assertTrue(srv.api_login(srv.LoginReq(username="admin", password="brand-new-pass-1"), request=make_request())["ok"])


class OwnershipTests(unittest.TestCase):
    def test_only_the_owner_or_an_admin_can_change_a_project_and_its_scenes(self) -> None:
        with H.sandbox() as sb:
            pid = make_project(sb)
            member = add_member()
            first_scene = scene_rows(pid)[0]["id"]
            update = srv.UpdateProjectReq(title="hijacked")
            for call in (
                lambda: srv.api_update_project(pid, update, user=member),
                lambda: srv.api_delete_project(pid, user=member),
                lambda: srv.api_add_scene(pid, srv.AddSceneReq(), user=member),
                lambda: srv.api_update_scene(first_scene, srv.UpdateSceneReq(), user=member),
                lambda: srv.api_move_scene(first_scene, srv.MoveSceneReq(direction="down"), user=member),
                lambda: srv.api_duplicate_scene(first_scene, user=member),
                lambda: srv.api_delete_scene(first_scene, user=member),
            ):
                with self.assertRaises(HTTPException) as ctx:
                    call()
                self.assertEqual(403, ctx.exception.status_code)
            self.assertEqual(3, len(scene_rows(pid)))
            self.assertTrue(srv.api_update_project(pid, update, user=ADMIN)["ok"])  # admin may
            conn = db.get_db()
            conn.execute("UPDATE projects SET user_id = ? WHERE id = ?", (member["id"], pid))
            conn.commit()
            conn.close()
            self.assertTrue(srv.api_update_project(pid, srv.UpdateProjectReq(title="mine now"), user=member)["ok"])  # owner may

    def test_unknown_project_or_scene_is_404_not_403(self) -> None:
        with H.sandbox():
            member = add_member()
            with self.assertRaises(HTTPException) as ctx:
                srv.api_update_project(9999, srv.UpdateProjectReq(title="x"), user=member)
            self.assertEqual(404, ctx.exception.status_code)
            with self.assertRaises(HTTPException) as ctx:
                srv.api_delete_scene(9999, user=member)
            self.assertEqual(404, ctx.exception.status_code)

    def test_a_member_cannot_overwrite_someone_elses_flow_account(self) -> None:
        with H.sandbox():
            member = add_member()
            req = srv.FlowAccountReq(id=1, label="stolen", project_url="https://flow.google.com", cookies_raw="")
            with self.assertRaises(HTTPException) as ctx:
                srv.api_save_flow_account(req, user=member)
            self.assertEqual(403, ctx.exception.status_code)
            self.assertTrue(srv.api_save_flow_account(req, user=ADMIN)["ok"])


class UploadTests(unittest.TestCase):
    def _upload(self, sb, pid, name, data, limit=None):
        up = UploadFile(file=io.BytesIO(data), filename=name)
        ctx = mock.patch.object(srv, "UPLOAD_MAX_BYTES", limit) if limit else mock.patch.object(srv, "UPLOAD_MAX_BYTES", srv.UPLOAD_MAX_BYTES)
        with ctx:
            return srv.api_upload_project_asset(pid, up, user=ADMIN)

    def test_only_images_within_the_size_limit_are_stored_under_a_safe_name(self) -> None:
        with H.sandbox() as sb:
            pid = make_project(sb)
            out = self._upload(sb, pid, "../../my evil photo.PNG", b"\x89PNG....")
            rel = out["url"].replace("/media/", "")
            self.assertTrue(re.fullmatch(r"studio_storage/proj_\d+/assets/ref_\d+_[A-Za-z0-9_-]+\.png", rel), rel)
            self.assertTrue((sb.root / rel).is_file())
            for bad in ("page.html", "vector.svg", "run.exe", "noext"):
                with self.assertRaises(HTTPException) as ctx:
                    self._upload(sb, pid, bad, b"x")
                self.assertEqual(400, ctx.exception.status_code, bad)
            with self.assertRaises(HTTPException) as ctx:
                self._upload(sb, pid, "big.png", b"x" * 5000, limit=1000)
            self.assertEqual(413, ctx.exception.status_code)
            leftovers = [p.name for p in (sb.root / "studio_storage" / f"proj_{pid}" / "assets").iterdir()]
            self.assertEqual(1, len(leftovers), leftovers)  # the oversized upload left nothing behind


class SceneOrderTests(unittest.TestCase):
    def test_a_duplicated_scene_lands_right_after_its_original(self) -> None:
        with H.sandbox() as sb:
            pid = make_project(sb)
            first = scene_rows(pid)[0]
            srv.api_duplicate_scene(first["id"], user=ADMIN)
            rows = scene_rows(pid)
            self.assertEqual([1, 2, 3, 4], [r["scene_order"] for r in rows])
            self.assertEqual(["Cảnh demo số 1", "Cảnh demo số 1", "Cảnh demo số 2", "Cảnh demo số 3"], [r["description_vi"] for r in rows])
            self.assertTrue(rows[1]["phase_label"].endswith("-COPY"))

    def test_duplicate_keeps_the_keyframe_reference(self) -> None:
        with H.sandbox() as sb:
            pid = make_project(sb)
            first = scene_rows(pid)[0]
            conn = db.get_db()
            conn.execute("UPDATE scenes SET ref_keyframe_relpath = 'projects/fx/01_research/refs/keyframes/keyframe_01.jpg' WHERE id = ?", (first["id"],))
            conn.commit()
            conn.close()
            srv.api_duplicate_scene(first["id"], user=ADMIN)
            self.assertEqual("projects/fx/01_research/refs/keyframes/keyframe_01.jpg", scene_rows(pid)[1]["ref_keyframe_relpath"])


class ViralLinkTrackerTests(unittest.TestCase):
    def _request(self):
        return srv.CreateProjectReq(title="Clone", topic_or_product="Demo", viral_url="https://www.tiktok.com/@x/video/1")

    def test_no_downloadable_video_does_not_leave_the_tracker_running(self) -> None:
        with H.sandbox():
            user = add_member("viral1")
            tracker = flow_tracker.get_user_tracker(user["id"])
            tracker.status = "idle"
            with mock.patch.object(srv, "collect_videos_from_inputs", return_value=[]), mock.patch("sys.stdout"):
                srv.api_create_project(self._request(), user=user)
            self.assertNotEqual("running", tracker.status)

    def test_a_crash_while_analysing_ends_in_error_and_a_clear_http_status(self) -> None:
        with H.sandbox():
            user = add_member("viral2")
            tracker = flow_tracker.get_user_tracker(user["id"])
            tracker.status = "idle"
            with mock.patch.object(srv, "collect_videos_from_inputs", side_effect=RuntimeError("yt-dlp missing")), mock.patch("sys.stdout"):
                with self.assertRaises(HTTPException) as ctx:
                    srv.api_create_project(self._request(), user=user)
            self.assertEqual(502, ctx.exception.status_code)
            self.assertEqual("error", tracker.status)


class HttpEndToEndTests(unittest.TestCase):
    """A real uvicorn server on localhost: FastAPI parameter injection, Set-Cookie and the /media gate end to end."""

    def test_login_cookie_unlocks_media_and_everything_else_stays_locked(self) -> None:
        import http.client
        import socket
        import threading
        import uvicorn

        with mock.patch.dict(os.environ, {"VF_ADMIN_PASSWORD": "pw-admin-123"}), H.sandbox() as sb,              mock.patch.object(srv, "start_cookie_keepalive_daemon", lambda interval_sec=1500: None):
            srv._LOGIN_FAILURES.clear()
            clip = sb.root / "projects" / "p" / "clip.mp4"
            clip.parent.mkdir(parents=True)
            clip.write_bytes(b"video-bytes")
            (sb.root / ".env").write_text("SECRET=1", encoding="utf-8")
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(srv.app, host="127.0.0.1", port=port, log_level="warning"))
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            try:
                deadline = time.time() + 15
                while not server.started and time.time() < deadline:
                    time.sleep(0.05)
                self.assertTrue(server.started, "the test server did not start")

                def call(method, path, body=None, headers=None):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                    data = json.dumps(body) if body is not None else None
                    hdrs = {"Content-Type": "application/json", **(headers or {})}
                    conn.request(method, path, body=data, headers=hdrs)
                    resp = conn.getresponse()
                    payload = resp.read()
                    out = (resp.status, dict((k.lower(), v) for k, v in resp.getheaders()), payload)
                    conn.close()
                    return out

                status, headers, _ = call("GET", "/")
                self.assertEqual(200, status)
                self.assertEqual(401, call("GET", "/media/projects/p/clip.mp4")[0])
                self.assertEqual(401, call("GET", "/api/projects")[0])

                status, headers, payload = call("POST", "/api/auth/login", {"username": "admin", "password": "pw-admin-123"})
                self.assertEqual(200, status)
                token = json.loads(payload)["token"]
                set_cookie = headers["set-cookie"].lower()
                self.assertIn("httponly", set_cookie)
                self.assertIn("path=/media", set_cookie)
                cookie = {"Cookie": f"vf_session={token}"}

                status, headers, payload = call("GET", "/media/projects/p/clip.mp4", headers=cookie)
                self.assertEqual((200, b"video-bytes"), (status, payload))
                self.assertEqual("nosniff", headers["x-content-type-options"])
                self.assertEqual(404, call("GET", "/media/.env", headers=cookie)[0])
                self.assertEqual(404, call("GET", "/media/flow_studio.db", headers=cookie)[0])
                self.assertEqual(404, call("GET", "/media/../.env", headers=cookie)[0])

                # the cookie is only for media: API calls still need the Bearer header
                self.assertEqual(401, call("GET", "/api/projects", headers=cookie)[0])
                self.assertEqual(200, call("GET", "/api/projects", headers={"Authorization": f"Bearer {token}"})[0])

                status, _, payload = call("POST", "/api/auth/register", {"username": "intruder", "display_name": "I", "password": "pw-intruder-1", "role": "admin"})
                self.assertEqual("member", json.loads(payload)["user"]["role"])

                status, _, _ = call("POST", "/api/auth/logout", {}, headers={"Authorization": f"Bearer {token}"})
                self.assertEqual(200, status)
                self.assertEqual(401, call("GET", "/media/projects/p/clip.mp4", headers=cookie)[0])
            finally:
                server.should_exit = True
                thread.join(15)


class UiAndLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.html = (REPO / "vforge/studio/static/index.html").read_text(encoding="utf-8")
        self.studio_js = (REPO / "vforge/studio/static/js/studio.js").read_text(encoding="utf-8")
        self.dom_js = (REPO / "vforge/studio/static/js/dom.js").read_text(encoding="utf-8")

    def test_cleanup_button_asks_for_confirmation_and_switches_view_correctly(self) -> None:
        body = self.studio_js[self.studio_js.index("async function triggerCleanupFlowCloud"):]
        body = body[:body.index("/* ---------- Users Management ---------- */")]
        self.assertIn("confirm(", body)
        self.assertNotIn('switchView("studio")', body)
        self.assertIn('switchView("studioView"', body)

    def test_new_flow_account_button_creates_an_account_instead_of_overwriting_account_1(self) -> None:
        body = self.studio_js[self.studio_js.index("function openFlowAccountModal"):]
        body = body[:body.index("function editFlowAccount")]
        self.assertNotIn('value = "1"', body)
        self.assertIn('.value = ""', body)
        self.assertIn('id="faId" value=""', self.html)

    def test_modular_static_files_exist_and_legacy_monolith_is_gone(self) -> None:
        self.assertFalse((REPO / "vforge/studio/templates/app.html").exists())
        for rel in (
            "vforge/studio/static/index.html",
            "vforge/studio/static/styles.css",
            "vforge/studio/static/js/api.js",
            "vforge/studio/static/js/dom.js",
            "vforge/studio/static/js/studio.js",
        ):
            self.assertTrue((REPO / rel).is_file(), rel)
        self.assertIn("reconcileScenesGrid", self.dom_js)
        self.assertIn('/static/js/studio.js', self.html)

    def test_startup_uses_lifespan_not_the_deprecated_on_event(self) -> None:
        source = (REPO / "vforge/studio/server.py").read_text(encoding="utf-8")
        self.assertIn("lifespan", source)
        self.assertNotIn("on_event(", source)


if __name__ == "__main__":
    unittest.main()
