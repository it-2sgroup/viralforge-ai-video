"""Keeping the Google Flow session alive: normal-Chrome identity for the headless rotation browser, merging pasted
cookies without overwriting fresher rotated ones, failure tracking and the red header badge."""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from vforge.flow import chrome as fc

HEADLESS_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/158.0.7204.101 Safari/537.36"
STATIC = Path(__file__).resolve().parents[1] / "vforge" / "studio" / "static"


def ck(name, expires, domain=".google.com", path="/", value="v"):
    return {"name": name, "domain": domain, "path": path, "expires": expires, "value": value}


class CookieMergeTests(unittest.TestCase):
    def test_missing_cookies_are_added_and_a_fresher_profile_cookie_is_kept(self) -> None:
        now = time.time()
        existing = [ck("__Secure-1PSIDTS", now + 1000), ck("SID", now + 5000)]
        incoming = [
            ck("__Secure-1PSIDTS", now + 400),  # older issue: the profile already has a fresher one
            ck("SID", now + 5000),  # same expiry: keep the profile's
            ck("HSID", now + 5000),  # not in the profile: add
        ]
        self.assertEqual(["HSID"], [c["name"] for c in fc.cookies_to_inject(existing, incoming)])

    def test_a_newer_issue_replaces_an_older_one(self) -> None:
        now = time.time()
        out = fc.cookies_to_inject([ck("SID", now + 1000)], [ck("SID", now + 9000)])
        self.assertEqual(["SID"], [c["name"] for c in out])

    def test_same_name_on_another_domain_is_a_different_cookie(self) -> None:
        now = time.time()
        out = fc.cookies_to_inject([ck("SID", now + 1000, domain=".google.com")], [ck("SID", now + 10, domain=".google.com.vn")])
        self.assertEqual([".google.com.vn"], [c["domain"] for c in out])

    def test_session_cookies_are_only_added_when_absent(self) -> None:
        self.assertEqual([], fc.cookies_to_inject([ck("X", -1)], [ck("X", -1)]))
        self.assertEqual(1, len(fc.cookies_to_inject([], [ck("X", -1)])))

    def test_cookie_editor_style_expiration_field_is_understood(self) -> None:
        now = time.time()
        incoming = [{"name": "SID", "domain": ".google.com", "path": "/", "expirationDate": now + 10}]
        self.assertEqual([], fc.cookies_to_inject([ck("SID", now + 1000)], incoming))


class IdentityTests(unittest.TestCase):
    def test_headless_user_agent_becomes_a_normal_chrome_with_matching_hints(self) -> None:
        ident = fc._real_chrome_identity(HEADLESS_UA)
        self.assertNotIn("Headless", ident["userAgent"])
        self.assertIn("Chrome/158.0.7204.101", ident["userAgent"])
        brands = {b["brand"]: b["version"] for b in ident["userAgentMetadata"]["brands"]}
        self.assertEqual("158", brands["Google Chrome"])
        self.assertNotIn("HeadlessChrome", brands)
        self.assertEqual("158.0.7204.101", ident["userAgentMetadata"]["fullVersion"])

    def test_a_normal_chrome_is_left_alone(self) -> None:
        self.assertIsNone(fc._real_chrome_identity(HEADLESS_UA.replace("HeadlessChrome", "Chrome")))
        self.assertIsNone(fc._real_chrome_identity(""))

    def test_apply_sends_the_override_through_cdp_and_never_raises(self) -> None:
        page, ctx, session = mock.Mock(), mock.Mock(), mock.Mock()
        page.evaluate.return_value = HEADLESS_UA
        ctx.new_cdp_session.return_value = session
        self.assertTrue(fc._apply_identity(ctx, page))
        method, params = session.send.call_args[0]
        self.assertEqual("Emulation.setUserAgentOverride", method)
        self.assertNotIn("Headless", params["userAgent"])
        page.evaluate.return_value = HEADLESS_UA.replace("HeadlessChrome", "Chrome")
        session.send.reset_mock()
        self.assertFalse(fc._apply_identity(ctx, page))
        session.send.assert_not_called()
        page.evaluate.side_effect = RuntimeError("page closed")
        self.assertFalse(fc._apply_identity(ctx, page))

    def test_pages_opened_later_get_the_identity_too(self) -> None:
        ctx = mock.Mock()
        fc.normalize_headless_identity(ctx)
        event, handler = ctx.on.call_args[0]
        self.assertEqual("page", event)
        later_page, session = mock.Mock(), mock.Mock()
        later_page.evaluate.return_value = HEADLESS_UA
        ctx.new_cdp_session.return_value = session
        handler(later_page)
        session.send.assert_called_once()


class FakePlaywright:
    """`chromium.launch_persistent_context` returning one recording context."""

    def __init__(self, existing):
        self.context = mock.Mock()
        self.context.cookies.return_value = existing
        page = mock.Mock()
        page.evaluate.return_value = HEADLESS_UA
        self.context.pages = [page]
        self.context.new_cdp_session.return_value = mock.Mock()
        self.chromium = mock.Mock()
        self.chromium.launch_persistent_context.return_value = self.context


class OpenContextTests(unittest.TestCase):
    def test_pasted_cookies_are_merged_not_cleared_and_the_identity_is_normalised(self) -> None:
        now = time.time()
        pw = FakePlaywright([ck("__Secure-1PSIDTS", now + 1000)])
        incoming = [ck("__Secure-1PSIDTS", now + 100), ck("HSID", now + 100)]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fc, "_cleanup_stale_profile_processes"):
            ctx, page = fc.open_persistent_flow_context(pw, headless=True, pw_cookies=incoming, cookies_updated_at=now, profile_dir=Path(tmp))
        ctx.clear_cookies.assert_not_called()
        added = ctx.add_cookies.call_args[0][0]
        self.assertEqual(["HSID"], [c["name"] for c in added])
        self.assertTrue(ctx.new_cdp_session.called)  # headless: the user agent override was applied
        self.assertIs(page, ctx.pages[0])

    def test_a_headed_window_keeps_its_own_identity(self) -> None:
        pw = FakePlaywright([])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fc, "_cleanup_stale_profile_processes"):
            ctx, _page = fc.open_persistent_flow_context(pw, headless=False, pw_cookies=None, profile_dir=Path(tmp))
        ctx.new_cdp_session.assert_not_called()


class RotationStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = dict(fc._COOKIE_ROTATION_STATE)
        fc._COOKIE_ROTATION_STATE["per_account"] = {}
        self.addCleanup(lambda: (fc._COOKIE_ROTATION_STATE.clear(), fc._COOKIE_ROTATION_STATE.update(self._saved)))

    def base(self, alive, ts):
        return {"last_check_ts": ts, "last_status": "alive" if alive else "expired", "last_message": "m"}

    def test_failures_count_up_and_reset_when_the_session_works_again(self) -> None:
        self.assertFalse(fc.get_cookie_rotation_state()["needs_login"])
        fc.record_rotation("1", True, self.base(True, 100.0))
        fc.record_rotation("1", False, self.base(False, 200.0))
        st = fc.record_rotation("1", False, self.base(False, 300.0))
        self.assertEqual((2, 100.0), (st["consecutive_failures"], st["last_ok_ts"]))
        agg = fc.get_cookie_rotation_state()
        self.assertEqual((True, ["1"]), (agg["needs_login"], agg["needs_login_accounts"]))
        st = fc.record_rotation("1", True, self.base(True, 400.0))
        self.assertEqual((0, 400.0), (st["consecutive_failures"], st["last_ok_ts"]))
        self.assertFalse(fc.get_cookie_rotation_state()["needs_login"])

    def test_one_dead_account_among_several_is_reported(self) -> None:
        fc.record_rotation("1", True, self.base(True, 1.0))
        fc.record_rotation("2", False, self.base(False, 2.0))
        agg = fc.get_cookie_rotation_state()
        self.assertEqual((True, ["2"]), (agg["needs_login"], agg["needs_login_accounts"]))

    def test_default_interval_is_fifteen_minutes(self) -> None:
        import inspect

        self.assertEqual(900, inspect.signature(fc.start_cookie_keepalive_daemon).parameters["interval_sec"].default)
        src = (Path(__file__).resolve().parents[1] / "vforge" / "studio" / "server.py").read_text(encoding="utf-8")
        self.assertIn("start_cookie_keepalive_daemon(interval_sec=900)", src)


class FlowUrlTests(unittest.TestCase):
    def test_a_pasted_account_index_never_sends_the_profile_to_the_account_chooser(self) -> None:
        from vforge.flow import accounts as fa

        acc = {"id": 99, "project_url": "https://flow.google.com/u/3/project/abc-123"}
        with mock.patch.object(fa, "default_account_id", return_value=1):
            self.assertEqual("https://flow.google.com/u/0/project/abc-123", fa.flow_url_for(acc))
            self.assertEqual("https://flow.google.com/u/0/project/abc-123", fa.flow_url_for({"id": 99, "project_url": "https://flow.google.com/u/0/project/abc-123"}))
            self.assertEqual("https://flow.google.com/", fa.flow_url_for({"id": 99, "project_url": "https://flow.google.com/u/3/project/YOUR_PROJECT_ID"}))
            self.assertEqual("https://flow.google.com/u/0/", fa.flow_url_for({"id": 99, "project_url": "https://flow.google.com/u/7/"}))


class BadgeUiTests(unittest.TestCase):
    def test_header_badge_follows_the_real_session(self) -> None:
        js = (STATIC / "js" / "studio.js").read_text(encoding="utf-8")
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        for needle in ("pollFlowSession", "rot.needs_login", "Phiên Flow đã hết", "flowSessionTimer", "triggerInteractiveFlowLogin()"):
            self.assertIn(needle, js)
        self.assertIn(".pill-flow.is-dead", css)


if __name__ == "__main__":
    unittest.main()
