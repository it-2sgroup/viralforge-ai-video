"""Research phase shown live in the Web Studio: step status (reported or inferred), activity feed, `vf step`, the content
the agent wrote (sources, sample-video analysis, brief, plan with every prompt) and the per-video research summary."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
import unittest
from html.parser import HTMLParser
from pathlib import Path

from fastapi import HTTPException

import vforge.core.database as db
import vforge.studio.campaigns as campaigns
import vforge.studio.server as srv
from vforge.cli import common as C
from vforge.core import research as research
from tests.parity import fixtures as fx
from tests.parity import harness as H

ADMIN = {"id": 1, "role": "admin", "display_name": "Admin"}
LOCK = "[CONSISTENCY LOCK: Same creator; same studio; same product]"


def vf(*argv: str) -> tuple:
    code, out = H.run_vf(*argv, "--json")
    return code, H.extract_json(out)


def new_video(sb, slug: str = "v1", *extra: str) -> int:
    code, res = vf("new", slug, "--title", slug.upper(), *extra)
    assert code == 0, res
    return int(res["db_project_id"])


def write_plan(sb, slug: str) -> None:
    fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
    (sb.projects / slug / "02_plan" / "plan.json").write_text(json.dumps(fx.make_plan("reference/demo_ref.png")), encoding="utf-8")


def good_brief() -> dict:
    return {
        "product_name_vi": "Cà phê ủ lạnh", "category": "food", "mode": "clone",
        "usps": ["Ủ lạnh 18 giờ", "Ít chua"], "pain_points": ["Cà phê nóng gây hồi hộp"], "visual_triggers": ["Rót cà phê qua đá"],
        "visual_anchors": {"character_anchor": "Cô gái 28 tuổi", "environment_anchor": "Phòng khách nắng", "product_anchor": "Chai nâu"},
        "reference_images": ["reference/demo_ref.png"], "custom_note": "ghi chú thêm",
    }


def q(sql: str, *params):
    """One row, connection closed (an open connection blocks deleting the sandbox DB on Windows)."""
    conn = db.get_db()
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def research_api(pid: int) -> dict:
    return srv.api_project_research(pid, user=ADMIN)["research"]


def step_map(r: dict) -> dict:
    return {s["key"]: s for s in r["steps"]}


class StepStatusTests(unittest.TestCase):
    def test_report_validates_and_keeps_a_feed(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            conn = db.get_db()
            with self.assertRaises(research.ResearchError):
                research.report(conn, pid, "nope", "running")
            with self.assertRaises(research.ResearchError):
                research.report(conn, pid, "sources", "flying")
            research.report(conn, pid, "sources", "running", "Đang khảo sát TikTok")
            started = conn.execute("SELECT started_at FROM research_steps WHERE step_key = 'sources'").fetchone()[0]
            research.report(conn, pid, "sources", "running", "Vẫn đang khảo sát")
            self.assertEqual(started, conn.execute("SELECT started_at FROM research_steps WHERE step_key = 'sources'").fetchone()[0])
            research.report(conn, pid, "sources", "done")  # no note: the previous note stays
            conn.commit()
            row = conn.execute("SELECT status, note FROM research_steps WHERE step_key = 'sources'").fetchone()
            self.assertEqual(("done", "Vẫn đang khảo sát"), (row["status"], row["note"]))
            messages = [e["message"] for e in research.feed(conn, pid)]
            conn.close()
            self.assertEqual(["Đã khởi tạo video và đăng ký vào Studio.", "Đang khảo sát TikTok", "Vẫn đang khảo sát", "Khảo sát nguồn: done"], messages)

    def test_unreported_steps_are_inferred_from_the_files_on_disk(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            steps = step_map(research_api(pid))
            self.assertEqual("done", steps["init"]["status"])
            self.assertEqual("pending", steps["brief"]["status"])  # the seeded brief.json is still the template
            self.assertEqual("pending", steps["sources"]["status"])

            pdir = sb.projects / "v1"
            (pdir / "01_research" / "sources.jsonl").write_text(json.dumps({"url": "https://x.example/a", "title": "A"}) + "\n", encoding="utf-8")
            (pdir / "01_research" / "brief.json").write_text(json.dumps(good_brief()), encoding="utf-8")
            write_plan(sb, "v1")
            steps = step_map(research_api(pid))
            self.assertEqual(("done", True), (steps["sources"]["status"], steps["sources"]["inferred"]))
            self.assertEqual(("done", True), (steps["brief"]["status"], steps["brief"]["inferred"]))
            self.assertEqual("done", steps["plan"]["status"])
            self.assertEqual("skipped", steps["analysis"]["status"])  # a plan without a sample video: the optional step was not used
            self.assertEqual("pending", steps["validate"]["status"])  # not synced into the Studio yet
            self.assertEqual("research", research_api(pid)["phase"])

    def test_a_reported_status_beats_the_files_and_a_silent_running_step_goes_stale(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            code, res = vf("step", "v1", "brief", "--status", "running", "--note", "Đang viết brief")
            self.assertEqual(0, code, res)
            r = research_api(pid)
            self.assertEqual(("running", True), (step_map(r)["brief"]["status"], r["running"]))
            self.assertEqual("brief", r["current"]["key"])
            conn = db.get_db()
            conn.execute("UPDATE research_steps SET updated_at = ? WHERE step_key = 'brief'", (time.time() - 3600,))
            conn.commit()
            conn.close()
            r = research_api(pid)
            self.assertEqual("stale", step_map(r)["brief"]["status"])
            self.assertFalse(r["running"])

    def test_phase_is_ready_only_after_validate_and_error_is_surfaced(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            vf("step", "v1", "brief", "--status", "error", "--note", "Thiếu neo hình ảnh")
            self.assertEqual("error", research_api(pid)["phase"])
            write_plan(sb, "v1")
            vf("step", "v1", "brief", "--status", "done")
            code, res = vf("plan-validate", "v1")
            self.assertEqual(0, code, res)
            r = research_api(pid)
            self.assertEqual(("ready", "done"), (r["phase"], step_map(r)["validate"]["status"]))
            self.assertIsNone(r["current"])


class CliTests(unittest.TestCase):
    def test_new_registers_the_video_in_the_studio_at_once(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            manifest = json.loads((sb.projects / "v1" / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(pid, manifest["db_project_id"])
            conn = db.get_db()
            row = conn.execute("SELECT slug, title, campaign_id FROM projects WHERE id = ?", (pid,)).fetchone()
            self.assertEqual(("v1", "V1"), (row["slug"], row["title"]))
            self.assertIsNotNone(row["campaign_id"])
            self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM scenes WHERE project_id = ?", (pid,)).fetchone()[0])
            conn.close()
            self.assertEqual(pid, new_video(sb))  # running `new` again does not create a second row
            self.assertEqual(1, q("SELECT COUNT(*) FROM projects")[0])

    def test_step_lists_reports_and_rejects_bad_input(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            code, res = vf("step", "v1")
            self.assertEqual([s[0] for s in research.STEPS], [s["step"] for s in res["steps"]])
            code, res = vf("step", "v1", "sources", "--status", "done", "--note", "5 nguồn")
            self.assertEqual(0, code)
            self.assertEqual("done", next(s for s in res["steps"] if s["step"] == "sources")["status"])
            self.assertEqual(1, vf("step", "v1", "bogus")[0])
            self.assertEqual(1, vf("step", "ghost", "sources")[0])  # no such project folder

    def test_brief_validate_reports_its_step(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            code, _ = vf("brief-validate", "v1")  # the seeded template has everything filled
            conn = db.get_db()
            row = conn.execute("SELECT status FROM research_steps WHERE step_key = 'brief' AND project_id = ?", (pid,)).fetchone()
            conn.close()
            self.assertIsNotNone(row)
            bad = good_brief()
            bad["usps"] = []
            (sb.projects / "v1" / "01_research" / "brief.json").write_text(json.dumps(bad), encoding="utf-8")
            code, res = vf("brief-validate", "v1")
            self.assertEqual(1, code)
            r = research_api(pid)
            self.assertEqual("error", step_map(r)["brief"]["status"])
            self.assertIn("usps", step_map(r)["brief"]["note"])

    def test_plan_validate_syncs_into_the_registered_row_instead_of_creating_another(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            write_plan(sb, "v1")
            code, res = vf("plan-validate", "v1")
            self.assertEqual((0, pid), (code, res["db_project_id"]))
            conn = db.get_db()
            self.assertEqual(1, conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0])
            self.assertEqual(3, conn.execute("SELECT COUNT(*) FROM scenes WHERE project_id = ?", (pid,)).fetchone()[0])
            conn.close()

    def test_ensure_synced_imports_a_plan_into_a_video_registered_by_new(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            write_plan(sb, "v1")
            self.assertEqual(pid, C._ensure_synced_db_project("v1"))
            conn = db.get_db()
            self.assertEqual(1, conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0])
            self.assertGreater(conn.execute("SELECT COUNT(*) FROM scenes WHERE project_id = ?", (pid,)).fetchone()[0], 0)
            conn.close()

    def test_old_project_folders_get_their_slug_back(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            conn = db.get_db()
            conn.execute("UPDATE projects SET slug = '' WHERE id = ?", (pid,))
            conn.commit()
            conn.close()
            db.init_db()
            self.assertEqual("v1", q("SELECT slug FROM projects WHERE id = ?", pid)[0])


class ContentTests(unittest.TestCase):
    def test_everything_the_agent_wrote_is_returned_ready_to_show(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            pdir = sb.projects / "v1"
            fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
            res_dir = pdir / "01_research"
            res_dir.joinpath("brief.json").write_text(json.dumps(good_brief()), encoding="utf-8")
            res_dir.joinpath("sources.jsonl").write_text(
                json.dumps({"platform": "tiktok", "url": "https://t.example/1", "title": "Video A", "note": "Hook mạnh", "views": 120000}) + "\n"
                + "không phải json\n"
                + json.dumps({"urls": ["https://t.example/2"], "author": "@bob", "transcript": "xin chào"}) + "\n",
                encoding="utf-8",
            )
            kf = res_dir / "refs" / "keyframes"
            kf.mkdir(parents=True, exist_ok=True)
            fx.make_ref_png(kf / "keyframe_01.jpg")
            (res_dir / "refs" / "01_video_keyframe_analysis.json").write_text(json.dumps({
                "title": "Mẫu", "author": "@bob", "source_duration_sec": 21.5, "full_transcript_original": "xin chào",
                "scenes_anatomy": [{"scene_order": 1, "narrative_role": "hook", "source_start_sec": 0, "source_end_sec": 3, "spoken_text_original": "xin chào",
                                    "framing_scale": "CLOSE", "svk_camera": "push", "visual_observation": "Tay cầm chai"}],
            }), encoding="utf-8")
            write_plan(sb, "v1")

            c = research_api(pid)["content"]
            self.assertTrue(c["has_folder"])
            b = c["brief"]
            self.assertEqual(("written", "Cà phê ủ lạnh", ["Ủ lạnh 18 giờ", "Ít chua"]), (b["state"], b["product_name_vi"], b["usps"]))
            self.assertEqual("Phòng khách nắng", b["visual_anchors"]["environment_anchor"])
            self.assertEqual({"custom_note": "ghi chú thêm"}, b["extra"])
            self.assertTrue(b["reference_images"][0]["url"].startswith("/media/reference/demo_ref.png"))
            s = c["sources"]
            self.assertEqual(3, len(s))
            self.assertEqual(("Video A", "tiktok", ["https://t.example/1"], "Hook mạnh", {"views": 120000}), (s[0]["title"], s[0]["platform"], s[0]["urls"], s[0]["note"], s[0]["fields"]))
            self.assertIn("không phải JSON", s[1]["title"])
            self.assertEqual(("@bob", "xin chào"), (s[2]["title"], s[2]["transcript"]))
            a = c["analysis"]
            self.assertEqual(("Mẫu", 1, "Tay cầm chai"), (a["title"], len(a["shots"]), a["shots"][0]["observation"]))
            self.assertTrue(a["shots"][0]["keyframe_url"])
            self.assertEqual(1, len(c["keyframes"]["frames"]))

    def test_plan_shows_the_lock_once_and_every_prompt_per_scene(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            write_plan(sb, "v1")
            plan = research_api(pid)["content"]["plan"]
            self.assertEqual("file", plan["source"])
            self.assertEqual(3, len(plan["scenes"]))
            first = plan["scenes"][0]
            full = json.loads((sb.projects / "v1" / "02_plan" / "plan.json").read_text(encoding="utf-8"))["scenes"][0]
            self.assertTrue(plan["lock"].startswith("[CONSISTENCY LOCK:"))
            self.assertFalse(first["image_prompt"].startswith("[CONSISTENCY LOCK:"))  # shown once above, not repeated
            self.assertEqual(full["image_prompt"], first["image_prompt_full"])  # the full text stays copyable
            self.assertEqual(full["video_prompt"], first["video_prompt_full"])
            self.assertEqual(full["voiceover_vi"], first["voiceover"])
            self.assertEqual(round(sum(s["duration"] for s in plan["scenes"]), 2), plan["total_duration"])

    def test_synced_scenes_flag_which_media_exists(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            write_plan(sb, "v1")
            vf("plan-validate", "v1")
            (sb.root / "a.jpg").write_bytes(b"x")
            conn = db.get_db()
            conn.execute("UPDATE scenes SET first_frame_relpath = 'a.jpg' WHERE project_id = ? AND scene_order = 1", (pid,))
            conn.commit()
            conn.close()
            scenes = research_api(pid)["content"]["plan"]["scenes"]
            self.assertEqual([True, False, False], [s["image_done"] for s in scenes])
            self.assertEqual([False, False, False], [s["video_done"] for s in scenes])

    def test_broken_files_are_reported_not_hidden_and_never_crash(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            pdir = sb.projects / "v1"
            (pdir / "01_research" / "brief.json").write_text("{ not json", encoding="utf-8")
            (pdir / "02_plan" / "plan.json").write_text("[1, 2", encoding="utf-8")
            c = research_api(pid)["content"]
            self.assertIn("JSON", c["brief"]["error"])
            self.assertIn("JSON", c["plan"]["error"])

    def test_template_brief_is_flagged_and_a_video_without_a_folder_uses_the_studio_scenes(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            self.assertEqual("template", research_api(pid)["content"]["brief"]["state"])
            web = srv.api_create_project(srv.CreateProjectReq(title="Web", scene_count=3, target_duration=9), user=ADMIN)["project_id"]
            r = research_api(web)
            self.assertFalse(r["tracked"])
            self.assertFalse(r["content"]["has_folder"])
            self.assertEqual("studio", r["content"]["plan"]["source"])
            self.assertEqual(3, len(r["content"]["plan"]["scenes"]))
            self.assertEqual("ready", r["phase"])

    def test_unsafe_slug_never_leaves_the_projects_folder_and_unknown_video_is_404(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            secret = sb.root / "secret"
            secret.mkdir()
            (secret / "brief.json").write_text("{}", encoding="utf-8")
            conn = db.get_db()
            conn.execute("UPDATE projects SET slug = '../secret' WHERE id = ?", (pid,))
            conn.commit()
            conn.close()
            self.assertFalse(research_api(pid)["content"]["has_folder"])
            with self.assertRaises(HTTPException) as ctx:
                srv.api_project_research(9999, user=ADMIN)
            self.assertEqual(404, ctx.exception.status_code)

    def test_project_detail_carries_the_research_summary(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            vf("step", "v1", "sources", "--status", "running")
            detail = srv.api_get_project_detail(pid, user=ADMIN)["project"]
            self.assertEqual(("research", True, True), (detail["research"]["phase"], detail["research"]["running"], detail["research"]["tracked"]))
            self.assertEqual("sources", detail["research"]["current"]["key"])


class CampaignPipelineTests(unittest.TestCase):
    def test_a_video_in_research_shows_the_research_stage_and_where_the_agent_is(self) -> None:
        with H.sandbox() as sb:
            vf("campaign", "new", "cafe")
            pid = new_video(sb, "v1", "--campaign", "cafe")
            vf("step", "v1", "sources", "--status", "done", "--note", "5 nguồn")
            vf("step", "v1", "brief", "--status", "running", "--note", "Đang viết")
            cid = q("SELECT campaign_id FROM projects WHERE id = ?", pid)[0]
            video = srv.api_get_campaign(cid, user=ADMIN)["campaign"]["videos"][0]
            stages = {s["key"]: s for s in video["stages"]}
            self.assertEqual(["research", "script", "images", "videos", "voice", "merge"], [s["key"] for s in video["stages"]])
            self.assertEqual(("running", 2, 6), (stages["research"]["state"], stages["research"]["done"], stages["research"]["total"]))
            self.assertEqual("pending", stages["script"]["state"])
            self.assertEqual("running", video["status"])
            self.assertEqual("brief", video["research"]["current"]["key"])
            self.assertIn("research", video["running_stages"])
            listed = {c["id"]: c for c in srv.api_list_campaigns(user=ADMIN)["campaigns"]}[cid]
            self.assertEqual((1, 1), (listed["videos_running"], listed["videos_researching"]))

            vf("step", "v1", "brief", "--status", "done")
            video = srv.api_get_campaign(cid, user=ADMIN)["campaign"]["videos"][0]
            self.assertEqual("research", video["status"])  # nothing running, research not finished, no scenes yet

    def test_videos_made_in_the_web_studio_skip_the_research_stage(self) -> None:
        with H.sandbox():
            web = srv.api_create_project(srv.CreateProjectReq(title="Web", scene_count=3, target_duration=9), user=ADMIN)["project_id"]
            cid = q("SELECT campaign_id FROM projects WHERE id = ?", web)[0]
            video = srv.api_get_campaign(cid, user=ADMIN)["campaign"]["videos"][0]
            stages = {s["key"]: s["state"] for s in video["stages"]}
            self.assertEqual(("skipped", "done"), (stages["research"], stages["script"]))
            self.assertEqual("draft", video["status"])
            self.assertFalse(video["research"]["tracked"])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PanelEscapingTests(unittest.TestCase):
    """Everything the agent writes is untrusted text: the panel must show it, never run it."""

    def test_hostile_text_is_escaped_in_every_block(self) -> None:
        evil = '<img src=x onerror=alert(1)> "q" <script>alert(2)</script>'
        payload = {
            "tracked": True, "phase": "research", "running": True, "current": {"key": "plan", "label": "Plan", "status": "running", "note": evil},
            "steps": [{"key": "plan", "label": evil, "description": evil, "optional": False, "status": "running", "note": evil, "inferred": False, "updated_at": 1, "started_at": 1}],
            "feed": [{"id": 1, "step_key": "plan", "status": "running", "message": evil, "created_at": 1}],
            "content": {
                "brief": {"state": "written", "error": None, "product_name_vi": evil, "category": evil, "mode": "", "usps": [evil], "pain_points": [evil],
                          "visual_triggers": [evil], "visual_anchors": {"character_anchor": evil}, "reference_images": [{"path": evil, "url": None}], "extra": {evil: evil}},
                "niche": {"idea": evil, "search_links": {"tiktok_vn": ['javascript:alert(1)"onmouseover="x', "https://safe.example/x"]}, "structures": [{"name_vi": evil}]},
                "sources": [{"index": 1, "title": evil, "platform": evil, "urls": ['" onclick="alert(3)'], "author": evil, "note": evil, "transcript": evil, "fields": {evil: evil}, "added_at": evil,
                             "kind": evil, "hook": evil, "structure": evil, "emotion": evil, "why_viral": evil, "takeaway": evil, "relevance": 3, "metrics": {"views": 5}, "quotes": [evil], "teardown": True}],
                "analysis": {"title": evil, "author": evil, "duration": 1, "transcript": evil, "error": None, "shots": [{"order": 1, "role": evil, "start": 0, "end": 1, "framing": evil, "camera": evil, "spoken": evil, "observation": evil, "keyframe_url": None}]},
                "keyframes": {"frames": [], "contact_sheet": None},
                "strategy": {"hook_patterns": {}, "plan": {"idea": evil, "waves": [{"id": evil, "title": evil, "goal": evil, "queries": [evil], "deliverable": evil}], "techniques": [{"name": evil, "how": evil}]},
                             "report": {"depth": evil, "score": 10, "passed": False, "elapsed_minutes": 1, "min_minutes": 25, "next_actions": [evil],
                                        "criteria": [{"key": "sources", "group": evil, "label": evil, "have": 1, "need": 12, "ok": False}]}},
                "insights": {"error": None, "pains": [{"text": evil, "extra": {"evidence": evil, "quote": evil, "intensity": evil}}], "desires": [{"text": evil, "extra": {}}],
                             "objections": [{"text": evil, "extra": {"answer_idea": evil}}], "phrases": [{"text": evil, "extra": {}}], "competitors": [{"text": evil, "extra": {"angle": evil, "weakness": evil}}],
                             "saturated_angles": [{"text": evil, "extra": {}}], "whitespace": [{"text": evil, "extra": {}}], "segments": []},
                "concepts": {"error": None, "selected": "c1", "rationale": evil, "score_labels": {"novelty": evil},
                             "candidates": [{"id": "c1", "name": evil, "hook": evil, "hook_pattern": evil, "big_idea": evil, "twist": evil, "technique": evil, "evidence": [evil],
                                             "scores": {"novelty": 5}, "total": 5, "verdict": "selected", "reason": evil, "risks": evil}]},
                "plan": {"source": "file", "meta": {"aspect_ratio": evil}, "lock": evil, "total_duration": 1, "error": evil,
                         "scenes": [{"order": 1, "phase": evil, "duration": 1, "framing": evil, "camera": evil, "transition": evil, "description": evil, "voiceover": evil,
                                     "on_screen_text": evil, "image_prompt": evil, "image_prompt_full": evil, "video_prompt": evil, "video_prompt_full": evil, "lock": evil,
                                     "refs": [{"path": evil, "url": '/x" onerror="y'}], "keyframe_url": None}]},
            },
        }
        script = (
            "import { researchHtml } from %s;\n"
            "const html = researchHtml(JSON.parse(process.argv[1]));\n"
            "process.stdout.write(JSON.stringify(html));\n"
        ) % json.dumps((Path(__file__).resolve().parents[1] / "vforge/studio/static/js/research.js").as_uri())
        out = subprocess.run(["node", "--input-type=module", "-e", script, json.dumps(payload)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(0, out.returncode, out.stderr[-800:])
        html = json.loads(out.stdout)
        self.assertGreater(len(html), 1000)
        for needle in ("<img src=x", "<script>", 'href="javascript:'):
            self.assertTrue(needle not in html, f"unescaped agent text reached the page: {needle}")
        class Scan(HTMLParser):
            def __init__(self) -> None:
                super().__init__()
                self.bad: list = []

            def handle_starttag(self, tag, attrs):
                self.bad += [(tag, k) for k, _ in attrs if k.startswith("on")] + ([(tag, "script")] if tag == "script" else [])

        scan = Scan()
        scan.feed(html)
        self.assertEqual([], scan.bad)  # no event-handler attribute and no <script> tag was created from agent text
        self.assertIn("&lt;script&gt;", html)
        self.assertIn('href="https://safe.example/x"', html)  # real http(s) links still work


class UiWiringTests(unittest.TestCase):
    STATIC = Path(__file__).resolve().parents[1] / "vforge" / "studio" / "static"

    def test_research_tab_panel_and_accordion_are_wired(self) -> None:
        html = (self.STATIC / "index.html").read_text(encoding="utf-8")
        for needle in ('id="studioResearch"', 'id="studioMedia"', 'data-studio-tab="research"', 'data-studio-tab="media"'):
            self.assertIn(needle, html)
        js = (self.STATIC / "js" / "studio.js").read_text(encoding="utf-8")
        for needle in ("/research", "renderResearch", "refreshResearchPanels", "toggleVideoResearch", "setStudioTab"):
            self.assertIn(needle, js)
        cards = (self.STATIC / "js" / "campaigns.js").read_text(encoding="utf-8")
        self.assertIn('data-action="toggle-research"', cards)
        self.assertIn("data-video-research", cards)
        css = (self.STATIC / "styles.css").read_text(encoding="utf-8")
        for needle in (".rp-step", ".rp-scene", ".rp-prompt", ".studio-tab", ".video-research"):
            self.assertIn(needle, css)


if __name__ == "__main__":
    unittest.main()
