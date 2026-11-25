"""`vf campaign ...`, `vf new --campaign`, plan-validate linking, `vf batch --campaign`: the CLI side of the
campaign -> video hierarchy. Each `projects/<slug>/` is one final video; the campaign lives in the Studio DB."""
from __future__ import annotations

import json
import unittest

import vforge.core.database as db
from vforge.core import campaigns as campaign_helpers
from tests.parity import fixtures as fx
from tests.parity import harness as H


def vf(*argv: str) -> tuple:
    code, out = H.run_vf(*argv, "--json")
    return code, H.extract_json(out)


def make_plan(sb, slug: str) -> int:
    """Write a valid plan for `slug` and sync it; returns the DB project id."""
    fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
    (sb.projects / slug / "02_plan" / "plan.json").write_text(json.dumps(fx.make_plan("reference/demo_ref.png")), encoding="utf-8")
    code, res = vf("plan-validate", slug)
    assert code == 0, res
    return int(json.loads((sb.projects / slug / "project.json").read_text(encoding="utf-8"))["db_project_id"])


def campaign_of(pid: int):
    conn = db.get_db()
    try:
        return conn.execute("SELECT c.* FROM projects p JOIN campaigns c ON c.id = p.campaign_id WHERE p.id = ?", (pid,)).fetchone()
    finally:
        conn.close()


def count(sql: str, *params) -> int:
    conn = db.get_db()
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


class SlugTests(unittest.TestCase):
    def test_slugify_handles_vietnamese_and_symbols(self) -> None:
        self.assertEqual("ca-phe-u-lanh-12-12", campaign_helpers.slugify("Cà phê ủ lạnh — 12.12"))
        self.assertEqual("duong-do", campaign_helpers.slugify("Đường Đỏ"))
        self.assertEqual("", campaign_helpers.slugify("— …"))


class CampaignCommandTests(unittest.TestCase):
    def test_new_list_show_and_duplicate_slug(self) -> None:
        with H.sandbox():
            code, res = vf("campaign", "new", "Cafe-T12", "--title", "Cà phê T12", "--product", "Cà phê ủ lạnh")
            self.assertEqual((0, "cafe-t12"), (code, res["slug"]))
            code, res = vf("campaign", "new", "cafe-t12")
            self.assertEqual(1, code)  # already exists -> input error
            code, res = vf("campaign", "list")
            self.assertEqual(0, code)
            self.assertEqual(["cafe-t12"], [c["slug"] for c in res["campaigns"]])
            self.assertEqual("Cà phê T12", res["campaigns"][0]["title"])
            code, res = vf("campaign", "show", "cafe-t12")
            self.assertEqual((0, []), (code, res["videos"]))
            code, res = vf("campaign", "show", "nope")
            self.assertEqual(1, code)

    def test_show_accepts_the_numeric_id(self) -> None:
        with H.sandbox():
            cid = vf("campaign", "new", "alpha")[1]["campaign_id"]
            code, res = vf("campaign", "show", str(cid))
            self.assertEqual((0, "alpha"), (code, res["campaign"]["slug"]))


class VideoLinkingTests(unittest.TestCase):
    def test_new_with_campaign_links_the_video_when_the_plan_is_synced(self) -> None:
        with H.sandbox() as sb:
            vf("campaign", "new", "cafe", "--title", "Cà phê")
            code, res = vf("new", "video-a", "--title", "Video A", "--campaign", "cafe")
            self.assertEqual((0, "cafe"), (code, res["campaign"]))
            manifest = json.loads((sb.projects / "video-a" / "project.json").read_text(encoding="utf-8"))
            self.assertEqual("cafe", manifest["campaign"])
            pid = make_plan(sb, "video-a")
            self.assertEqual("cafe", campaign_of(pid)["slug"])
            # no leftover automatic single-video campaign
            self.assertEqual(1, count("SELECT COUNT(*) FROM campaigns"))

    def test_two_videos_one_campaign_and_show_reports_each_pipeline(self) -> None:
        with H.sandbox() as sb:
            vf("campaign", "new", "cafe")
            for slug in ("video-a", "video-b"):
                vf("new", slug, "--title", slug.upper(), "--campaign", "cafe")
                make_plan(sb, slug)
            code, res = vf("campaign", "show", "cafe")
            self.assertEqual(0, code)
            self.assertEqual(["video-a", "video-b"], [v["slug"] for v in res["videos"]])
            self.assertEqual({"research": "6/6", "script": "2/2", "images": "0/3", "videos": "0/3", "voice": "chờ", "merge": "chờ"}, res["videos"][0]["stages"])
            code, res = vf("status", "video-b")
            self.assertEqual("cafe", res["campaign"]["slug"])

    def test_new_with_unknown_campaign_creates_nothing(self) -> None:
        with H.sandbox() as sb:
            code, res = vf("new", "orphan", "--campaign", "ghost")
            self.assertEqual(1, code)
            self.assertFalse((sb.projects / "orphan").exists())

    def test_a_video_made_without_a_campaign_gets_its_own_and_can_be_moved_without_leaving_a_husk(self) -> None:
        with H.sandbox() as sb:
            vf("new", "solo", "--title", "Solo")
            pid = make_plan(sb, "solo")
            self.assertEqual("solo", campaign_of(pid)["slug"])  # automatic single-video campaign (named after the video at `vf new`)
            self.assertEqual(1, count("SELECT COUNT(*) FROM campaigns"))
            vf("campaign", "new", "bundle")
            code, res = vf("campaign", "add", "bundle", "solo")
            self.assertEqual((0, ["solo"]), (code, res["linked_now"]))
            self.assertEqual("bundle", campaign_of(pid)["slug"])
            self.assertEqual(1, count("SELECT COUNT(*) FROM campaigns"))  # the emptied automatic one is gone
            manifest = json.loads((sb.projects / "solo" / "project.json").read_text(encoding="utf-8"))
            self.assertEqual("bundle", manifest["campaign"])

    def test_add_before_the_plan_exists_links_at_once_and_keeps_the_link_after_plan_validate(self) -> None:
        with H.sandbox() as sb:
            vf("campaign", "new", "bundle")
            vf("new", "later", "--title", "Later")
            code, res = vf("campaign", "add", "bundle", "later")
            self.assertEqual((["later"], []), (res["linked_now"], res["linked_on_plan_validate"]))  # `vf new` already registered it
            pid = make_plan(sb, "later")
            self.assertEqual("bundle", campaign_of(pid)["slug"])

    def test_add_rejects_unknown_video_or_campaign(self) -> None:
        with H.sandbox():
            vf("campaign", "new", "bundle")
            self.assertEqual(1, vf("campaign", "add", "bundle", "missing")[0])
            self.assertEqual(1, vf("campaign", "add", "ghost", "missing")[0])

    def test_replanning_keeps_the_video_in_its_campaign(self) -> None:
        with H.sandbox() as sb:
            vf("campaign", "new", "cafe")
            vf("new", "v", "--campaign", "cafe")
            pid = make_plan(sb, "v")
            self.assertEqual(pid, make_plan(sb, "v"))  # second sync updates the same project
            self.assertEqual("cafe", campaign_of(pid)["slug"])
            self.assertEqual(1, count("SELECT COUNT(*) FROM projects"))


class BatchCampaignTests(unittest.TestCase):
    def test_batch_needs_something_to_run(self) -> None:
        with H.sandbox():
            self.assertEqual(1, vf("batch", "--dry-run")[0])
            self.assertEqual(1, vf("batch", "--campaign", "ghost", "--dry-run")[0])

    def test_batch_campaign_collects_local_videos_and_skips_finished_ones(self) -> None:
        with H.sandbox() as sb:
            vf("campaign", "new", "cafe")
            pids = {}
            for slug in ("video-a", "video-b"):
                vf("new", slug, "--campaign", "cafe")
                pids[slug] = make_plan(sb, slug)
            # a video made in the Web Studio has no local folder: reported, not run
            import vforge.studio.server as srv
            web = srv.api_create_project(srv.CreateProjectReq(campaign_id=campaign_of(pids["video-a"])["id"], title="Web only", scene_count=2, target_duration=6), user={"id": 1, "role": "admin", "display_name": "A"})["project_id"]
            # video-b already has its master
            (sb.root / "m.mp4").write_bytes(b"x")
            conn = db.get_db()
            conn.execute("UPDATE projects SET merged_video_relpath = 'm.mp4' WHERE id = ?", (pids["video-b"],))
            (sb.root / "c.mp4").write_bytes(b"x")  # finished = master AND a clip for every scene
            conn.execute("UPDATE scenes SET video_clip_relpath = 'c.mp4' WHERE project_id = ?", (pids["video-b"],))
            conn.commit()
            conn.close()
            from unittest import mock
            with mock.patch("vforge.cli.commands.batch.C.list_flow_account_ids", return_value=[1, 2]):
                code, res = vf("batch", "--campaign", "cafe", "--dry-run")
                self.assertEqual(0, code, res)
                self.assertEqual(["video-a"], sorted(s for v in res["initial_assignment"].values() for s in v))
                self.assertEqual([web], res["skipped_web_only_video_ids"])
                code, res = vf("batch", "--campaign", "cafe", "--include-done", "--dry-run")
                self.assertEqual(["video-a", "video-b"], sorted(s for v in res["initial_assignment"].values() for s in v))


if __name__ == "__main__":
    unittest.main()
