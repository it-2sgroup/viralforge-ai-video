"""Deep-research commands: `research-plan`, `source add|list|fetch`, `research-check`.

They turn "research the content thoroughly" into something the agent can follow and the code can measure:
  research-plan   choose a depth level and get the waves of searches (market, viral teardowns, customer voice, trends, ideas)
  source add      write one structured entry (hook, structure, why viral, metrics, customer quotes) to the evidence ledger
  research-check  count what exists against the depth thresholds; lists exactly what is still missing (the gate for plan-validate)
Everything the agent records shows up live in the Web Studio (activity feed + the Research tab).
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from vforge.cli import common as C
from vforge.core import research as research_core
from vforge.research import evidence, playbook


def _project(args: argparse.Namespace) -> tuple:
    slug = C.normalize_slug(args.slug)
    if not slug:
        raise C.InputError(f"Tên dự án không hợp lệ: `{args.slug}` (chỉ dùng chữ, số, '-' và '_').")
    pid = C.register_video(slug)
    return slug, C.get_project_dir(slug), pid


def _log(pid: int, step: str, message: str, status: str = "") -> None:
    conn = C.get_db()
    try:
        research_core.log_event(conn, pid, step, message, status)
        conn.commit()
    finally:
        conn.close()


def started_at(pid: int, pdir: Path) -> float:
    """When the research began: the plan's creation time, else the first thing reported for this video."""
    plan = evidence.load_plan(pdir)
    if plan and plan.get("created_ts"):
        return float(plan["created_ts"])
    conn = C.get_db()
    try:
        row = conn.execute("SELECT MIN(created_at) FROM research_events WHERE project_id = ?", (pid,)).fetchone()
    finally:
        conn.close()
    return float(row[0]) if row and row[0] else time.time()


def cmd_research_plan(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug, pdir, pid = _project(args)
    manifest = C.read_json(pdir / "project.json")
    brief_path = pdir / "01_research" / "brief.json"
    brief = {}
    if brief_path.is_file() and research_core.brief_state(brief_path) == "written":  # the seeded template is placeholder text: never use it
        try:
            brief = C.read_json(brief_path)
        except C.InputError:
            brief = {}
    idea = (args.idea or brief.get("product_name_vi") or manifest.get("product_or_topic") or manifest.get("title") or slug).strip()
    profile = C.expand_idea(idea)
    from vforge.research import keywords

    matched = any(term in idea.lower() for entry in keywords.load_niche_knowledge_base().values() for term in entry["match_terms"])
    # generic fallback pains / names are template text, not knowledge: use them only when a niche file really matched the idea
    brief_pains = [str(x) for x in (brief.get("pain_points") or []) if str(x).strip()] if isinstance(brief, dict) else []
    plan = playbook.build_plan(
        args.depth, product_vi=profile.product_name_vi if matched else idea, product_en=profile.product_name_en if matched else idea,
        product_zh=profile.product_name_zh if matched else "", category=profile.category if matched else str(brief.get("category") or ""),
        pains=brief_pains or (profile.pain_points if matched else []), usps=profile.usps if matched else list(brief.get("usps") or []),
        profile_queries={"tiktok_vi": profile.tiktok_vi_queries, "douyin_zh": profile.douyin_zh_queries, "global_en": profile.global_en_queries,
                         "hashtags_vi": profile.hashtags_vi, "web": [f"{idea} {w}" for w in ("review", "so sánh", "kinh nghiệm")]},
    )
    plan["niche_matched"] = matched
    path = pdir / "01_research" / "research_plan.json"
    previous = evidence.load_plan(pdir) or {}
    plan["idea"] = idea
    plan["created_ts"] = previous.get("created_ts") or time.time()
    plan["created_at"] = previous.get("created_at") or time.strftime("%Y-%m-%dT%H:%M:%S%z")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    th = plan["thresholds"]
    C.safe_report_step(slug, "strategy", "done", f"Đã lập kế hoạch nghiên cứu mức {plan['depth']}: {len(plan['waves'])} đợt, tối thiểu {int(th['sources'])} nguồn trên {int(th['platforms'])} nền tảng, {int(th['concepts'])} ý tưởng ứng viên.")
    C.emit_output(
        {
            "ok": True,
            "command": "research-plan",
            "summary": f"Đã lập kế hoạch nghiên cứu mức `{plan['depth']}` cho `{slug}` ({len(plan['waves'])} đợt) → `01_research/research_plan.json`.",
            "waves": [{"id": w["id"], "title": w["title"], "searches": len(w["queries"]), "deliverable": w["deliverable"]} for w in plan["waves"]],
            "thresholds": th,
            "next_step": f"Làm lần lượt từng đợt trong research_plan.json (xem `queries`), ghi mỗi nguồn bằng `vf source add {slug} ...`, rồi chạy `vf research-check {slug} --strict` đến khi đạt.",
        },
        as_json=args.json,
    )
    return 0


def _source_entry(args: argparse.Namespace) -> dict:
    raw = {
        "kind": args.kind, "platform": args.platform, "urls": [args.url] if args.url else [], "title": args.title, "author": args.author, "lang": args.lang,
        "views": args.views, "likes": args.likes, "comments": args.comments, "shares": args.shares, "hook": args.hook, "structure": args.structure,
        "emotion": args.emotion, "why_viral": args.why_viral, "takeaway": args.takeaway, "note": args.note, "quotes": args.quote or [], "relevance": args.relevance,
    }
    if args.fetch:
        if not args.url:
            raise C.InputError("`--fetch` cần `--url`.")
        try:
            meta = evidence.fetch_metadata(args.url)
        except Exception as exc:
            raise C.InputError(f"Không đọc được thông tin từ link ({exc}). Ghi tay bằng các cờ --title/--views... hoặc bỏ `--fetch`.") from exc
        for k, v in (("title", "title"), ("author", "author"), ("views", "views"), ("likes", "likes"), ("comments", "comments"), ("shares", "shares")):
            if raw.get(k) in (None, "", 0) and meta.get(v) not in (None, ""):
                raw[k] = meta[v]
        if args.with_comments and meta.get("top_comments"):
            raw["quotes"] = list(raw["quotes"]) + meta["top_comments"][: args.with_comments]
        if not raw["note"] and meta.get("description"):
            raw["note"] = str(meta["description"])[:300]
    return raw


def cmd_source(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug, pdir, pid = _project(args)
    if args.src_cmd == "list":
        rows = evidence.read_source_lines(pdir)
        items = [{"n": i, "kind": e.get("kind", ""), "platform": evidence.platform_of(e), "title": e.get("title") or e.get("author") or "", "url": (e.get("urls") or [e.get("url", "")] or [""])[0],
                  "teardown": bool(e.get("hook") and (e.get("structure") or e.get("why_viral"))), "quotes": len(e.get("quotes") or [])} for i, e in enumerate(rows, 1)]
        C.emit_output({"ok": True, "command": "source", "summary": f"{len(items)} nguồn trong sổ chứng cứ của `{slug}`.", "sources": items}, as_json=args.json)
        return 0
    if not (args.url or args.title or args.note or args.quote):
        raise C.InputError("Cần ít nhất một trong `--url`, `--title`, `--note` hoặc `--quote`.")
    entry, dup, total = evidence.append_source(pdir, _source_entry(args))
    label = entry["title"] or entry["author"] or (entry["urls"][0] if entry["urls"] else entry["note"][:60])
    if dup:
        C.emit_output({"ok": True, "command": "source", "summary": f"Link đã có trong sổ chứng cứ, không ghi trùng: {label}", "duplicate": True, "total_sources": total}, as_json=args.json)
        return 0
    detail = []
    if entry["hook"]:
        detail.append(f"hook: {entry['hook'][:80]}")
    if entry["metrics"].get("views"):
        detail.append(f"{entry['metrics']['views']:,} lượt xem")
    if entry["quotes"]:
        detail.append(f"{len(entry['quotes'])} câu khách hàng")
    C.safe_report_step(slug, "sources", "running", f"Đã ghi nguồn #{total} [{entry['kind']}/{entry['platform'] or '?'}]: {label}" + (f" ({'; '.join(detail)})" if detail else ""))
    C.emit_output(
        {"ok": True, "command": "source", "summary": f"Đã ghi nguồn #{total}: {label}", "entry": entry, "total_sources": total,
         "hint": "Chưa đủ chi tiết để tính là giải phẫu: thêm --hook và --structure hoặc --why-viral." if entry["kind"] == "viral" and not (entry["hook"] and (entry["structure"] or entry["why_viral"])) else ""},
        as_json=args.json,
    )
    return 0


def cmd_research_check(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug, pdir, pid = _project(args)
    report = evidence.analyze(pdir, depth=args.depth, started_at=started_at(pid, pdir))
    report["generated_ts"] = time.time()
    out = pdir / "01_research" / "research_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    missing = [f"{c['label'].split(' (')[0]} {c['have']}/{c['need']:g}" for c in report["criteria"] if not c["ok"]]
    verdict = "ĐẠT" if report["passed"] else "chưa đạt"
    _log(pid, "strategy", f"Kiểm tra độ sâu mức {report['depth']}: {report['score']}/100 — {verdict}." + (f" Còn thiếu: {'; '.join(missing[:4])}{'…' if len(missing) > 4 else ''}" if missing else ""), "done" if report["passed"] else "running")
    ok = report["passed"] or not args.strict
    C.emit_output(
        {
            "ok": ok,
            "command": "research-check",
            "summary": f"Độ sâu nghiên cứu mức `{report['depth']}`: {report['score']}/100 — {verdict}." + ("" if report["passed"] else f" Còn {len(report['next_actions'])} việc."),
            "passed": report["passed"],
            "score": report["score"],
            "missing": [{"criterion": c["key"], "have": c["have"], "need": c["need"]} for c in report["criteria"] if not c["ok"]],
            "next_actions": report["next_actions"],
            "elapsed_minutes": report["elapsed_minutes"],
            "recommended_minutes": report["min_minutes"],
            "time_note": "" if report["time_ok"] else f"Mới nghiên cứu {report['elapsed_minutes']} phút, mức {report['depth']} khuyến nghị tối thiểu {report['min_minutes']:g} phút (chỉ để tham khảo; điều kiện chặn là các con số ở trên).",
        },
        as_json=args.json,
    )
    return 0 if ok else 1
