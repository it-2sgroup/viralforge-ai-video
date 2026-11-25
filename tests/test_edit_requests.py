"""The "Nhờ AI dựng" button: the request mailbox (DB + brief), the Studio API, `vf edit-request` and the UI."""
from __future__ import annotations

import time
import unittest
from pathlib import Path

import vforge.core.database as db
import vforge.studio.server as srv
from vforge.core import edit_requests as er
from tests.parity import harness as H
from tests.test_editor_bridge import give_clip, make_video, scenes_of

ADMIN = {"id": 1, "role": "admin", "display_name": "Admin"}
STATIC = Path(srv.__file__).resolve().parent / "static"


def vf(*argv: str) -> tuple:
    code, out = H.run_vf(*argv, "--json")
    return code, H.extract_json(out)


def ready_video(sb, slug="v1") -> int:
    pid = make_video(sb, slug)
    for sc in scenes_of(pid):
        give_clip(sb, pid, sc)
    return pid


def new_request(sb, note="") -> tuple:
    pid = ready_video(sb)
    conn = db.get_db()
    try:
        return pid, er.create(conn, pid, note, "Phương")
    finally:
        conn.close()


class MailboxTests(unittest.TestCase):
    def test_a_video_without_all_its_clips_cannot_be_requested(self) -> None:
        with H.sandbox() as sb:
            pid = make_video(sb)
            conn = db.get_db()
            with self.assertRaises(er.EditRequestError) as ctx:
                er.create(conn, pid, "", "x")
            self.assertIn("0/3", str(ctx.exception))
            with self.assertRaises(er.EditRequestError):
                er.create(conn, 9999, "", "x")
            conn.close()

    def test_create_writes_a_brief_and_blocks_a_second_open_request(self) -> None:
        with H.sandbox() as sb:
            pid, req = new_request(sb, "Nhạc sôi động, phụ đề to")
            self.assertEqual(("pending", "Phương", "Nhạc sôi động, phụ đề to"), (req["status"], req["requested_by"], req["note"]))
            brief = (sb.root / req["brief_relpath"]).read_text(encoding="utf-8")
            self.assertTrue(req["brief_relpath"].startswith("edit_requests/request_"))
            for needle in ("Yêu cầu dựng video #", "Nhạc sôi động, phụ đề to", "vf edit-request claim", "vf edit v1", "SKILL.md",
                           "vf edit-request done", "Hỏi người dùng trước", "| 1 |", "| 3 |"):
                self.assertIn(needle, brief)
            conn = db.get_db()
            with self.assertRaises(er.EditRequestError) as ctx:
                er.create(conn, pid, "", "x")
            self.assertIn("đã có yêu cầu dựng", str(ctx.exception))
            conn.close()

    def test_lifecycle_pending_claimed_done(self) -> None:
        with H.sandbox() as sb:
            _pid, req = new_request(sb)
            conn = db.get_db()
            got = er.claim(conn, req["id"], "Claude")
            self.assertEqual(("claimed", "Claude"), (got["status"], got["agent"]))
            self.assertEqual("claimed", er.claim(conn, req["id"], "Claude")["status"])  # same agent again is fine
            with self.assertRaises(er.EditRequestError):
                er.claim(conn, req["id"], "Codex")  # someone else already has it
            with self.assertRaises(er.EditRequestError):
                er.cancel(conn, req["id"])  # only while pending
            done = er.finish(conn, req["id"], True, "Đã dựng, file ở 04_edit/svk")
            self.assertEqual(("done", "Đã dựng, file ở 04_edit/svk"), (done["status"], done["result_note"]))
            self.assertTrue(done["finished_at"])
            with self.assertRaises(er.EditRequestError):
                er.finish(conn, req["id"], False, "")
            # a finished request frees the video for a new one
            self.assertEqual("pending", er.create(conn, req["project_id"], "lần 2", "x")["status"])
            conn.close()

    def test_failed_and_cancelled_requests(self) -> None:
        with H.sandbox() as sb:
            pid, req = new_request(sb)
            conn = db.get_db()
            self.assertEqual("cancelled", er.cancel(conn, req["id"])["status"])
            second = er.create(conn, pid, "", "x")
            er.claim(conn, second["id"], "A")
            failed = er.finish(conn, second["id"], False, "thiếu Remotion")
            self.assertEqual(("failed", "thiếu Remotion"), (failed["status"], failed["result_note"]))
            self.assertEqual(["cancelled", "failed"], [r["status"] for r in er.list_requests(conn)])
            self.assertEqual([], er.list_requests(conn, "open"))
            conn.close()

    def test_list_filters_and_latest(self) -> None:
        with H.sandbox() as sb:
            pid, req = new_request(sb)
            conn = db.get_db()
            self.assertEqual([req["id"]], [r["id"] for r in er.list_requests(conn, "pending")])
            self.assertEqual([req["id"]], [r["id"] for r in er.list_requests(conn, "open")])
            self.assertEqual(req["id"], er.latest_for_project(conn, pid)["id"])
            self.assertIsNone(er.latest_for_project(conn, 424242))
            conn.close()


class ApiTests(unittest.TestCase):
    def test_create_get_cancel_through_the_api(self) -> None:
        with H.sandbox() as sb:
            pid = ready_video(sb)
            res = srv.api_create_edit_request(pid, srv.EditRequestReq(note="Hook mạnh hơn"), user=ADMIN)
            self.assertEqual(("pending", "Admin"), (res["request"]["status"], res["request"]["requested_by"]))
            with self.assertRaises(Exception) as ctx:
                srv.api_create_edit_request(pid, srv.EditRequestReq(), user=ADMIN)
            self.assertEqual(409, getattr(ctx.exception, "status_code", None))
            got = srv.api_get_edit_request(pid, user=ADMIN)
            self.assertEqual((True, "pending", 3, 3), (got["ready"], got["request"]["status"], got["clips"], got["scenes"]))
            self.assertEqual("pending", srv.api_get_project_detail(pid, user=ADMIN)["project"]["edit_request"]["status"])
            cancelled = srv.api_cancel_edit_request(res["request"]["id"], user=ADMIN)
            self.assertEqual("cancelled", cancelled["request"]["status"])
            with self.assertRaises(Exception) as ctx:
                srv.api_cancel_edit_request(res["request"]["id"], user=ADMIN)
            self.assertEqual(409, getattr(ctx.exception, "status_code", None))
            with self.assertRaises(Exception) as ctx:
                srv.api_cancel_edit_request(99999, user=ADMIN)
            self.assertEqual(404, getattr(ctx.exception, "status_code", None))

    def test_a_video_that_is_not_ready_gets_409_and_shows_readiness(self) -> None:
        with H.sandbox() as sb:
            pid = make_video(sb)
            with self.assertRaises(Exception) as ctx:
                srv.api_create_edit_request(pid, srv.EditRequestReq(), user=ADMIN)
            self.assertEqual(409, getattr(ctx.exception, "status_code", None))
            got = srv.api_get_edit_request(pid, user=ADMIN)
            self.assertEqual((False, None, 0, 3), (got["ready"], got["request"], got["clips"], got["scenes"]))

    def test_the_endpoints_need_a_login(self) -> None:
        from fastapi.testclient import TestClient

        client = TestClient(srv.app)
        for method, path in (("post", "/api/projects/1/edit-request"), ("get", "/api/projects/1/edit-request"), ("post", "/api/edit-requests/1/cancel")):
            resp = client.post(path, json={}) if method == "post" else client.get(path)
            self.assertEqual(401, resp.status_code, path)


class CliTests(unittest.TestCase):
    def test_list_show_claim_done_and_fail(self) -> None:
        with H.sandbox() as sb:
            _pid, req = new_request(sb, "Làm nhanh")
            code, res = vf("edit-request", "list", "--status", "pending")
            self.assertEqual((0, [req["id"]]), (code, [r["id"] for r in res["requests"]]))
            code, res = vf("edit-request", "show", str(req["id"]))
            self.assertEqual(0, code)
            self.assertIn("vf edit-request claim", res["brief_markdown"])
            self.assertEqual("Làm nhanh", res["request"]["note"])
            code, res = vf("edit-request", "claim", str(req["id"]), "--agent", "Claude")
            self.assertEqual((0, "claimed", "Claude"), (code, res["request"]["status"], res["request"]["agent"]))
            self.assertEqual(1, vf("edit-request", "claim", str(req["id"]), "--agent", "Codex")[0])
            code, res = vf("edit-request", "done", str(req["id"]), "--note", "xong rồi")
            self.assertEqual((0, "done", "xong rồi"), (code, res["request"]["status"], res["request"]["result_note"]))
            self.assertEqual(1, vf("edit-request", "fail", str(req["id"]), "--note", "x")[0])  # already finished
            self.assertEqual(1, vf("edit-request", "show", "abc")[0])
            self.assertEqual(1, vf("edit-request", "show", "999")[0])

    def test_watch_prints_new_pending_requests_and_stops_on_timeout(self) -> None:
        with H.sandbox() as sb:
            code, out = H.run_vf("edit-request", "watch", "--once", "--timeout", "2", "--interval", "1")
            self.assertEqual(0, code)
            self.assertIn("chưa có yêu cầu dựng mới", out)
            pid, req = new_request(sb, "x")
            code, out = H.run_vf("edit-request", "watch", "--once", "--timeout", "5", "--interval", "1")
            self.assertEqual(0, code)
            self.assertIn(f"EDIT-REQUEST #{req['id']}", out)
            self.assertIn("v1", out)
            vf("edit-request", "claim", str(req["id"]), "--agent", "A")
            code, out = H.run_vf("edit-request", "watch", "--once", "--timeout", "2", "--interval", "1")
            self.assertNotIn("EDIT-REQUEST", out)  # a claimed request is not announced again


class UiTests(unittest.TestCase):
    def test_button_modal_chip_and_handlers_exist(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        js = (STATIC / "js" / "studio.js").read_text(encoding="utf-8")
        for needle in ('id="askEditBtn"', 'data-ui="askAgentEdit"', 'id="askEditModal"', 'data-ui="submitEditRequest"', 'id="metaEditReqChip"'):
            self.assertIn(needle, html)
        for needle in ("/edit-request", "renderEditRequest", "pollEditRequest", "askAgentEdit", "submitEditRequest", "/api/edit-requests/"):
            self.assertIn(needle, js)


if __name__ == "__main__":
    unittest.main()
