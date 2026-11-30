"""Research playbook as DATA + pure functions: how deep is "deep enough", which searches to run, which creative
techniques to apply and how to score an idea. Used by `vf research-plan` (builds the plan), `vf research-check` (measures
depth against it) and the Web Studio (shows the criteria). No network, no files: everything is deterministic and testable (only the trend
queries use the current year).

Why thresholds and not "think harder": an agent that stops after three searches writes the average script. The depth levels
below turn "research enough" into countable things (sources per platform, teardowns, customer evidence, rejected ideas ...)
that `vf research-check` verifies before the plan may be written.
"""
from __future__ import annotations

import datetime
from typing import Dict, List, Optional

# --- depth levels ---------------------------------------------------------------------------------------------------
# Every number is a MINIMUM. `min_minutes` is informational (time is a weak proxy for quality; the counts block, time does not).
DEPTHS: Dict[str, Dict[str, float]] = {
    "quick": {
        "sources": 6, "platforms": 2, "teardowns": 3, "audience_evidence": 2, "pains": 3, "desires": 2, "objections": 1,
        "phrases": 3, "competitors": 2, "whitespace": 1, "hook_patterns": 2, "concepts": 3, "rejected": 1,
        "selected_score": 3.6, "selected_novelty": 3, "min_minutes": 10,
    },
    "standard": {
        "sources": 12, "platforms": 3, "teardowns": 6, "audience_evidence": 5, "pains": 5, "desires": 3, "objections": 2,
        "phrases": 6, "competitors": 3, "whitespace": 2, "hook_patterns": 3, "concepts": 5, "rejected": 2,
        "selected_score": 4.0, "selected_novelty": 4, "min_minutes": 25,
    },
    "deep": {
        "sources": 20, "platforms": 4, "teardowns": 10, "audience_evidence": 10, "pains": 7, "desires": 4, "objections": 3,
        "phrases": 10, "competitors": 5, "whitespace": 3, "hook_patterns": 4, "concepts": 7, "rejected": 3,
        "selected_score": 4.2, "selected_novelty": 4, "min_minutes": 45,
    },
}
DEFAULT_DEPTH = "standard"

# criterion key -> (group, label)
CRITERIA: Dict[str, tuple] = {
    "sources": ("Nguồn", "Số nguồn khác nhau đã ghi (video viral, đối thủ, review, bình luận, bài viết)"),
    "platforms": ("Nguồn", "Số nền tảng khác nhau (TikTok, Douyin, YouTube Shorts, Facebook, Shopee...)"),
    "teardowns": ("Nguồn", "Số video đã giải phẫu đủ hook + cấu trúc/lý do viral"),
    "audience_evidence": ("Khán giả và thị trường", "Bằng chứng giọng nói khách hàng thật (bình luận, review, diễn đàn, câu hỏi)"),
    "pains": ("Khán giả và thị trường", "Nỗi đau khách hàng, mỗi nỗi đau có bằng chứng dẫn nguồn"),
    "desires": ("Khán giả và thị trường", "Mong muốn / kết quả khách hàng thật sự muốn"),
    "objections": ("Khán giả và thị trường", "Lý do khách chưa mua (phản đối) cần được hóa giải trong video"),
    "phrases": ("Khán giả và thị trường", "Câu chữ khách hàng dùng nguyên văn (để viết hook và lời thoại)"),
    "competitors": ("Khán giả và thị trường", "Đối thủ / sản phẩm thay thế đã phân tích (góc tiếp cận, điểm yếu)"),
    "whitespace": ("Khán giả và thị trường", "Khoảng trống chưa ai khai thác (góc mới)"),
    "hook_patterns": ("Ý tưởng đột biến", "Số kiểu hook khác nhau trong các ý tưởng ứng viên"),
    "concepts": ("Ý tưởng đột biến", "Số ý tưởng ứng viên đã nghĩ ra và chấm điểm"),
    "rejected": ("Ý tưởng đột biến", "Số ý tưởng đã loại, kèm lý do (chứng tỏ có so sánh, không chọn ý đầu tiên)"),
    "selected_score": ("Ý tưởng đột biến", "Điểm trung bình của ý tưởng được chọn (thang 1-5)"),
    "selected_novelty": ("Ý tưởng đột biến", "Điểm độ mới của ý tưởng được chọn (phải cao: đây là phần đột biến)"),
}

HOOK_PATTERNS: Dict[str, str] = {
    "curiosity-gap": "Khoảng trống tò mò: hứa một điều bất ngờ nhưng chưa nói ngay",
    "contrarian": "Phản trực giác: nói ngược điều ai cũng tin",
    "pain-callout": "Gọi tên nỗi đau: người xem thấy mình trong 2 giây đầu",
    "result-first": "Kết quả trước: mở bằng khoảnh khắc thỏa mãn nhất",
    "pattern-interrupt": "Phá nhịp: hình ảnh hoặc âm thanh lạ làm người xem dừng tay lướt",
    "story": "Câu chuyện / tình huống đời thường dở dang",
    "social-proof": "Bằng chứng xã hội: con số, đám đông, lời người thật",
    "challenge": "Thử thách / thử nghiệm cực đoan",
    "myth-bust": "Bóc phốt hiểu lầm phổ biến",
    "before-after": "Trước và sau, tương phản rõ trong một khung hình",
}

TECHNIQUES: List[Dict[str, str]] = [
    {"key": "inversion", "name": "Đảo ngược", "how": "Liệt kê điều MỌI video cùng ngách đều làm, rồi làm điều ngược lại (ai cũng mở bằng kết quả đẹp nhất thì ta mở bằng khoảnh khắc thất bại hoặc khó chịu nhất)."},
    {"key": "extreme-test", "name": "Thử nghiệm cực đoan", "how": "Đẩy sản phẩm tới giới hạn vô lý nhưng vẫn kiểm chứng được (dùng sai cách, quá tải, quá lâu) rồi ghi lại kết quả."},
    {"key": "juxtaposition", "name": "Ghép hai thế giới", "how": "Đặt sản phẩm vào bối cảnh, thể loại hoặc nhân vật không ai nghĩ tới (phóng sự điều tra, phim kinh dị nhẹ, nấu ăn...)."},
    {"key": "reverse-reveal", "name": "Mở bằng cái kết", "how": "Mở bằng khoảnh khắc cuối cùng hoặc kết quả, rồi quay ngược lại cho thấy vì sao."},
    {"key": "myth-bust", "name": "Bóc phốt hiểu lầm", "how": "Chọn một niềm tin sai phổ biến của khách (lấy từ bình luận thật) và phá nó bằng hình ảnh."},
    {"key": "pov-character", "name": "Góc nhìn nhân vật bất ngờ", "how": "Kể qua mắt một nhân vật khác (đối thủ, đồ vật, người thân, 'chiếc ly cũ') thay vì người dùng."},
    {"key": "constraint", "name": "Ràng buộc khắt khe", "how": "Đặt giới hạn buộc phải sáng tạo: một tay, một cú máy, 10 giây, không lời, không cắt."},
    {"key": "sensory", "name": "Giác quan trước, lời sau", "how": "Dẫn bằng âm thanh/chất liệu thỏa mãn (ASMR, macro, chuyển động chậm) rồi mới giải thích."},
    {"key": "customer-voice", "name": "Nguyên văn khách hàng", "how": "Lấy chính câu phàn nàn hoặc khen của khách thật làm hook và lời thoại, không viết lại cho 'mượt'."},
    {"key": "scale-shift", "name": "Đổi tỉ lệ", "how": "Phóng cực lớn hoặc thu cực nhỏ để biến chi tiết bình thường thành cảnh gây choáng."},
]

CONCEPT_SCORES: Dict[str, str] = {
    "novelty": "Độ mới so với các video cùng ngách đã khảo sát (5 = chưa ai làm)",
    "emotional_pull": "Sức kéo cảm xúc (tò mò, thỏa mãn, đồng cảm, bất ngờ)",
    "hook_3s": "Sức giữ chân trong 3 giây đầu",
    "product_proof": "Sản phẩm tự chứng minh giá trị ngay trên hình",
    "feasibility_ai": "Khả năng làm bằng AI (Flow, khung dọc, nhiều cảnh với nhân vật đồng nhất)",
    "compliance": "An toàn với chính sách quảng cáo và TikTok Shop",
}

SOURCE_KINDS = ("viral", "competitor", "review", "comment", "forum", "trend", "article", "ad")
AUDIENCE_KINDS = {"review", "comment", "forum"}

ANGLE_SUFFIXES_VI = ["trước và sau", "thử nghiệm", "sự thật", "đừng mua nếu", "có tốt không", "so sánh", "mẹo dùng", "thất vọng", "review thật"]
PLATFORMS = [
    ("tiktok_vn", "TikTok Việt Nam", "vi"),
    ("douyin", "Douyin (抖音)", "zh"),
    ("youtube_shorts", "YouTube Shorts", "vi"),
    ("facebook_reels", "Facebook Reels", "vi"),
    ("xiaohongshu", "Xiaohongshu (小红书)", "zh"),
    ("shopee_lazada", "Shopee / Lazada (review)", "vi"),
    ("forums", "Diễn đàn và Reddit", "vi"),
    ("google_trends", "Google Trends và tìm kiếm web", "vi"),
]


def depth_thresholds(depth: Optional[str]) -> Dict[str, float]:
    return dict(DEPTHS[depth if depth in DEPTHS else DEFAULT_DEPTH])


def _uniq(items: List[str]) -> List[str]:
    seen, out = set(), []
    for it in items:
        key = it.strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(it.strip())
    return out


def build_plan(depth: str, product_vi: str, product_en: str = "", product_zh: str = "", category: str = "",
               pains: Optional[List[str]] = None, usps: Optional[List[str]] = None, profile_queries: Optional[Dict[str, List[str]]] = None) -> dict:
    """The research plan: waves of work, each with concrete searches and the deliverable it must produce."""
    depth = depth if depth in DEPTHS else DEFAULT_DEPTH
    th = depth_thresholds(depth)
    pv, pe, pz = product_vi.strip(), (product_en or product_vi).strip(), (product_zh or "").strip()
    pains = [p for p in (pains or []) if p.strip()]
    pq = profile_queries or {}
    n_angles = {"quick": 4, "standard": 7, "deep": len(ANGLE_SUFFIXES_VI)}[depth]
    angle_queries = [f"{pv} {s}" for s in ANGLE_SUFFIXES_VI[:n_angles]]

    waves = [
        {
            "id": "W1", "title": "Thị trường và đối thủ", "step": "sources",
            "goal": "Biết ai đang bán gì, bằng góc nào, và góc nào đã bão hòa.",
            "queries": _uniq([f"{pv} top bán chạy", f"{pv} đối thủ", f"{pe} best seller", f"{pv} so sánh các loại", *(pq.get("web", []))]),
            "deliverable": "Mỗi đối thủ một dòng `vf source add --kind competitor ...` và mục `market.competitors` trong insights.json.",
        },
        {
            "id": "W2", "title": "Video viral cùng ngách (giải phẫu từng video)", "step": "sources",
            "goal": "Tìm video có lượt xem cao, bóc hook, cấu trúc, cảm xúc và lý do viral. Chỉ ghi video đã xem kỹ.",
            "queries": _uniq([*(pq.get("tiktok_vi", [])), *angle_queries, *(f"#{h.lstrip('#')}" for h in pq.get("hashtags_vi", [])[:5]),
                              *(pq.get("douyin_zh", [])[:5]), *(pq.get("global_en", [])[:5])]),
            "deliverable": f"Ít nhất {int(th['teardowns'])} video giải phẫu bằng `vf source add --kind viral --hook ... --structure ... --why-viral ...` trên {int(th['platforms'])} nền tảng.",
        },
        {
            "id": "W3", "title": "Giọng nói khách hàng thật", "step": "insights",
            "goal": "Lấy nguyên văn điều khách khen, chê, thắc mắc và lý do chưa mua. Đây là nguồn của hook mạnh nhất.",
            "queries": _uniq([f"{pv} có tốt không", f"{pv} review thất vọng", f"{pv} review 5 sao", f"{pv} hỏi đáp", f"{pv} reddit", f"{pv} diễn đàn",
                              *(f"{p} nên dùng gì" for p in pains[:3])]),
            "deliverable": f"Ít nhất {int(th['audience_evidence'])} nguồn khách hàng (`--kind comment|review|forum --quote \"...\"`) và insights.json với nỗi đau, mong muốn, phản đối, câu chữ nguyên văn.",
        },
        {
            "id": "W4", "title": "Xu hướng và khoảng trống", "step": "insights",
            "goal": "Xem format nào đang lên, âm thanh nào đang dùng và góc nào còn trống.",
            "queries": _uniq([f"{pv} trend", f"{pv} xu hướng {datetime.date.today().year}", f"{pe} viral format", "Google Trends: " + pv, *(pq.get("web", [])[:3])]),
            "deliverable": f"Ít nhất {int(th['whitespace'])} khoảng trống trong `market.whitespace` và danh sách `market.saturated_angles`.",
        },
        {
            "id": "W5", "title": "Ý tưởng đột biến và chấm điểm", "step": "concepts",
            "goal": "Nghĩ nhiều, chọn lọc kỹ: áp dụng kỹ thuật sáng tạo, chấm điểm, loại thẳng tay ý tầm thường.",
            "queries": [],
            "deliverable": f"concepts.json có ít nhất {int(th['concepts'])} ý tưởng ({int(th['hook_patterns'])} kiểu hook khác nhau), loại ít nhất {int(th['rejected'])} ý kèm lý do; ý được chọn trung bình ≥ {th['selected_score']} và độ mới ≥ {int(th['selected_novelty'])}.",
        },
    ]
    return {
        "depth": depth,
        "product": {"vi": pv, "en": pe, "zh": pz, "category": category},
        "thresholds": th,
        "waves": waves,
        "techniques": TECHNIQUES,
        "hook_patterns": [{"key": k, "label": v} for k, v in HOOK_PATTERNS.items()],
        "concept_scores": CONCEPT_SCORES,
        "platforms": [{"key": k, "label": label, "lang": lang} for k, label, lang in PLATFORMS],
        "rules": [
            "Không dừng khi chưa qua `vf research-check --strict`: nó liệt kê chính xác còn thiếu gì.",
            "Mỗi nguồn ghi bằng `vf source add` ngay khi xem xong, không ghi gộp cuối buổi.",
            "Ý tưởng đột biến phải khác biệt có chủ đích so với các video đã khảo sát (điền `twist` và dẫn `evidence`).",
            "Loại thẳng tay ý tầm thường và ghi lý do loại; chọn ý đầu tiên nghĩ ra là dấu hiệu nghiên cứu nông.",
        ],
    }
