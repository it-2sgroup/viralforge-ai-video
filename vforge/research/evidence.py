"""Evidence ledger and depth measurement of a video's research (`projects/<slug>/01_research/`).

* `sources.jsonl`  one JSON per line: every video / review / comment / competitor the agent examined (see `normalize_source`)
* `insights.json`  audience and market analysis (pains with evidence, desires, objections, customer phrases, competitors, whitespace)
* `concepts.json`  candidate ideas with hook pattern, twist and scores; which one was selected and why the others were not
* `research_plan.json` made by `vf research-plan` (depth level + waves of searches)

`analyze()` counts what exists against the depth thresholds of `playbook.DEPTHS` and returns a report: criteria with
have/need, a 0-100 score, whether the gate passes and prioritised next actions. Pure reads: it never writes.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from vforge.research import playbook

SCORE_KEYS = tuple(playbook.CONCEPT_SCORES)
PLATFORM_ALIASES = {
    "tiktok": "tiktok", "tiktok vn": "tiktok", "tiktok việt nam": "tiktok", "tiktok global": "tiktok", "douyin": "douyin", "抖音": "douyin",
    "youtube": "youtube", "youtube shorts": "youtube", "shorts": "youtube", "facebook": "facebook", "facebook reels": "facebook", "fb": "facebook",
    "reels": "instagram", "instagram": "instagram", "xiaohongshu": "xiaohongshu", "小红书": "xiaohongshu", "shopee": "shopee", "lazada": "lazada",
    "reddit": "reddit", "google": "google", "web": "google",
}
HOST_PLATFORM = {"tiktok.com": "tiktok", "douyin.com": "douyin", "youtube.com": "youtube", "youtu.be": "youtube", "facebook.com": "facebook", "fb.watch": "facebook",
                 "instagram.com": "instagram", "xiaohongshu.com": "xiaohongshu", "shopee.vn": "shopee", "lazada.vn": "lazada", "reddit.com": "reddit"}


# --- sources ------------------------------------------------------------------------------------------------------
def canonical_url(url: str) -> str:
    u = (url or "").strip()
    if not u:
        return ""
    p = urlparse(u if "://" in u else "https://" + u)
    host = p.netloc.lower().removeprefix("www.").removeprefix("m.")
    return f"{host}{p.path.rstrip('/')}" + (f"?{p.query}" if "youtube.com" in host and p.query else "")


def platform_of(entry: dict) -> str:
    raw = str(entry.get("platform") or "").strip().lower()
    if raw in PLATFORM_ALIASES:
        return PLATFORM_ALIASES[raw]
    for u in entry.get("urls") or []:
        host = urlparse(u if "://" in str(u) else "https://" + str(u)).netloc.lower().removeprefix("www.").removeprefix("m.")
        for h, name in HOST_PLATFORM.items():
            if host == h or host.endswith("." + h):
                return name
    return raw


def _int(v: Any) -> int:
    try:
        return max(0, int(float(v)))
    except (TypeError, ValueError):
        return 0


def normalize_source(raw: dict) -> dict:
    """A source entry with every field of the ledger present (missing ones empty), safe to append and to read back."""
    urls = raw.get("urls") if isinstance(raw.get("urls"), list) else ([raw["url"]] if raw.get("url") else [])
    metrics = raw.get("metrics") if isinstance(raw.get("metrics"), dict) else {}
    for k in ("views", "likes", "comments", "shares"):
        if raw.get(k) not in (None, ""):
            metrics[k] = _int(raw[k])
    kind = str(raw.get("kind") or "viral").lower()
    quotes = [str(q).strip() for q in (raw.get("quotes") or []) if str(q).strip()]
    out = {
        "added_at": raw.get("added_at") or time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "kind": kind if kind in playbook.SOURCE_KINDS else "viral",
        "platform": str(raw.get("platform") or "").strip(),
        "urls": [str(u).strip() for u in urls if str(u).strip()],
        "title": str(raw.get("title") or "").strip(),
        "author": str(raw.get("author") or "").strip(),
        "lang": str(raw.get("lang") or "").strip(),
        "metrics": {k: v for k, v in metrics.items() if v},
        "hook": str(raw.get("hook") or "").strip(),
        "structure": str(raw.get("structure") or "").strip(),
        "emotion": str(raw.get("emotion") or "").strip(),
        "why_viral": str(raw.get("why_viral") or "").strip(),
        "takeaway": str(raw.get("takeaway") or "").strip(),
        "note": str(raw.get("note") or "").strip(),
        "quotes": quotes,
        "relevance": min(5, max(0, _int(raw.get("relevance")))),
    }
    if not out["platform"]:
        out["platform"] = platform_of(out)
    return out


def read_source_lines(pdir: Path) -> List[dict]:
    """Every parsable object of sources.jsonl (older / hand-written entries included, unchanged)."""
    path = Path(pdir) / "01_research" / "sources.jsonl"
    out: List[dict] = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except Exception:
                continue
            if isinstance(e, dict):
                out.append(e)
    return out


def append_source(pdir: Path, raw: dict) -> Tuple[dict, bool, int]:
    """Append to the ledger. Returns (entry, was_duplicate, total_after). A URL already in the ledger is not added twice."""
    entry = normalize_source(raw)
    existing = read_source_lines(pdir)
    # the same page is a different piece of evidence as a video and as its comments: the key includes the kind
    keys = {f"{canonical_url(u)}|{e.get('kind') or 'viral'}" for e in existing for u in (e.get("urls") or ([e["url"]] if e.get("url") else []))}
    dup = any(f"{canonical_url(u)}|{entry['kind']}" in keys for u in entry["urls"])
    if not dup:
        path = Path(pdir) / "01_research" / "sources.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry, dup, len(existing) + (0 if dup else 1)


def fetch_metadata(url: str) -> dict:
    """Public metadata of a video page (title, author, counts, description, hashtags, top comments). Reads the page only:
    NO video file is downloaded. TikTok goes through the same TikWM API `research-add` uses, everything else through yt-dlp."""
    if "tiktok.com" in url.lower():
        from vforge.research import tiktok as dt

        res = dt.fetch_single_video(url)
        d = (res or {}).get("data") or {}
        if (res or {}).get("code") != 0 or not d:
            raise RuntimeError("TikWM không trả dữ liệu cho link này.")
        return {
            "title": d.get("title") or "", "author": (d.get("author") or {}).get("nickname") or (d.get("author") or {}).get("unique_id") or "",
            "views": d.get("play_count"), "likes": d.get("digg_count"), "comments": d.get("comment_count"), "shares": d.get("share_count"),
            "duration": d.get("duration"), "description": d.get("title") or "", "hashtags": re.findall(r"#\w+", d.get("title") or ""), "top_comments": [],
        }
    try:
        import yt_dlp
    except ImportError as exc:
        raise RuntimeError("Chưa cài yt-dlp trong môi trường Python.") from exc
    opts = {"skip_download": True, "quiet": True, "no_warnings": True, "getcomments": True, "extractor_args": {"youtube": {"max_comments": ["15", "0", "0", "0"], "comment_sort": ["top"]}}}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    comments = [str(c.get("text") or "").strip() for c in (info.get("comments") or []) if c.get("text")]
    return {
        "title": info.get("title") or "", "author": info.get("uploader") or info.get("channel") or "", "views": info.get("view_count"),
        "likes": info.get("like_count"), "comments": info.get("comment_count"), "shares": None, "duration": info.get("duration"),
        "description": (info.get("description") or "")[:1500], "hashtags": info.get("tags") or [], "top_comments": comments[:15],
    }


# --- insights / concepts --------------------------------------------------------------------------------------------
def _read_json(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    if not path.is_file():
        return None, None
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace")), None
    except Exception as exc:
        return None, f"File không phải JSON hợp lệ: {exc}"


def _text(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("text") or item.get("name") or item.get("phrase") or "").strip()
    return str(item or "").strip()


def _has_evidence(item: Any) -> bool:
    return isinstance(item, dict) and bool([e for e in (item.get("evidence") or []) if str(e).strip()] or str(item.get("quote") or "").strip())


def read_insights(pdir: Path) -> dict:
    data, error = _read_json(Path(pdir) / "01_research" / "insights.json")
    d = data if isinstance(data, dict) else {}
    aud = d.get("audience") if isinstance(d.get("audience"), dict) else {}
    mkt = d.get("market") if isinstance(d.get("market"), dict) else {}

    def items(src: dict, key: str) -> List[Any]:
        v = src.get(key)
        return [x for x in v if _text(x)] if isinstance(v, list) else []

    return {
        "error": error, "exists": isinstance(data, dict),
        "segments": items(aud, "segments"), "pains": items(aud, "pains"), "desires": items(aud, "desires"), "objections": items(aud, "objections"),
        "phrases": items(aud, "phrases"), "competitors": items(mkt, "competitors"), "saturated_angles": items(mkt, "saturated_angles"), "whitespace": items(mkt, "whitespace"),
    }


def concept_total(c: dict) -> float:
    vals = [float(v) for k, v in (c.get("scores") or {}).items() if k in SCORE_KEYS and isinstance(v, (int, float))]
    return round(sum(vals) / len(vals), 2) if vals else 0.0


def read_concepts(pdir: Path) -> dict:
    data, error = _read_json(Path(pdir) / "01_research" / "concepts.json")
    d = data if isinstance(data, dict) else {}
    cands = []
    for i, c in enumerate(d.get("candidates") if isinstance(d.get("candidates"), list) else [], 1):
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id") or f"c{i}")
        cands.append({
            "id": cid, "name": str(c.get("name") or ""), "hook": str(c.get("hook") or ""), "hook_pattern": str(c.get("hook_pattern") or ""),
            "big_idea": str(c.get("big_idea") or ""), "twist": str(c.get("twist") or ""), "technique": str(c.get("technique") or ""),
            "evidence": [str(e) for e in (c.get("evidence") or []) if str(e).strip()],
            "scores": {k: c["scores"][k] for k in SCORE_KEYS if isinstance(c.get("scores"), dict) and isinstance(c["scores"].get(k), (int, float))},
            "verdict": str(c.get("verdict") or "").lower(), "reason": str(c.get("reason") or ""), "risks": str(c.get("risks") or ""),
        })
        cands[-1]["total"] = concept_total(c)
    return {"error": error, "exists": isinstance(data, dict), "candidates": cands, "selected": str(d.get("selected") or ""), "rationale": str(d.get("rationale") or "")}


# --- depth report -----------------------------------------------------------------------------------------------------
def load_plan(pdir: Path) -> Optional[dict]:
    data, _ = _read_json(Path(pdir) / "01_research" / "research_plan.json")
    return data if isinstance(data, dict) else None


def counts(pdir: Path) -> Dict[str, Any]:
    sources = read_source_lines(pdir)
    n_urls, platforms, teardowns, audience = set(), set(), 0, 0
    for e in sources:
        urls = e.get("urls") or ([e["url"]] if e.get("url") else [])
        for u in urls:
            n_urls.add(f"{canonical_url(str(u))}|{e.get('kind') or 'viral'}")
        if not urls and (e.get("title") or e.get("note")):
            n_urls.add(f"{e.get('title')}|{e.get('note')}")
        p = platform_of(e)
        if p:
            platforms.add(p)
        if str(e.get("hook") or "").strip() and (str(e.get("structure") or "").strip() or str(e.get("why_viral") or "").strip()):
            teardowns += 1
        if str(e.get("kind") or "").lower() in playbook.AUDIENCE_KINDS or e.get("quotes"):
            audience += 1
    ins, con = read_insights(pdir), read_concepts(pdir)
    cands = con["candidates"]
    sel = next((c for c in cands if c["id"] == con["selected"]), None)
    return {
        "sources": len([u for u in n_urls if u]), "platforms": len(platforms), "teardowns": teardowns, "audience_evidence": audience,
        "pains": len([p for p in ins["pains"] if _has_evidence(p)]), "desires": len(ins["desires"]), "objections": len(ins["objections"]),
        "phrases": len(ins["phrases"]), "competitors": len(ins["competitors"]), "whitespace": len(ins["whitespace"]),
        "hook_patterns": len({c["hook_pattern"] for c in cands if c["hook_pattern"]}), "concepts": len([c for c in cands if c["scores"]]),
        "rejected": len([c for c in cands if c["verdict"] == "rejected" and c["reason"].strip()]),
        "selected_score": sel["total"] if sel else 0.0,
        "selected_novelty": float(sel["scores"].get("novelty", 0)) if sel else 0.0,
        "selected_ok_fields": bool(sel and sel["twist"].strip() and sel["evidence"] and sel["hook"].strip()),
        "selected_found": bool(sel),
    }


_ACTIONS = {
    "sources": "Khảo sát thêm {n} nguồn khác nhau (video viral, đối thủ, review); ghi từng nguồn bằng `vf source add`.",
    "platforms": "Mở rộng sang {n} nền tảng nữa (Douyin, YouTube Shorts, Facebook Reels, Xiaohongshu, Shopee); dùng truy vấn trong research_plan.json.",
    "teardowns": "Giải phẫu thêm {n} video: xem kỹ rồi ghi `--hook`, `--structure`, `--why-viral` cho mỗi video.",
    "audience_evidence": "Thu thêm {n} nguồn giọng khách hàng thật (bình luận dưới video viral, review Shopee 1-3 sao và 5 sao, diễn đàn); ghi `--kind comment --quote \"...\"`.",
    "pains": "Viết thêm {n} nỗi đau trong insights.json, mỗi nỗi đau phải có `evidence` (link nguồn) hoặc `quote` nguyên văn.",
    "desires": "Ghi thêm {n} mong muốn của khách hàng trong insights.json (audience.desires).",
    "objections": "Ghi thêm {n} lý do khách chưa mua trong insights.json (audience.objections) và cách video sẽ hóa giải.",
    "phrases": "Thu thêm {n} câu khách dùng nguyên văn vào audience.phrases (lấy từ bình luận và review thật).",
    "competitors": "Phân tích thêm {n} đối thủ / sản phẩm thay thế (market.competitors: name, angle, weakness).",
    "whitespace": "Tìm thêm {n} khoảng trống chưa ai khai thác (market.whitespace) từ những gì mọi người đang lặp lại (market.saturated_angles).",
    "hook_patterns": "Nghĩ thêm ý tưởng dùng {n} kiểu hook khác (xem hook_patterns trong research_plan.json) để không bị bó trong một lối.",
    "concepts": "Nghĩ và chấm điểm thêm {n} ý tưởng ứng viên (concepts.json), áp dụng kỹ thuật sáng tạo trong research_plan.json.",
    "rejected": "Loại thêm {n} ý tưởng và ghi `reason` cho từng ý (verdict: rejected).",
    "selected_score": "Ý tưởng được chọn chưa đủ điểm: cải tiến ý (tăng độ mới, sức kéo, chứng minh sản phẩm) hoặc chọn ý khác.",
    "selected_novelty": "Ý tưởng được chọn chưa đủ mới: áp dụng một kỹ thuật như Đảo ngược hoặc Ghép hai thế giới để tạo điểm đột biến thật sự.",
}


def analyze(pdir: Path, depth: Optional[str] = None, started_at: Optional[float] = None, now: Optional[float] = None) -> dict:
    """Depth report of a video's research against `depth` (default: the one in research_plan.json, else `standard`)."""
    plan = load_plan(pdir)
    level = depth or (plan or {}).get("depth") or playbook.DEFAULT_DEPTH
    th = playbook.depth_thresholds(level)
    c = counts(pdir)
    criteria: List[dict] = []
    for key, (group, label) in playbook.CRITERIA.items():
        need, have = th[key], c[key]
        ok = have >= need
        criteria.append({"key": key, "group": group, "label": label, "have": have, "need": need, "ok": ok})
    sel_missing = []
    if not c["selected_found"]:
        sel_missing.append("Chưa chọn ý tưởng: điền `selected` trong concepts.json trùng `id` của một ý ứng viên.")
    elif not c["selected_ok_fields"]:
        sel_missing.append("Ý tưởng được chọn thiếu `hook`, `twist` (điểm đột biến) hoặc `evidence` (nguồn dẫn chứng).")
    passed = all(x["ok"] for x in criteria) and not sel_missing
    ratio = [min(1.0, (x["have"] / x["need"]) if x["need"] else 1.0) for x in criteria]
    score = int(round(100 * sum(ratio) / len(ratio)))
    gaps = [x for x in criteria if not x["ok"]]
    next_actions = [_ACTIONS[x["key"]].format(n=max(1, int(round(x["need"] - x["have"])))) for x in gaps] + sel_missing
    now = now or time.time()
    elapsed = round((now - started_at) / 60.0, 1) if started_at else None
    return {
        "depth": level, "has_plan": plan is not None, "score": score, "passed": passed, "criteria": criteria,
        "gaps": [x["key"] for x in gaps], "next_actions": next_actions, "counts": c,
        "elapsed_minutes": elapsed, "min_minutes": th["min_minutes"], "time_ok": elapsed is None or elapsed >= th["min_minutes"],
    }
