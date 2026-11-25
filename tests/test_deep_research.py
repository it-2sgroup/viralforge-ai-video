"""Deep research: depth levels, query plan, evidence ledger, depth gate (`research-check`, `plan-validate`), the Web Studio
content for strategy / insights / concepts, and the new panel blocks."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from unittest import mock

import vforge.core.database as db
import vforge.studio.server as srv
from vforge.research import evidence, playbook
from tests.parity import fixtures as fx
from tests.parity import harness as H

ADMIN = {"id": 1, "role": "admin", "display_name": "Admin"}
STATIC = Path(__file__).resolve().parents[1] / "vforge" / "studio" / "static"


def vf(*argv: str) -> tuple:
    code, out = H.run_vf(*argv, "--json")
    return code, H.extract_json(out)


def new_video(sb, slug: str = "v1") -> int:
    code, res = vf("new", slug, "--title", slug.upper(), "--product", "cà phê ủ lạnh")
    assert code == 0, res
    return int(res["db_project_id"])


def write_sources(pdir: Path, n_viral: int = 8, platforms=("tiktok", "douyin", "youtube"), audience: int = 5) -> None:
    lines = []
    for i in range(n_viral):
        p = platforms[i % len(platforms)]
        lines.append({"kind": "viral", "platform": p, "urls": [f"https://{p}.example/v/{i}"], "title": f"Viral {i}", "hook": f"Hook {i}", "structure": "kết quả → demo", "why_viral": "ASMR", "views": 1000 + i})
    for i in range(audience):
        lines.append({"kind": "comment", "platform": "tiktok", "urls": [f"https://tiktok.example/c/{i}"], "title": f"Bình luận {i}", "quotes": [f"câu khách {i}"]})
    (pdir / "01_research" / "sources.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")


def good_insights() -> dict:
    return {
        "audience": {
            "pains": [{"text": f"Nỗi đau {i}", "intensity": 4, "evidence": [f"sources#{i}"]} for i in range(5)] + [{"text": "Nỗi đau không bằng chứng"}],
            "desires": ["a", "b", "c"], "objections": [{"text": "x", "answer_idea": "y"}, "z"], "phrases": [f"phrase {i}" for i in range(6)],
        },
        "market": {"competitors": [{"name": f"Hãng {i}", "angle": "a", "weakness": "w"} for i in range(3)], "saturated_angles": ["rót qua đá"], "whitespace": ["góc 1", "góc 2"]},
    }


def good_concepts(novelty: int = 5, score: int = 5) -> dict:
    pats = ["contrarian", "pain-callout", "result-first", "story", "challenge", "myth-bust"]
    cands = []
    for i in range(6):
        cands.append({"id": f"c{i}", "name": f"Ý {i}", "hook": f"Hook ý {i}", "hook_pattern": pats[i % len(pats)], "twist": "khác biệt", "evidence": ["sources#1"],
                      "scores": {k: score for k in playbook.CONCEPT_SCORES} | {"novelty": novelty if i == 0 else 2},
                      "verdict": "selected" if i == 0 else ("rejected" if i < 4 else "backup"), "reason": "lý do" if i else "mới nhất"})
    return {"candidates": cands, "selected": "c0", "rationale": "c0 thắng vì mới nhất"}


def make_complete(sb, slug: str = "v1", novelty: int = 5) -> Path:
    pdir = sb.projects / slug
    write_sources(pdir)
    (pdir / "01_research" / "insights.json").write_text(json.dumps(good_insights(), ensure_ascii=False), encoding="utf-8")
    (pdir / "01_research" / "concepts.json").write_text(json.dumps(good_concepts(novelty), ensure_ascii=False), encoding="utf-8")
    return pdir


def write_plan(sb, slug: str = "v1") -> None:
    fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
    (sb.projects / slug / "02_plan" / "plan.json").write_text(json.dumps(fx.make_plan("reference/demo_ref.png")), encoding="utf-8")


class PlaybookTests(unittest.TestCase):
    def test_depth_levels_only_get_stricter_and_match_the_criteria(self) -> None:
        keys = set(playbook.CRITERIA)
        for level, th in playbook.DEPTHS.items():
            self.assertEqual(keys | {"min_minutes"}, set(th), level)
        for key in keys | {"min_minutes"}:
            q, s, d = (playbook.DEPTHS[x][key] for x in ("quick", "standard", "deep"))
            self.assertTrue(q <= s <= d and q < d, key)
        self.assertEqual(playbook.depth_thresholds("nonsense"), playbook.depth_thresholds(playbook.DEFAULT_DEPTH))

    def test_plan_has_five_waves_queries_techniques_and_the_thresholds(self) -> None:
        plan = playbook.build_plan("deep", "cà phê ủ lạnh", "cold brew", "冷萃咖啡", pains=["tim đập nhanh"], profile_queries={"tiktok_vi": ["cà phê ủ lạnh review"], "hashtags_vi": ["#caphe"]})
        self.assertEqual(["W1", "W2", "W3", "W4", "W5"], [w["id"] for w in plan["waves"]])
        for w in plan["waves"][:4]:
            self.assertTrue(w["queries"], w["id"])
        self.assertEqual([], plan["waves"][4]["queries"])  # ideation has no searches, only a deliverable
        self.assertIn("cà phê ủ lạnh review", plan["waves"][1]["queries"])
        self.assertTrue(any("tim đập nhanh" in q for q in plan["waves"][2]["queries"]))
        self.assertGreaterEqual(len(plan["techniques"]), 8)
        self.assertEqual(playbook.DEPTHS["deep"]["sources"], plan["thresholds"]["sources"])
        quick = playbook.build_plan("quick", "x")
        self.assertLess(len(quick["waves"][1]["queries"]), len(plan["waves"][1]["queries"]))  # deeper levels search more angles
        self.assertEqual("standard", playbook.build_plan("bogus", "x")["depth"])


class EvidenceTests(unittest.TestCase):
    def test_urls_are_deduplicated_and_platforms_recognised(self) -> None:
        self.assertEqual(evidence.canonical_url("https://www.tiktok.com/@a/video/1/"), evidence.canonical_url("http://tiktok.com/@a/video/1"))
        self.assertEqual("tiktok", evidence.platform_of({"urls": ["https://www.tiktok.com/@a/video/1"]}))
        self.assertEqual("douyin", evidence.platform_of({"platform": "抖音"}))
        self.assertEqual("youtube", evidence.platform_of({"platform": "YouTube Shorts"}))
        e = evidence.normalize_source({"url": "https://youtu.be/x", "views": "1,200"[:1], "kind": "bogus", "quote": None, "quotes": ["a", " "], "relevance": 9})
        self.assertEqual(("viral", "youtube", ["a"], 5), (e["kind"], e["platform"], e["quotes"], e["relevance"]))

    def test_counts_need_real_teardowns_audience_and_evidenced_pains(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            pdir = make_complete(sb)
            c = evidence.counts(pdir)
            self.assertEqual((13, 3, 8, 5), (c["sources"], c["platforms"], c["teardowns"], c["audience_evidence"]))
            self.assertEqual(5, c["pains"])  # the pain without evidence is not counted
            self.assertEqual((3, 2, 6), (c["desires"], c["objections"], c["phrases"]))
            self.assertEqual((6, 6, 3), (c["concepts"], c["hook_patterns"], c["rejected"]))
            self.assertEqual(5.0, c["selected_score"])
            self.assertTrue(c["selected_ok_fields"])

    def test_report_passes_when_everything_is_there_and_lists_actions_when_not(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            pdir = make_complete(sb)
            rep = evidence.analyze(pdir, depth="standard", started_at=0, now=60 * 60)
            self.assertEqual((True, 100, True), (rep["passed"], rep["score"], rep["time_ok"]))
            self.assertEqual([], rep["next_actions"])
            deep = evidence.analyze(pdir, depth="deep")
            self.assertFalse(deep["passed"])  # 13 sources < 20, 3 platforms < 4 ...
            self.assertIn("sources", deep["gaps"])
            self.assertTrue(any("Khảo sát thêm 7 nguồn" in a for a in deep["next_actions"]))
            self.assertLess(deep["score"], 100)

    def test_a_mediocre_selected_idea_blocks_the_gate(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            pdir = make_complete(sb, novelty=2)  # selected idea is not novel
            rep = evidence.analyze(pdir, depth="standard")
            self.assertFalse(rep["passed"])
            self.assertIn("selected_novelty", rep["gaps"])
            self.assertTrue(any("Đảo ngược" in a for a in rep["next_actions"]))

    def test_selected_idea_must_exist_and_carry_hook_twist_and_evidence(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            pdir = make_complete(sb)
            data = json.loads((pdir / "01_research" / "concepts.json").read_text(encoding="utf-8"))
            data["selected"] = "nope"
            (pdir / "01_research" / "concepts.json").write_text(json.dumps(data), encoding="utf-8")
            rep = evidence.analyze(pdir, depth="standard")
            self.assertFalse(rep["passed"])
            self.assertTrue(any("Chưa chọn ý tưởng" in a for a in rep["next_actions"]))
            data["selected"] = "c0"
            data["candidates"][0]["twist"] = ""
            (pdir / "01_research" / "concepts.json").write_text(json.dumps(data), encoding="utf-8")
            self.assertTrue(any("twist" in a for a in evidence.analyze(pdir, depth="standard")["next_actions"]))

    def test_time_is_reported_but_never_blocks(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            pdir = make_complete(sb)
            rep = evidence.analyze(pdir, depth="standard", started_at=1000, now=1000 + 3 * 60)
            self.assertEqual((3.0, False, True), (rep["elapsed_minutes"], rep["time_ok"], rep["passed"]))

    def test_broken_files_do_not_crash_the_report(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            pdir = sb.projects / "v1"
            (pdir / "01_research" / "insights.json").write_text("{ nope", encoding="utf-8")
            (pdir / "01_research" / "concepts.json").write_text("[]", encoding="utf-8")
            (pdir / "01_research" / "sources.jsonl").write_text("not json\n{\"url\": \"https://a.example/1\"}\n", encoding="utf-8")
            rep = evidence.analyze(pdir)
            self.assertFalse(rep["passed"])
            self.assertEqual(1, rep["counts"]["sources"])


class CliTests(unittest.TestCase):
    def test_research_plan_writes_the_plan_reports_the_step_and_keeps_its_start_time(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            code, res = vf("research-plan", "v1", "--depth", "deep", "--idea", "cà phê ủ lạnh")
            self.assertEqual(0, code, res)
            plan = json.loads((sb.projects / "v1" / "01_research" / "research_plan.json").read_text(encoding="utf-8"))
            self.assertEqual(("deep", 20), (plan["depth"], plan["thresholds"]["sources"]))
            self.assertTrue(any("cà phê ủ lạnh" in q for q in plan["waves"][1]["queries"]))
            first_ts = plan["created_ts"]
            conn = db.get_db()
            self.assertEqual("done", conn.execute("SELECT status FROM research_steps WHERE project_id = ? AND step_key = 'strategy'", (pid,)).fetchone()[0])
            conn.close()
            vf("research-plan", "v1", "--depth", "standard", "--idea", "cà phê ủ lạnh")
            again = json.loads((sb.projects / "v1" / "01_research" / "research_plan.json").read_text(encoding="utf-8"))
            self.assertEqual(("standard", first_ts), (again["depth"], again["created_ts"]))

    def test_the_placeholder_brief_never_feeds_the_queries(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            vf("research-plan", "v1", "--idea", "sản phẩm lạ chưa có ngách")
            plan = json.loads((sb.projects / "v1" / "01_research" / "research_plan.json").read_text(encoding="utf-8"))
            text = json.dumps(plan["waves"], ensure_ascii=False)
            self.assertNotIn("Nỗi đau khách hàng #1", text)
            self.assertNotIn("Cách làm truyền thống", text)
            self.assertFalse(plan["niche_matched"])

    def test_source_add_records_fields_dedupes_and_reports_live(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            code, res = vf("source", "add", "v1", "--url", "https://www.tiktok.com/@a/video/1", "--hook", "Rót qua đá", "--structure", "kết quả → demo", "--views", "120000", "--relevance", "4", "--quote", "tay run luôn")
            self.assertEqual((0, 1), (code, res["total_sources"]))
            self.assertEqual(("tiktok", {"views": 120000}, ["tay run luôn"]), (res["entry"]["platform"], res["entry"]["metrics"], res["entry"]["quotes"]))
            self.assertEqual("", res["hint"])  # hook + structure: counted as a teardown
            code, res = vf("source", "add", "v1", "--url", "https://tiktok.com/@a/video/1/")
            self.assertTrue(res["duplicate"])
            code, res = vf("source", "add", "v1", "--url", "https://youtu.be/zz")
            self.assertIn("giải phẫu", res["hint"])  # a viral source without hook/structure is not a teardown yet
            code, res = vf("source", "list", "v1")
            self.assertEqual([True, False], [s["teardown"] for s in res["sources"]])
            feed = [e["message"] for e in srv.api_project_research(pid, user=ADMIN)["research"]["feed"]]
            self.assertTrue(any("Đã ghi nguồn #1" in m and "120,000 lượt xem" in m for m in feed))
            self.assertEqual(1, vf("source", "add", "v1")[0])  # nothing to record

    def test_source_add_fetch_fills_blanks_and_failures_are_clean_errors(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            meta = {"title": "Video thật", "author": "@bob", "views": 5000, "likes": 70, "comments": 3, "shares": None, "description": "mô tả", "top_comments": ["c1", "c2", "c3"]}
            with mock.patch.object(evidence, "fetch_metadata", return_value=meta):
                code, res = vf("source", "add", "v1", "--url", "https://youtu.be/abc", "--fetch", "--with-comments", "2", "--title", "Tiêu đề của tôi")
            self.assertEqual(0, code, res)
            e = res["entry"]
            self.assertEqual(("Tiêu đề của tôi", "@bob", {"views": 5000, "likes": 70, "comments": 3}, ["c1", "c2"]), (e["title"], e["author"], e["metrics"], e["quotes"]))
            with mock.patch.object(evidence, "fetch_metadata", side_effect=RuntimeError("offline")):
                code, res = vf("source", "add", "v1", "--url", "https://youtu.be/def", "--fetch")
            self.assertEqual(1, code)
            self.assertIn("offline", res["summary"])
            self.assertEqual(1, vf("source", "add", "v1", "--title", "x", "--fetch")[0])  # --fetch needs --url

    def test_research_check_strict_follows_the_gate_and_writes_a_report(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            vf("research-plan", "v1")
            code, res = vf("research-check", "v1", "--strict")
            self.assertEqual((1, False), (code, res["ok"]))
            self.assertTrue(res["next_actions"])
            self.assertEqual(0, vf("research-check", "v1")[0])  # not strict: informational
            make_complete(sb)
            code, res = vf("research-check", "v1", "--strict")
            self.assertEqual((0, True, 100), (code, res["passed"], res["score"]))
            report = json.loads((sb.projects / "v1" / "01_research" / "research_report.json").read_text(encoding="utf-8"))
            self.assertTrue(report["passed"])
            msgs = [e["message"] for e in srv.api_project_research(pid, user=ADMIN)["research"]["feed"]]
            self.assertTrue(any("Kiểm tra độ sâu mức standard: 100/100" in m for m in msgs))

    def test_plan_validate_blocks_on_shallow_research_but_only_when_a_research_plan_exists(self) -> None:
        with H.sandbox() as sb:
            new_video(sb)
            write_plan(sb)
            code, res = vf("plan-validate", "v1", "--no-sync-db")
            self.assertEqual(0, code, res)  # no research plan: only a warning
            self.assertTrue(any("research-plan" in w for w in res["warnings"]))
            vf("research-plan", "v1")
            code, res = vf("plan-validate", "v1", "--no-sync-db")
            self.assertEqual(1, code)
            self.assertTrue(any("chưa đủ sâu" in e for e in res["errors"]))
            self.assertEqual(0, vf("plan-validate", "v1", "--no-sync-db", "--skip-depth-check")[0])
            make_complete(sb)
            self.assertEqual(0, vf("plan-validate", "v1")[0])  # deep enough: validates and syncs


class StudioContentTests(unittest.TestCase):
    def test_the_api_returns_strategy_insights_concepts_and_rich_sources(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            vf("research-plan", "v1")
            make_complete(sb)
            c = srv.api_project_research(pid, user=ADMIN)["research"]["content"]
            st = c["strategy"]
            self.assertEqual(("standard", True, 100), (st["report"]["depth"], st["report"]["passed"], st["report"]["score"]))
            self.assertEqual(5, len(st["plan"]["waves"]))
            self.assertEqual(13, len(c["sources"]))
            s0 = c["sources"][0]
            self.assertEqual(("viral", True, "Hook 0"), (s0["kind"], s0["teardown"], s0["hook"]))
            self.assertEqual(["câu khách 0"], c["sources"][8]["quotes"])
            ins = c["insights"]
            self.assertEqual((6, 3, 2), (len(ins["pains"]), len(ins["competitors"]), len(ins["whitespace"])))
            self.assertEqual("Nỗi đau 0", ins["pains"][0]["text"])
            self.assertEqual(4, ins["pains"][0]["extra"]["intensity"])
            k = c["concepts"]
            self.assertEqual(("c0", 6), (k["selected"], len(k["candidates"])))
            self.assertEqual("c0", k["candidates"][0]["id"])  # the selected idea comes first
            self.assertEqual(playbook.CONCEPT_SCORES, k["score_labels"])

    def test_missing_files_give_none_and_broken_ones_an_error(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            c = srv.api_project_research(pid, user=ADMIN)["research"]["content"]
            self.assertEqual((None, None), (c["insights"], c["concepts"]))
            self.assertFalse(c["strategy"]["report"]["has_plan"])
            (sb.projects / "v1" / "01_research" / "insights.json").write_text("{ no", encoding="utf-8")
            self.assertIn("JSON", srv.api_project_research(pid, user=ADMIN)["research"]["content"]["insights"]["error"])

    def test_new_steps_are_inferred_from_the_files(self) -> None:
        with H.sandbox() as sb:
            pid = new_video(sb)
            steps = {s["key"]: s["status"] for s in srv.api_project_research(pid, user=ADMIN)["research"]["steps"]}
            self.assertEqual(("pending", "pending", "pending"), (steps["strategy"], steps["insights"], steps["concepts"]))
            vf("research-plan", "v1")
            make_complete(sb)
            steps = {s["key"]: (s["status"], s["inferred"]) for s in srv.api_project_research(pid, user=ADMIN)["research"]["steps"]}
            self.assertEqual(("done", True), steps["insights"])
            self.assertEqual(("done", True), steps["concepts"])


class PanelTests(unittest.TestCase):
    def test_new_blocks_and_styles_exist(self) -> None:
        js = (STATIC / "js" / "research.js").read_text(encoding="utf-8")
        for needle in ("strategyBlock", "insightsBlock", "conceptsBlock", "sourceCard", "rp-criteria", "Điểm đột biến"):
            self.assertIn(needle, js)
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        for needle in (".rp-meter", ".rp-criteria", ".rp-concept", ".rp-quote", ".rp-score"):
            self.assertIn(needle, css)
        for step in ("strategy", "insights", "concepts"):
            self.assertRegex(js, rf"{step}:\s*\"")  # STEP_BLOCK jumps to the matching block


class DocsAndSchemasTests(unittest.TestCase):
    def test_schemas_and_playbook_doc_are_consistent_with_the_code(self) -> None:
        root = Path(__file__).resolve().parents[1]
        for name in ("source", "insights", "concepts"):
            schema = json.loads((root / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))
            self.assertTrue(schema["$id"].endswith(f"{name}.schema.json"))
            self.assertEqual("object", schema["type"])
        concept = json.loads((root / "schemas" / "concepts.schema.json").read_text(encoding="utf-8"))
        item = concept["properties"]["candidates"]["items"]["properties"]
        self.assertEqual(set(playbook.HOOK_PATTERNS), set(item["hook_pattern"]["enum"]))
        self.assertEqual(set(playbook.CONCEPT_SCORES), set(item["scores"]["properties"]))
        doc = (root / "docs" / "RESEARCH.md").read_text(encoding="utf-8")
        for t in playbook.TECHNIQUES:
            self.assertIn(t["name"], doc, t["key"])
        for k in playbook.HOOK_PATTERNS:
            self.assertIn(k, doc)
        for level in ("quick", "standard", "deep"):
            self.assertIn(f"| {playbook.DEPTHS[level]['sources']:g} ", doc.split("Nguồn khác nhau")[1].split("\n")[0] + " ")
        agents = (root / "AGENTS.md").read_text(encoding="utf-8")
        for cmd in ("vf research-plan", "vf source add", "vf research-check"):
            self.assertIn(cmd, agents)


if __name__ == "__main__":
    unittest.main()
