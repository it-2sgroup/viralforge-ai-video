"""One Google Flow project per campaign: the mapping, `vf campaign flow-project`, how the render opens the project
(never the shared one) and the exact-file-name match that stops one product's picture being attached for another."""
from __future__ import annotations

import json
import unittest

import vforge.core.database as db
from vforge.flow import campaign_project as cp
from vforge.flow import common as flow_common
from tests.parity import harness as H

URL_A = "https://flow.google.com/u/3/project/aaaaaaaa-1111-2222-3333-444444444444"
URL_B = "https://flow.google.com/u/3/project/bbbbbbbb-1111-2222-3333-444444444444"


def vf(*argv: str) -> tuple:
    code, out = H.run_vf(*argv, "--json")
    return code, H.extract_json(out)


class FakeLocator:
    def __init__(self, page, kind):
        self.page, self.kind = page, kind

    @property
    def first(self):
        return self

    def count(self):
        if self.kind == "new-project":
            return 1 if self.page.has_new_button else 0
        return 1 if self.kind == "title-input" else 0

    def click(self, **_kw):
        if self.kind == "new-project":
            self.page.url = self.page.created_url

    def is_visible(self):
        return self.kind == "title-input"


class FakePage:
    """Just enough of a Playwright page: goto(), url, the «Dự án mới» button and a keyboard."""

    def __init__(self, created_url=URL_B, has_new_button=True, redirect_missing=False):
        self.url = ""
        self.created_url, self.has_new_button, self.redirect_missing = created_url, has_new_button, redirect_missing
        self.visited = []
        self.keyboard = self
        self.typed = []

    def goto(self, url, **_kw):
        self.visited.append(url)
        if "/project/" in url and self.redirect_missing:
            self.url = "https://flow.google.com/u/3/"  # a deleted project bounces back to the list
        else:
            self.url = url

    def wait_for_timeout(self, _ms):
        pass

    def press(self, _key):
        pass

    def type(self, text, **_kw):
        self.typed.append(text)

    def locator(self, selector):
        kind = "new-project" if "Dự án mới" in selector else ("title-input" if selector.startswith("input[") else "other")
        return FakeLocator(self, kind)


def new_campaign(slug="brand-a"):
    conn = db.get_db()
    try:
        from vforge.core import campaigns as helpers
        owner = conn.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
        cid = helpers.create(conn, int(owner["id"]), "Brand A Cleaner", "", "", slug=slug)
        conn.commit()
        return cid
    finally:
        conn.close()


ACC = {"id": 1, "label": "Flow #1", "project_url": "https://flow.google.com/u/3/project/legacy-shared"}


class UrlTests(unittest.TestCase):
    def test_dashboard_and_project_urls(self) -> None:
        self.assertEqual("https://flow.google.com/u/0/", cp.dashboard_url(ACC))
        self.assertEqual("https://flow.google.com/", cp.dashboard_url({"project_url": "https://flow.google.com/u/0/project/YOUR_PROJECT_ID".replace("u/0/project/YOUR_PROJECT_ID", "")}))
        self.assertTrue(cp.is_project_url(URL_A))
        self.assertFalse(cp.is_project_url("https://flow.google.com/u/3/"))
        self.assertFalse(cp.is_project_url("javascript:alert(1)"))
        self.assertEqual(URL_A, cp.clean_project_url(URL_A + "?x=1#y"))


class StorageTests(unittest.TestCase):
    def test_save_get_list_forget_and_cascade(self) -> None:
        with H.sandbox():
            cid = new_campaign()
            conn = db.get_db()
            self.assertIsNone(cp.get(conn, cid, 1))
            with self.assertRaises(ValueError):
                cp.save(conn, cid, 1, "https://evil.example/project/x")
            cp.save(conn, cid, 1, URL_A + "?foo=1", "VF · Brand A")
            self.assertEqual(URL_A, cp.get(conn, cid, 1)["project_url"])
            cp.save(conn, cid, 1, URL_B, "VF · Brand A")  # rebinding replaces, never duplicates
            self.assertEqual([URL_B], [r["project_url"] for r in cp.list_for_campaign(conn, cid)])
            cp.save(conn, cid, 2, URL_A)
            self.assertEqual(2, len(cp.list_for_campaign(conn, cid)))
            self.assertEqual(1, cp.forget(conn, cid, 2))
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("DELETE FROM campaigns WHERE id = ?", (cid,))
            conn.commit()
            self.assertEqual([], cp.list_for_campaign(conn, cid))
            conn.close()


class OpenCampaignProjectTests(unittest.TestCase):
    def test_first_render_creates_a_project_and_remembers_it(self) -> None:
        with H.sandbox():
            cid = new_campaign()
            page, logs = FakePage(created_url=URL_B), []
            url = cp.open_campaign_project(page, ACC, cid, logs.append)
            self.assertEqual(URL_B, url)
            self.assertEqual(["https://flow.google.com/u/0/"], page.visited)  # opened the list, NOT the shared project
            self.assertNotIn(ACC["project_url"], page.visited)
            self.assertIn("VF · Brand A Cleaner", page.typed)  # named after the campaign
            conn = db.get_db()
            self.assertEqual(URL_B, cp.get(conn, cid, 1)["project_url"])
            conn.close()

    def test_next_render_reopens_the_saved_project_without_creating_another(self) -> None:
        with H.sandbox():
            cid = new_campaign()
            conn = db.get_db()
            cp.save(conn, cid, 1, URL_A, "VF · Brand A")
            conn.close()
            page = FakePage(created_url=URL_B)
            self.assertEqual(URL_A, cp.open_campaign_project(page, ACC, cid, lambda _m: None))
            self.assertEqual([URL_A], page.visited)

    def test_two_campaigns_never_share_a_project(self) -> None:
        with H.sandbox():
            a, b = new_campaign("brand-a"), new_campaign("brand-b")
            url_a = cp.open_campaign_project(FakePage(created_url=URL_A), ACC, a, lambda _m: None)
            url_b = cp.open_campaign_project(FakePage(created_url=URL_B), ACC, b, lambda _m: None)
            self.assertNotEqual(url_a, url_b)

    def test_a_deleted_project_is_replaced_by_a_new_one(self) -> None:
        with H.sandbox():
            cid = new_campaign()
            conn = db.get_db()
            cp.save(conn, cid, 1, URL_A)
            conn.close()
            page = FakePage(created_url=URL_B, redirect_missing=True)
            self.assertEqual(URL_B, cp.open_campaign_project(page, ACC, cid, lambda _m: None))

    def test_failures_stop_the_render_instead_of_falling_back_to_the_shared_project(self) -> None:
        with H.sandbox():
            cid = new_campaign()
            with self.assertRaises(cp.FlowProjectError) as ctx:
                cp.open_campaign_project(FakePage(has_new_button=False), ACC, cid, lambda _m: None)
            self.assertEqual("create", ctx.exception.code)
            page = FakePage()
            page.goto = lambda url, **_kw: setattr(page, "url", "https://accounts.google.com/signin")
            with self.assertRaises(cp.FlowProjectError) as ctx:
                cp.open_campaign_project(page, ACC, cid, lambda _m: None)
            self.assertEqual("login", ctx.exception.code)
            conn = db.get_db()
            self.assertIsNone(cp.get(conn, cid, 1))  # nothing was saved
            conn.close()


class CliTests(unittest.TestCase):
    def test_show_set_and_forget(self) -> None:
        with H.sandbox():
            vf("campaign", "new", "brand-a", "--title", "Brand A")
            code, res = vf("campaign", "flow-project", "brand-a")
            self.assertEqual((0, []), (code, res["flow_projects"]))
            self.assertIn("tự tạo", res["summary"])
            code, res = vf("campaign", "flow-project", "brand-a", "--set", URL_A)
            self.assertEqual(0, code, res)
            self.assertEqual([URL_A], [p["url"] for p in res["flow_projects"]])
            self.assertEqual(1, vf("campaign", "flow-project", "brand-a", "--set", "https://evil.example/x")[0])
            self.assertEqual(1, vf("campaign", "flow-project", "brand-a", "--set", URL_A, "--forget")[0])
            code, res = vf("campaign", "flow-project", "brand-a", "--forget")
            self.assertEqual((0, []), (code, res["flow_projects"]))
            self.assertEqual(1, vf("campaign", "flow-project", "ghost")[0])


class FakeTile:
    def __init__(self, text, visible=True):
        self.text, self.visible = text, visible

    def is_visible(self):
        return self.visible

    def inner_text(self):
        return self.text


class FakeOverlay:
    def __init__(self, tiles):
        self.tiles = tiles

    def get_by_text(self, name, exact=False):
        found = [t for t in self.tiles if (t.text == name if exact else name in t.text)]
        return FakeMatches(found)


class FakeMatches:
    def __init__(self, items):
        self.items = items

    def count(self):
        return len(self.items)

    def nth(self, i):
        return self.items[i]


class UploadedFileMatchTests(unittest.TestCase):
    def test_exact_name_wins_over_a_longer_name_that_contains_it(self) -> None:
        other, ours = FakeTile("product_b_pouch_front.png"), FakeTile("pouch_front.png")
        picked = flow_common._find_uploaded_item(FakeOverlay([other, ours]), "pouch_front.png")
        self.assertIs(ours, picked)

    def test_without_an_exact_tile_the_closest_name_is_taken_never_the_other_product(self) -> None:
        other, ours = FakeTile("product_b_pouch_front.png"), FakeTile("pouch_front.png (1)")
        picked = flow_common._find_uploaded_item(FakeOverlay([other, ours]), "pouch_front.png")
        self.assertIs(ours, picked)

    def test_hidden_or_missing_tiles_give_none(self) -> None:
        self.assertIsNone(flow_common._find_uploaded_item(FakeOverlay([FakeTile("pouch_front.png", visible=False)]), "pouch_front.png"))
        self.assertIsNone(flow_common._find_uploaded_item(FakeOverlay([]), "pouch_front.png"))


if __name__ == "__main__":
    unittest.main()
