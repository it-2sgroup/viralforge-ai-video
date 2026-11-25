"""Campaign -> video hierarchy: DB migration, the campaign API, per-video pipeline progress, duplicate / move / delete,
and the running-stage registry. A video is still a `projects` row, so the CLI and the render workers are untouched."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException

import vforge.core.database as db
import vforge.studio.campaigns as campaigns
import vforge.studio.server as srv
from tests.parity import fixtures as fx
from tests.parity import harness as H

ADMIN = {"id": 1, "role": "admin", "display_name": "Admin"}

LEGACY_SCHEMA = """
CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, display_name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member', password_hash TEXT NOT NULL, salt TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE projects (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, title TEXT NOT NULL,
    video_genre TEXT NOT NULL DEFAULT 'custom-freeform', aspect_ratio TEXT NOT NULL DEFAULT '9:16',
    target_duration REAL NOT NULL DEFAULT 30.0, topic_or_product TEXT NOT NULL DEFAULT '',
    style_bible_json TEXT NOT NULL DEFAULT '{}', reference_assets_json TEXT NOT NULL DEFAULT '[]',
    merged_video_relpath TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE scenes (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, scene_order INTEGER NOT NULL,
    phase_label TEXT NOT NULL DEFAULT 'SCENE', duration_sec REAL NOT NULL DEFAULT 3.0,
    framing TEXT NOT NULL DEFAULT 'MEDIUM / POV', camera_move TEXT NOT NULL DEFAULT 'push 1.00>1.10',
    transition_type TEXT NOT NULL DEFAULT 'pushCut', description_vi TEXT NOT NULL DEFAULT '',
    voiceover_vi TEXT NOT NULL DEFAULT '', on_screen_text TEXT NOT NULL DEFAULT '', image_prompt TEXT NOT NULL DEFAULT '',
    video_prompt TEXT NOT NULL DEFAULT '', ref_image_relpath TEXT NOT NULL DEFAULT '',
    first_frame_relpath TEXT NOT NULL DEFAULT '', video_clip_relpath TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft', updated_at REAL NOT NULL);
"""


def one(sql: str, *params):
    conn = db.get_db()
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def many(sql: str, *params) -> list:
    conn = db.get_db()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def new_video(campaign_id: int | None, title: str = "V", user: dict = ADMIN) -> int:
    req = srv.CreateProjectReq(campaign_id=campaign_id, title=title, video_genre="product-demo", topic_or_product="Demo", scene_count=3, target_duration=9)
    return srv.api_create_project(req, user=user)["project_id"]


def add_member(username: str = "member") -> dict:
    res = srv._create_user(username, username.title(), "member-pass-1", "member")
    return {"id": res["user"]["id"], "role": "member", "display_name": username.title()}


class MigrationTests(unittest.TestCase):
    def test_a_legacy_database_gets_one_campaign_per_existing_video_and_keeps_every_scene(self) -> None:
        with H.sandbox() as sb, tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp) / "legacy.db"
            conn = sqlite3.connect(str(legacy))
            conn.executescript(LEGACY_SCHEMA)
            now = time.time()
            conn.execute("INSERT INTO users (username, display_name, role, password_hash, salt, created_at) VALUES ('admin','A','admin','x','y',?)", (now,))
            for i in (1, 2):
                conn.execute("INSERT INTO projects (user_id, title, topic_or_product, created_at, updated_at) VALUES (1, ?, ?, ?, ?)", (f"Old {i}", f"Prod {i}", now, now))
                conn.execute("INSERT INTO scenes (project_id, scene_order, updated_at) VALUES (?, 1, ?)", (i, now))
                conn.execute("INSERT INTO scenes (project_id, scene_order, updated_at) VALUES (?, 2, ?)", (i, now))
            conn.commit()
            conn.close()

            with mock.patch.object(db, "DB_PATH", legacy):
                db.init_db()
                db.init_db()  # idempotent
                projects = many("SELECT id, title, campaign_id FROM projects ORDER BY id")
                campaigns_rows = many("SELECT * FROM campaigns ORDER BY id")
                self.assertEqual(2, len(campaigns_rows))
                self.assertEqual([c["id"] for c in campaigns_rows], [p["campaign_id"] for p in projects])
                self.assertEqual(["Old 1", "Old 2"], [c["title"] for c in campaigns_rows])
                self.assertEqual(4, one("SELECT COUNT(*) AS n FROM scenes")["n"])

    def test_campaigns_made_before_the_auto_flag_are_flagged_once_and_never_reflagged(self) -> None:
        with H.sandbox():
            now = time.time()
            conn = db.get_db()
            # 1.1.0-style data: an automatic campaign (same instant, same title) and a campaign a person made on purpose
            conn.execute("INSERT INTO projects (user_id, campaign_id, title, created_at, updated_at) VALUES (1, NULL, 'Auto one', ?, ?)", (now, now))
            conn.execute("INSERT INTO campaigns (user_id, title, created_at, updated_at) VALUES (1, 'Named', ?, ?)", (now + 5, now + 5))
            named = conn.execute("SELECT id FROM campaigns WHERE title = 'Named'").fetchone()["id"]
            conn.execute("INSERT INTO projects (user_id, campaign_id, title, created_at, updated_at) VALUES (1, ?, 'Named', ?, ?)", (named, now + 9, now + 9))
            conn.execute("DROP TRIGGER trg_projects_default_campaign")
            conn.execute("ALTER TABLE campaigns DROP COLUMN auto")
            conn.commit()
            conn.close()

            db.init_db()
            flags = {r["title"]: r["auto"] for r in many("SELECT title, auto FROM campaigns")}
            self.assertEqual({"Auto one": 1, "Named": 0}, flags)

            srv.api_update_campaign(one("SELECT id FROM campaigns WHERE title = 'Auto one'")["id"], srv.UpdateCampaignReq(notes="chosen now"), user=ADMIN)
            db.init_db()  # a later start must not flag it again
            self.assertEqual(0, one("SELECT auto FROM campaigns WHERE title = 'Auto one'")["auto"])

    def test_projects_inserted_by_code_that_ignores_campaigns_still_get_one(self) -> None:
        with H.sandbox() as sb:
            conn = db.get_db()
            now = time.time()
            conn.execute("INSERT INTO projects (user_id, title, created_at, updated_at) VALUES (1, 'CLI made', ?, ?)", (now, now))
            conn.commit()
            conn.close()
            row = one("SELECT p.campaign_id, c.title FROM projects p JOIN campaigns c ON c.id = p.campaign_id WHERE p.title = 'CLI made'")
            self.assertEqual("CLI made", row["title"])

    def test_vf_plan_import_creates_a_campaign(self) -> None:
        with H.sandbox() as sb:
            H.run_vf("new", "fx", "--title", "FX", "--json")
            fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
            (sb.projects / "fx" / "02_plan" / "plan.json").write_text(json.dumps(fx.make_plan("reference/demo_ref.png")), encoding="utf-8")
            H.run_vf("plan-validate", "fx", "--json")
            pid = int(json.loads((sb.projects / "fx" / "project.json").read_text(encoding="utf-8"))["db_project_id"])
            self.assertIsNotNone(one("SELECT campaign_id FROM projects WHERE id = ?", pid)["campaign_id"])


class CampaignApiTests(unittest.TestCase):
    def test_several_videos_live_in_one_campaign_and_a_plain_project_gets_its_own(self) -> None:
        with H.sandbox():
            cid = srv.api_create_campaign(srv.CreateCampaignReq(title="Cà phê T12", topic_or_product="Cà phê ủ lạnh"), user=ADMIN)["campaign_id"]
            a, b = new_video(cid, "Video A"), new_video(cid, "Video B")
            solo = new_video(None, "Solo")
            camp = srv.api_get_campaign(cid, user=ADMIN)["campaign"]
            self.assertEqual(["Video A", "Video B"], [v["title"] for v in camp["videos"]])
            self.assertEqual(2, camp["video_count"])
            self.assertEqual(3, camp["videos"][0]["scene_total"])
            solo_campaign = one("SELECT campaign_id FROM projects WHERE id = ?", solo)["campaign_id"]
            self.assertNotEqual(cid, solo_campaign)
            listed = {c["id"]: c for c in srv.api_list_campaigns(user=ADMIN)["campaigns"]}
            self.assertEqual(2, listed[cid]["video_count"])
            self.assertEqual(1, listed[solo_campaign]["video_count"])
            self.assertEqual(6, listed[cid]["scene_total"])
            # scenes stay isolated per video
            self.assertEqual(3, len(many("SELECT id FROM scenes WHERE project_id = ?", a)))
            self.assertEqual(3, len(many("SELECT id FROM scenes WHERE project_id = ?", b)))

    def test_pipeline_progress_follows_the_files_on_disk(self) -> None:
        with H.sandbox() as sb:
            cid = srv.api_create_campaign(srv.CreateCampaignReq(title="C"), user=ADMIN)["campaign_id"]
            vid = new_video(cid)
            scenes = many("SELECT id FROM scenes WHERE project_id = ? ORDER BY scene_order", vid)
            conn = db.get_db()
            for i, s in enumerate(scenes[:2], 1):
                frame = sb.root / "img" / f"f{i}.jpg"
                clip = sb.root / "img" / f"c{i}.mp4"
                frame.parent.mkdir(exist_ok=True)
                frame.write_bytes(b"x")
                if i == 1:
                    clip.write_bytes(b"x")
                conn.execute("UPDATE scenes SET first_frame_relpath = ?, video_clip_relpath = ? WHERE id = ?",
                             (f"img/f{i}.jpg", f"img/c{i}.mp4" if i == 1 else "img/missing.mp4", s["id"]))
            conn.commit()
            conn.close()
            video = srv.api_get_campaign(cid, user=ADMIN)["campaign"]["videos"][0]
            by = {s["key"]: s for s in video["stages"]}
            self.assertEqual((2, 3, "partial"), (by["images"]["done"], by["images"]["total"], by["images"]["state"]))
            self.assertEqual((1, "partial"), (by["videos"]["done"], by["videos"]["state"]))  # the missing clip does not count
            self.assertEqual("pending", by["voice"]["state"])
            self.assertEqual("progress", video["status"])
            self.assertTrue(video["thumb_url"])
            self.assertFalse(video["merged_video_url"])

            merged = sb.root / "m.mp4"
            merged.write_bytes(b"x")
            conn = db.get_db()
            conn.execute("UPDATE projects SET merged_video_relpath = 'm.mp4' WHERE id = ?", (vid,))
            conn.commit()
            conn.close()
            video = srv.api_get_campaign(cid, user=ADMIN)["campaign"]["videos"][0]
            by = {s["key"]: s for s in video["stages"]}
            self.assertEqual("progress", video["status"])  # a master built from 1 of 3 clips is a draft, not a finished video
            self.assertEqual(("partial", True), (by["merge"]["state"], by["merge"]["draft"]))
            self.assertIsNone(by["merge"]["finished_at"])
            self.assertTrue(video["merged_video_url"])

            conn = db.get_db()
            for i, s in enumerate(scenes, 1):
                clip = sb.root / "img" / f"c{i}.mp4"
                clip.write_bytes(b"x")
                conn.execute("UPDATE scenes SET video_clip_relpath = ? WHERE id = ?", (f"img/c{i}.mp4", s["id"]))
            conn.commit()
            conn.close()
            video = srv.api_get_campaign(cid, user=ADMIN)["campaign"]["videos"][0]
            by = {s["key"]: s for s in video["stages"]}
            self.assertEqual("done", video["status"])
            self.assertEqual("done", by["merge"]["state"])
            self.assertTrue(by["merge"]["finished_at"])
            self.assertTrue(by["videos"]["finished_at"] and by["videos"]["started_at"] <= by["videos"]["finished_at"])
            self.assertTrue(video["timing"]["finished_at"])

            detail = srv.api_get_project_detail(vid, user=ADMIN)["project"]  # the studio view gets the same timing + per-scene times
            self.assertEqual("done", detail["pipeline"]["status"])
            self.assertTrue(detail["pipeline"]["timing"]["created_at"])
            first, third = detail["scenes"][0], detail["scenes"][2]
            self.assertTrue(first["first_frame_at"] and first["video_clip_at"])
            self.assertIsNone(third["first_frame_at"])  # no image was made for scene 3

    def test_running_stage_is_reported_while_a_worker_runs_and_cleared_after(self) -> None:
        with H.sandbox():
            cid = srv.api_create_campaign(srv.CreateCampaignReq(title="C"), user=ADMIN)["campaign_id"]
            vid = new_video(cid)
            seen: dict = {}

            def worker():
                seen["during"] = srv.api_get_campaign(cid, user=ADMIN)["campaign"]
                seen["listed"] = {c["id"]: c for c in srv.api_list_campaigns(user=ADMIN)["campaigns"]}[cid]

            campaigns.run_tracked(vid, "both", worker)
            video = seen["during"]["videos"][0]
            self.assertEqual("running", video["status"])
            self.assertEqual(["images", "videos"], video["running_stages"])
            self.assertEqual(1, seen["listed"]["videos_running"])
            after = srv.api_get_campaign(cid, user=ADMIN)["campaign"]["videos"][0]
            self.assertNotEqual("running", after["status"])
            with self.assertRaises(RuntimeError):
                campaigns.run_tracked(vid, "voice", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
            self.assertEqual(set(), campaigns.active_stages(vid))  # cleared even when the worker raised

    def test_duplicate_video_copies_scenes_without_media_and_stays_in_the_campaign(self) -> None:
        with H.sandbox():
            cid = srv.api_create_campaign(srv.CreateCampaignReq(title="C"), user=ADMIN)["campaign_id"]
            vid = new_video(cid, "Original")
            conn = db.get_db()
            conn.execute("UPDATE scenes SET first_frame_relpath = 'a.jpg', video_clip_relpath = 'a.mp4' WHERE project_id = ?", (vid,))
            conn.execute("UPDATE projects SET merged_video_relpath = 'm.mp4' WHERE id = ?", (vid,))
            conn.commit()
            conn.close()
            new_id = srv.api_duplicate_video(vid, srv.DuplicateVideoReq(), user=ADMIN)["project_id"]
            row = one("SELECT * FROM projects WHERE id = ?", new_id)
            self.assertEqual(cid, row["campaign_id"])
            self.assertEqual("Original (bản sao)", row["title"])
            self.assertEqual("", row["merged_video_relpath"])
            copies = many("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order", new_id)
            originals = many("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order", vid)
            self.assertEqual(len(originals), len(copies))
            self.assertEqual([o["image_prompt"] for o in originals], [c["image_prompt"] for c in copies])
            self.assertEqual({""}, {c["first_frame_relpath"] + c["video_clip_relpath"] for c in copies})
            self.assertEqual("a.mp4", many("SELECT video_clip_relpath FROM scenes WHERE project_id = ? LIMIT 1", vid)[0]["video_clip_relpath"])  # original untouched

    def test_overview_lists_video_ids_and_moving_the_only_video_of_an_automatic_campaign_drops_it(self) -> None:
        """The 'Chuyển' button of a one-video card: the old automatic campaign vanishes, a real one keeps its other videos."""
        with H.sandbox():
            solo = new_video(None, "Old single video")  # automatic one-video campaign, as every pre-1.1 video has
            auto_campaign = one("SELECT campaign_id FROM projects WHERE id = ?", solo)["campaign_id"]
            target = srv.api_create_campaign(srv.CreateCampaignReq(title="Real campaign"), user=ADMIN)["campaign_id"]
            keep = new_video(target, "Already there")
            listed = {c["id"]: c for c in srv.api_list_campaigns(user=ADMIN)["campaigns"]}
            self.assertEqual([solo], listed[auto_campaign]["video_ids"])
            self.assertEqual([keep], listed[target]["video_ids"])

            srv.api_update_project(solo, srv.UpdateProjectReq(campaign_id=target), user=ADMIN)
            listed = {c["id"]: c for c in srv.api_list_campaigns(user=ADMIN)["campaigns"]}
            self.assertNotIn(auto_campaign, listed)  # emptied automatic campaign removed
            self.assertEqual({solo, keep}, set(listed[target]["video_ids"]))
            self.assertEqual(2, listed[target]["video_count"])

    def test_moving_a_video_out_of_a_named_campaign_keeps_that_campaign(self) -> None:
        with H.sandbox():
            named = srv.api_create_campaign(srv.CreateCampaignReq(title="Named"), user=ADMIN)["campaign_id"]
            other = srv.api_create_campaign(srv.CreateCampaignReq(title="Other"), user=ADMIN)["campaign_id"]
            vid = new_video(named, "Named")  # same title as the campaign, but the campaign was created on purpose
            srv.api_update_project(vid, srv.UpdateProjectReq(campaign_id=other), user=ADMIN)
            self.assertEqual(0, srv.api_get_campaign(named, user=ADMIN)["campaign"]["video_count"])

    def test_move_video_to_another_campaign(self) -> None:
        with H.sandbox():
            c1 = srv.api_create_campaign(srv.CreateCampaignReq(title="One"), user=ADMIN)["campaign_id"]
            c2 = srv.api_create_campaign(srv.CreateCampaignReq(title="Two"), user=ADMIN)["campaign_id"]
            vid = new_video(c1)
            srv.api_update_project(vid, srv.UpdateProjectReq(campaign_id=c2), user=ADMIN)
            self.assertEqual(c2, one("SELECT campaign_id FROM projects WHERE id = ?", vid)["campaign_id"])
            self.assertEqual(0, srv.api_get_campaign(c1, user=ADMIN)["campaign"]["video_count"])
            detail = srv.api_get_project_detail(vid, user=ADMIN)["project"]
            self.assertEqual({"id": c2, "title": "Two"}, detail["campaign"])

    def test_deleting_a_campaign_removes_its_videos_and_scenes_but_not_other_campaigns(self) -> None:
        with H.sandbox():
            c1 = srv.api_create_campaign(srv.CreateCampaignReq(title="One"), user=ADMIN)["campaign_id"]
            c2 = srv.api_create_campaign(srv.CreateCampaignReq(title="Two"), user=ADMIN)["campaign_id"]
            v1, v2 = new_video(c1), new_video(c2)
            srv.api_delete_campaign(c1, user=ADMIN)
            self.assertEqual([], many("SELECT id FROM projects WHERE id = ?", v1))
            self.assertEqual([], many("SELECT id FROM scenes WHERE project_id = ?", v1))
            self.assertEqual(3, len(many("SELECT id FROM scenes WHERE project_id = ?", v2)))
            with self.assertRaises(HTTPException) as ctx:
                srv.api_get_campaign(c1, user=ADMIN)
            self.assertEqual(404, ctx.exception.status_code)

    def test_a_running_video_blocks_deleting_its_campaign(self) -> None:
        with H.sandbox():
            cid = srv.api_create_campaign(srv.CreateCampaignReq(title="C"), user=ADMIN)["campaign_id"]
            vid = new_video(cid)

            def worker():
                with self.assertRaises(HTTPException) as ctx:
                    srv.api_delete_campaign(cid, user=ADMIN)
                self.assertEqual(409, ctx.exception.status_code)

            campaigns.run_tracked(vid, "videos", worker)
            self.assertTrue(srv.api_delete_campaign(cid, user=ADMIN)["ok"])

    def test_only_the_owner_or_an_admin_can_change_a_campaign_or_add_videos_to_it(self) -> None:
        with H.sandbox():
            member = add_member()
            cid = srv.api_create_campaign(srv.CreateCampaignReq(title="Admin's"), user=ADMIN)["campaign_id"]
            for call in (
                lambda: srv.api_update_campaign(cid, srv.UpdateCampaignReq(title="x"), user=member),
                lambda: srv.api_delete_campaign(cid, user=member),
                lambda: new_video(cid, user=member),
            ):
                with self.assertRaises(HTTPException) as ctx:
                    call()
                self.assertEqual(403, ctx.exception.status_code)
            mine = srv.api_create_campaign(srv.CreateCampaignReq(title="Mine"), user=member)["campaign_id"]
            self.assertTrue(srv.api_update_campaign(mine, srv.UpdateCampaignReq(title="Renamed"), user=member)["ok"])
            vid = new_video(mine, user=member)
            moved = srv.UpdateProjectReq(campaign_id=cid)  # cannot move a video into someone else's campaign
            with self.assertRaises(HTTPException) as ctx:
                srv.api_update_project(vid, moved, user=member)
            self.assertEqual(403, ctx.exception.status_code)
            self.assertEqual(404, self._status(lambda: srv.api_update_campaign(9999, srv.UpdateCampaignReq(title="x"), user=member)))

    @staticmethod
    def _status(call) -> int:
        try:
            call()
        except HTTPException as exc:
            return exc.status_code
        return 200

    def test_a_campaign_needs_a_name(self) -> None:
        with H.sandbox():
            with self.assertRaises(HTTPException) as ctx:
                srv.api_create_campaign(srv.CreateCampaignReq(title="  "), user=ADMIN)
            self.assertEqual(400, ctx.exception.status_code)


class CampaignUiTests(unittest.TestCase):
    """The static UI wiring (no browser): the three levels exist and every asset URL carries the SAME cache-busting
    version, so a UI update can never mix fresh HTML with stale cached CSS/JS again."""

    STATIC = Path(__file__).resolve().parents[1] / "vforge" / "studio" / "static"

    def test_html_has_the_three_levels_and_hash_routes_are_wired(self) -> None:
        html = (self.STATIC / "index.html").read_text(encoding="utf-8")
        for needle in ('id="campaignsView"', 'id="campaignDetailView"', 'id="studioView"', 'id="videoSwitch"', 'id="newCampaignModal"', 'id="editCampaignModal"'):
            self.assertIn(needle, html)
        js = (self.STATIC / "js" / "studio.js").read_text(encoding="utf-8")
        for needle in ("#/campaigns", "#/campaign/", "#/video/", "hashchange"):
            self.assertIn(needle, js)
        self.assertIn("campaign_id: state.newVideoCampaignId", js)  # a new video is always created inside a campaign
        for needle in ('id="moveVideoModal"', 'data-ui="openMoveVideoFromStudio"', 'id="mvCampaign"'):
            self.assertIn(needle, html)
        self.assertIn("campaign_id: Number(target)", js)  # the move dialog uses PUT /api/projects/{id}
        cards = (self.STATIC / "js" / "campaigns.js").read_text(encoding="utf-8")
        self.assertEqual(2, cards.count('data-action="move-video"'))  # one-video campaign card + every video row

    def test_every_asset_url_uses_one_cache_busting_version(self) -> None:
        import re

        versions = set()
        for rel in ("index.html", "js/studio.js", "js/dom.js", "js/campaigns.js", "js/research.js"):
            text = (self.STATIC / rel).read_text(encoding="utf-8")
            found = re.findall(r"\.(?:js|css)\?v=(\d+)", text)
            self.assertTrue(found, f"{rel} has no versioned asset URL")
            versions.update(found)
        self.assertEqual(1, len(versions), f"mixed asset versions: {versions}")

    def test_every_symbol_the_ui_uses_exists_in_the_sprite(self) -> None:
        import re

        html = (self.STATIC / "index.html").read_text(encoding="utf-8")
        defined = set(re.findall(r'<symbol id="i-([\w-]+)"', html))
        used = set(re.findall(r'<use href="#i-([\w-]+)"', html))
        for rel in ("js/studio.js", "js/dom.js", "js/campaigns.js", "js/research.js"):
            text = (self.STATIC / rel).read_text(encoding="utf-8")
            used |= set(re.findall(r'icon\(\s*"([\w-]+)"', text))
            for block in re.findall(r"STEP_ICON\s*=\s*\{(.*?)\};", text, re.DOTALL):  # icon names kept in lookup tables
                used |= set(re.findall(r':\s*"([\w-]+)"', block))
        self.assertEqual(set(), used - defined, "icons used but missing from the SVG sprite")


if __name__ == "__main__":
    unittest.main()
