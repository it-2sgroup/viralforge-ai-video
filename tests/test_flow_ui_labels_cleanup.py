"""Google Flow interface labels (Vietnamese + English) and the single cloud-cleanup module, with fakes only:
no browser is ever opened and nothing touches the real Google Flow."""
from __future__ import annotations

import json
import os
import sys
import types
import unittest
from unittest import mock

import vforge.core.database as db
from vforge.flow import cleanup as flow_cleanup
from vforge.flow import tracker as flow_tracker
from vforge.flow import ui as flow_ui
from vforge.flow import ui_labels
from tests.parity import harness as H

PROJECT = "https://flow.google.com/u/0/project/aaaaaaaa-1111-2222-3333-444444444444"
DASHBOARD = "https://flow.google.com/u/0/"

# Every wording the code used before the labels moved to `ui_labels` (checked on the Vietnamese Flow page).
OLD_VIETNAMESE = {
    "add_ingredient_button": "Thêm thành phần vào ô nhập câu lệnh",
    "uploads_tab": "Tệp tải lên",
    "images_tab": "Hình ảnh",
    "videos_tab": "Video",
    "add_to_prompt": "Thêm vào câu lệnh",
    "upload_content": "Tải nội dung",
    "create_button": "Bắt đầu tạo",
    "model_menu": "Chọn nhóm mô hình",
    "frames_mode": "Khung hình",
    "ingredients_mode": "Thành phần",
    "new_project": "Dự án mới",
    "more_options": "Tuỳ chọn khác",
    "all_media_tab": "Tất cả nội dung nghe nhìn",
    "trash_tab": "Thùng rác",
    "empty_trash": "Dọn sạch",
}


class FakeLoc:
    def __init__(self, n: int, name: str = "") -> None:
        self.n, self.name = n, name

    def count(self) -> int:
        return self.n


class UiLabelsTests(unittest.TestCase):
    def test_the_old_vietnamese_label_comes_first_and_unchanged(self) -> None:
        for key, old in OLD_VIETNAMESE.items():
            self.assertEqual(old, ui_labels.labels(key)[0], key)
            self.assertGreaterEqual(len(ui_labels.labels(key)), 2, key)

    def test_old_delete_and_confirm_keywords_are_all_still_there_in_order(self) -> None:
        old_delete = ["chuyển vào thùng rác", "xoá vĩnh viễn", "xóa vĩnh viễn", "xoá", "xóa", "delete", "move to trash"]
        self.assertEqual(old_delete, list(ui_labels.labels("delete_menu_item")[: len(old_delete)]))
        self.assertEqual(["xoá", "xóa", "delete", "xác nhận", "confirm", "đồng ý"], list(ui_labels.labels("confirm_delete")[:6]))
        self.assertEqual(["xoá", "xóa", "delete", "xác nhận", "dọn"], list(ui_labels.labels("confirm_empty_trash")[:5]))
        self.assertTrue(ui_labels.contains_any("Chuyển vào thùng rác", "delete_menu_item"))
        self.assertTrue(ui_labels.contains_any("xem trong thùng rác", "delete_menu_item_exclude"))
        self.assertTrue(ui_labels.contains_any("Move to trash", "delete_menu_item"))

    def test_regex_matches_every_wording_and_exact_mode_anchors(self) -> None:
        for key, old in OLD_VIETNAMESE.items():
            self.assertTrue(ui_labels.text_regex(key).search(old), key)
            self.assertTrue(ui_labels.text_regex(key, exact=True).search(f"  {old} "), key)
        self.assertTrue(ui_labels.text_regex("add_to_prompt").search("Add to prompt"))
        self.assertIsNone(ui_labels.text_regex("uploads_tab", exact=True).search("Tệp tải lên (3)"))

    def test_selectors_keep_the_old_vietnamese_text_byte_for_byte(self) -> None:
        self.assertEqual('button[aria-label="Bắt đầu tạo"]', ui_labels.css_attr("button", "aria-label", "create_button").split(", ")[0])
        self.assertEqual('button[aria-label="Chọn nhóm mô hình"]', flow_ui.MODEL_MENU_TRIGGER)
        self.assertEqual('text="Thùng rác"', ui_labels.text_selector("Thùng rác"))
        more = ui_labels.css_attr("button", "aria-label", "more_options")
        self.assertIn('button[aria-label="Tuỳ chọn khác"]', more)
        self.assertIn('button[aria-label="More options"]', more)
        self.assertTrue(ui_labels.css_has_text("button", "empty_trash").startswith('button:has-text("Dọn sạch")'))
        clear = ui_labels.css_attr("button", "aria-label", "remove_attachment", op="*=")
        self.assertTrue(clear.startswith('button[aria-label*="Xoá"], button[aria-label*="Xóa"]'))

    def test_first_present_keeps_vietnamese_and_falls_back_to_english(self) -> None:
        tried: list = []

        def make(page_has):
            def _m(label):
                tried.append(label)
                return FakeLoc(1 if label in page_has else 0, label)
            return _m

        self.assertEqual("Bắt đầu tạo", ui_labels.first_present(make({"Bắt đầu tạo", "Create"}), "create_button").name)
        self.assertEqual(["Bắt đầu tạo"], tried)  # Vietnamese page: nothing else is even tried
        tried.clear()
        self.assertEqual("Create", ui_labels.first_present(make({"Create"}), "create_button").name)
        loc = ui_labels.first_present(make(set()), "create_button")
        self.assertEqual(("Bắt đầu tạo", 0), (loc.name, loc.count()))  # nothing found: the old locator, count 0

    def test_create_button_uses_the_english_label_when_the_page_is_english(self) -> None:
        class Page:
            def locator(self, sel):
                return types.SimpleNamespace(count=lambda: 1 if sel == 'button[aria-label="Create"]' else 0, first=sel)

        self.assertEqual('button[aria-label="Create"]', flow_ui.create_button(Page()))


# --- cleanup ---------------------------------------------------------------------------------------------------
class ForbiddenPage:
    """A page on the project LIST: any locator lookup there would be the start of a click."""

    def __init__(self, url: str = DASHBOARD) -> None:
        self.url = url
        self.keyboard = types.SimpleNamespace(press=lambda _k: None)

    def evaluate(self, *_a, **_kw):
        return None

    def wait_for_timeout(self, _ms):
        pass

    def locator(self, selector):
        raise AssertionError(f"must not look for {selector!r} outside a project")


def _add_accounts(*urls: str) -> list:
    conn = db.get_db()
    try:
        raw = json.dumps([{"name": f"C{i}", "value": "v", "domain": ".google.com", "path": "/"} for i in range(9)])
        for i, url in enumerate(urls):
            conn.execute(
                "INSERT INTO flow_accounts (owner_user_id, label, project_url, cookies_raw, cookie_count, is_shared, updated_at) "
                "VALUES (1, ?, ?, ?, 9, 1, 1000)",
                (f"acc{i}", url, raw),
            )
        conn.commit()
        return [int(r[0]) for r in conn.execute("SELECT id FROM flow_accounts ORDER BY id").fetchall()]
    finally:
        conn.close()


def _no_project_env():
    env = {k: v for k, v in os.environ.items() if k != "FLOW_PROJECT_URL"}
    return mock.patch.dict(os.environ, env, clear=True)


class CleanupSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        # Any attempt to open a browser fails the test.
        self.browser = mock.patch.object(flow_cleanup.flow_chrome, "open_persistent_flow_context",
                                         side_effect=AssertionError("browser must not open"))
        self.browser.start()

    def tearDown(self) -> None:
        self.browser.stop()

    def test_refuses_the_project_list_without_opening_a_browser_or_taking_the_lock(self) -> None:
        with H.sandbox(), _no_project_env(), mock.patch.object(flow_cleanup.flow_lock, "FlowBrowserLock",
                                                                side_effect=AssertionError("no lock")):
            ids = _add_accounts("https://flow.google.com")
            res = flow_cleanup.cleanup_flow_cloud(flow_cleanup.default_account(), flow_tracker.UserJobTracker())
        self.assertEqual((False, "not_a_project"), (res["ok"], res["reason"]))
        self.assertIn("không phải một dự án", res["summary"])
        self.assertEqual(ids[0], res["account_id"])

    def test_refuses_an_explicit_dashboard_url_too(self) -> None:
        acc = {"id": 1, "cookies_raw": "a=1", "project_url": PROJECT}
        for url in (DASHBOARD, "https://flow.google.com/", "https://evil.example/project/x"):
            res = flow_cleanup.cleanup_flow_cloud(acc, flow_tracker.UserJobTracker(), project_url=url)
            self.assertEqual("not_a_project", res["reason"], url)

    def test_no_account_is_an_input_error(self) -> None:
        res = flow_cleanup.cleanup_flow_cloud(None, flow_tracker.UserJobTracker())
        self.assertEqual((False, "no_account"), (res["ok"], res["reason"]))
        self.assertIn("no_account", flow_cleanup.INPUT_REASONS)

    def test_deleting_stops_before_any_click_when_the_page_is_not_a_project(self) -> None:
        with self.assertRaises(flow_cleanup.NotInProject):
            flow_cleanup.delete_cards_in_view(ForbiddenPage(), "x", lambda _m: None)

    def test_backup_folder_follows_the_workspace_chosen_at_run_time(self) -> None:
        with H.sandbox() as sb:
            self.assertEqual(sb.root / "SAVED_GOOGLE_FLOW_MEDIA", flow_cleanup.backup_root())
            self.assertEqual(sb.root / "SAVED_GOOGLE_FLOW_MEDIA" / "Tat_Ca_Tu_Google_Flow_Cloud",
                             flow_cleanup.new_backup_dir().parent)


class FakeContext:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class CleanupRunTests(unittest.TestCase):
    """The browser part, with a fake Playwright and a fake persistent context."""

    def _run(self, landed_url: str, acc: dict):
        page = ForbiddenPage(url="")
        page.goto = lambda url, **_kw: setattr(page, "url", landed_url)
        ctx = FakeContext()
        pw_mod = types.ModuleType("playwright.sync_api")

        class _PW:
            def __enter__(self):
                return object()

            def __exit__(self, *exc):
                return False

        pw_mod.sync_playwright = lambda: _PW()
        pkg = sys.modules.get("playwright") or types.ModuleType("playwright")
        with H.sandbox(), \
                mock.patch.dict(sys.modules, {"playwright": pkg, "playwright.sync_api": pw_mod}), \
                mock.patch.object(flow_cleanup.flow_chrome, "open_persistent_flow_context", return_value=(ctx, page)) as opened, \
                mock.patch.object(flow_cleanup.flow_chrome, "persist_rotated_cookies") as persist, \
                mock.patch.object(flow_cleanup, "_clean_open_project", side_effect=AssertionError("must not clean")):
            res = flow_cleanup.cleanup_flow_cloud(acc, flow_tracker.UserJobTracker())
            lock_free = not flow_cleanup.flow_lock.flow_browser_busy(flow_cleanup.flow_accounts.account_key(acc))
        return res, ctx, opened, persist, lock_free

    def test_a_deleted_project_that_bounces_to_the_list_is_never_cleaned(self) -> None:
        acc = {"id": 7, "cookies_raw": json.dumps([{"name": "a", "value": "1", "domain": ".google.com"}]), "project_url": PROJECT}
        res, ctx, opened, persist, lock_free = self._run(DASHBOARD, acc)
        self.assertEqual((False, "not_a_project"), (res["ok"], res["reason"]))
        opened.assert_called_once()
        persist.assert_not_called()
        self.assertTrue(ctx.closed)
        self.assertTrue(lock_free)  # the browser lock is released

    def test_an_expired_session_is_a_failure(self) -> None:
        acc = {"id": 7, "cookies_raw": json.dumps([{"name": "a", "value": "1", "domain": ".google.com"}]), "project_url": PROJECT}
        res, ctx, _opened, _persist, lock_free = self._run("https://accounts.google.com/signin", acc)
        self.assertEqual((False, "session_expired"), (res["ok"], res["reason"]))
        self.assertTrue(ctx.closed and lock_free)


class CleanupAccountTests(unittest.TestCase):
    def test_cli_uses_the_default_account_lowest_id_not_the_newest(self) -> None:
        seen = {}

        def fake_cleanup(acc, tracker, project_url=""):
            seen["acc"] = acc
            return {"ok": False, "reason": "busy", "summary": "x", "backup_dir": ""}

        with H.sandbox(), _no_project_env(), mock.patch.object(flow_cleanup, "cleanup_flow_cloud", side_effect=fake_cleanup):
            ids = _add_accounts(PROJECT, PROJECT.replace("aaaa", "bbbb"), PROJECT.replace("aaaa", "cccc"))
            res = flow_cleanup.run_cli_cleanup()
            self.assertEqual(min(ids), seen["acc"]["id"])
            flow_cleanup.run_cli_cleanup(account_id=ids[-1])
            self.assertEqual(ids[-1], seen["acc"]["id"])  # an explicit account wins
        self.assertFalse(res["ok"])

    def test_studio_worker_reports_the_result_in_the_tracker(self) -> None:
        with H.sandbox(), mock.patch.object(flow_cleanup, "cleanup_flow_cloud",
                                            return_value={"ok": False, "reason": "not_a_project", "summary": "Không dọn: x"}):
            _add_accounts(PROJECT)
            flow_cleanup.run_cleanup_flow_cloud_worker(4242)
            tracker = flow_tracker.get_user_tracker(4242)
            self.assertEqual("error", tracker.status)
            self.assertIn("Không dọn", tracker.logs[-1])


if __name__ == "__main__":
    unittest.main()
