"""Module 1: Idea-to-Keyword & Cross-Platform Search Query Expansion Engine.

Expands a raw product/content idea (any product, service or topic) into:
- Niche classification & target customer persona
- Pain points (nỗi đau khách hàng) & Visual satisfaction triggers (điểm nổ thị giác)
- Multi-platform search queries & direct URLs:
  * TikTok in the configured audience language (keywords, hashtags, hook search phrases)
  * Douyin / 抖音 (only when a real Chinese product name is known: from the niche data, or an idea written in Chinese)
  * TikTok Global (English viral product demo queries)
- General advertising compliance guardrails (advertising law of the target market & platform ad policies)

Niche-specific knowledge never lives in this file: it is read from JSON (see `niche_search_dirs()`). Ideas that match no
niche get a generic fallback whose pains / USPs are HYPOTHESES to verify, not facts.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.parse
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List


@dataclass
class IdeaResearchProfile:
    idea: str
    category: str
    product_name_vi: str
    product_name_zh: str
    product_name_en: str
    usps: List[str]
    pain_points: List[str]
    visual_triggers: List[str]
    visual_anchors: Dict[str, str]
    tiktok_vi_queries: List[str]
    douyin_zh_queries: List[str]
    global_en_queries: List[str]
    hashtags_vi: List[str]
    hashtags_zh: List[str]
    search_urls: Dict[str, List[str]] = field(default_factory=dict)
    compliance_rules: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# Niche knowledge (match terms, USPs, pain points, search queries...) is DATA, not code. Entries are read from JSON files:
#   1. <workspace>/niches/*.json        (your own products; takes precedence)
#   2. <toolkit>/examples/niches/*.json (neutral examples shipped with the toolkit)
# A file is {"<niche_key>": {<entry>}, ...}. Ideas that match no entry use the generic fallback in expand_idea().
REQUIRED_NICHE_KEYS = (
    "match_terms", "category", "product_name_vi", "product_name_zh", "product_name_en", "default_usps", "pain_points",
    "visual_triggers", "visual_anchors", "tiktok_vi_queries", "douyin_zh_queries", "global_en_queries",
    "hashtags_vi", "hashtags_zh",
)


def niche_search_dirs() -> List[Path]:
    from vforge.core import paths

    return [paths.data_root() / "niches", paths.TOOLKIT_ROOT / "examples" / "niches"]


def load_niche_knowledge_base(dirs: List[Path] | None = None) -> Dict[str, dict]:
    kb: Dict[str, dict] = {}
    for folder in (dirs if dirs is not None else niche_search_dirs()):
        if not Path(folder).is_dir():
            continue
        for file in sorted(Path(folder).glob("*.json")):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                print(f"[keyword_engine] Bỏ qua {file}: {exc}", file=sys.stderr)
                continue
            if not isinstance(data, dict):
                continue
            for key, entry in data.items():
                missing = [k for k in REQUIRED_NICHE_KEYS if not isinstance(entry, dict) or k not in entry]
                if missing:
                    print(f"[keyword_engine] Bỏ qua ngách `{key}` trong {file.name}: thiếu {missing}", file=sys.stderr)
                    continue
                kb.setdefault(key, entry)  # earlier folders win
    return kb


COMPLIANCE_GUARDRAILS = [
    "KHÔNG tuyệt đối hóa khi không có bằng chứng được công nhận: tránh 'nhất', 'số 1', 'tốt nhất thị trường', '100%', 'duy nhất', 'độc quyền'.",
    "KHÔNG cam kết công dụng y tế, chữa bệnh, điều trị hay phòng bệnh; không nêu chỉ số kiểm nghiệm (vd 'diệt khuẩn 99,9%') khi chưa có giấy tờ công bố hợp lệ và hiển thị rõ.",
    "KHÔNG so sánh hạ thấp, gọi tên, hoặc dùng hình ảnh / bao bì của đối thủ; so sánh (nếu có) phải trung thực và kiểm chứng được.",
    "KHÔNG hứa hẹn kết quả không chứng minh được (hiệu quả tức thì, tuyệt đối, vĩnh viễn) hay cam kết hoàn tiền vô điều kiện; dùng cách nói có điều kiện ('hỗ trợ', 'giúp', 'tùy tình trạng').",
    "Khuyến mãi phải ghi rõ điều kiện, thời hạn, số lượng; giá gốc và giá giảm phải là giá thật.",
    "Cảnh trước / sau và lời chứng thực phải trung thực: không chỉnh sửa phóng đại, không bịa review; người nổi tiếng / KOL phải ghi rõ là hợp tác quảng cáo.",
    "Tuân thủ luật quảng cáo của thị trường mục tiêu và chính sách quảng cáo của từng nền tảng (nội dung cấm, ngành hàng hạn chế, độ tuổi); nếu chạy Ads, tránh nhãn 'TRƯỚC / SAU' chia đôi màn hình gây phản cảm, để cảnh quay liền mạch tự chứng minh.",
]

_CJK = re.compile("[%s-%s%s-%s]" % (chr(0x3400), chr(0x4DBF), chr(0x4E00), chr(0x9FFF)))  # CJK ideographs


def _has_chinese(text: str) -> bool:
    return bool(_CJK.search(text or ""))


def _audience_language() -> str:
    try:
        from vforge.config import defaults

        return str(defaults.get("language") or "vi").strip().lower()
    except Exception:  # a broken workspace config must not break keyword expansion
        return "vi"


def expand_idea(idea: str, custom_usps: List[str] | None = None, niche_dirs: List[Path] | None = None) -> IdeaResearchProfile:
    """Expand a user's product/content idea into a full multi-platform research profile."""
    idea_clean = idea.strip()
    idea_lower = idea_clean.lower()

    knowledge = load_niche_knowledge_base(niche_dirs)
    matched_key = None
    for key, entry in knowledge.items():
        if any(term in idea_lower for term in entry["match_terms"]):
            matched_key = key
            break

    if matched_key:
        kb = knowledge[matched_key]
        usps = custom_usps if custom_usps else list(kb["default_usps"])
        profile = IdeaResearchProfile(
            idea=idea_clean,
            category=kb["category"],
            product_name_vi=kb["product_name_vi"],
            product_name_zh=kb["product_name_zh"],
            product_name_en=kb["product_name_en"],
            usps=usps,
            pain_points=list(kb["pain_points"]),
            visual_triggers=list(kb["visual_triggers"]),
            visual_anchors=dict(kb["visual_anchors"]),
            tiktok_vi_queries=list(kb["tiktok_vi_queries"]),
            douyin_zh_queries=list(kb["douyin_zh_queries"]),
            global_en_queries=list(kb["global_en_queries"]),
            hashtags_vi=list(kb["hashtags_vi"]),
            hashtags_zh=list(kb["hashtags_zh"]),
            compliance_rules=list(COMPLIANCE_GUARDRAILS),
        )
    else:
        # Generic fallback for any idea that matches no niche file. Everything here is a starting HYPOTHESIS for the agent
        # to verify with real research; nothing assumes an industry, an object or a market.
        vi = re.split(r"[-_]", _audience_language())[0] == "vi"
        usps = custom_usps if custom_usps else ([
            f"Giả thuyết cần kiểm chứng: lợi ích chính mà {idea_clean} mang lại cho người dùng",
            f"Giả thuyết cần kiểm chứng: điểm khác biệt của {idea_clean} so với lựa chọn thay thế",
            f"Giả thuyết cần kiểm chứng: kết quả nhìn thấy được trên hình khi dùng {idea_clean}",
        ] if vi else [
            f"Hypothesis to verify: the main benefit {idea_clean} brings to its users",
            f"Hypothesis to verify: how {idea_clean} differs from the alternatives",
            f"Hypothesis to verify: the visible result of using {idea_clean}",
        ])
        slug_tag = "".join(c for c in idea_lower if c.isalnum())
        zh_name = idea_clean if _has_chinese(idea_clean) else ""  # never glue a non-Chinese name to Chinese suffixes
        profile = IdeaResearchProfile(
            idea=idea_clean,
            category="product-demo",
            product_name_vi=idea_clean.title(),
            product_name_zh=zh_name,
            product_name_en=f"{idea_clean} Viral Product Demo",
            usps=usps,
            pain_points=([
                f"Cách làm truyền thống / lựa chọn hiện tại chưa đáp ứng điều người dùng cần ở {idea_clean} (cần dẫn chứng)",
                f"Đã thử sản phẩm / dịch vụ khác nhưng thất vọng (cần trích nguyên văn bình luận thật)",
                f"Lý do còn do dự trước khi chọn {idea_clean}: giá, độ tin cậy, cách dùng (cần kiểm chứng)",
            ] if vi else [
                f"The current way or alternative does not deliver what people want from {idea_clean} (needs evidence)",
                "Tried other products / services and was disappointed (quote real comments)",
                f"Reasons people hesitate before choosing {idea_clean}: price, trust, ease of use (needs evidence)",
            ]),
            visual_triggers=[
                f"Khoảnh khắc gây chú ý nhất liên quan tới {idea_clean} ngay 0-1.5s đầu",
                f"Thao tác dùng {idea_clean} rõ ràng, liền mạch, kết quả nhìn thấy được trên hình",
                "So sánh trong cùng một góc máy cố định (Locked Camera Frame) khi có thay đổi nhìn thấy được",
                "Kiểm chứng thực tế không cắt ghép (One-take proof test) để tăng độ tin cậy",
            ],
            visual_anchors={
                "product_anchor": f"a high-quality, authentic {idea_clean}, consistent shape, color and packaging, hero product shot",
                "environment_anchor": f"a bright, realistic everyday setting where {idea_clean} naturally belongs, natural daylight",
                "character_anchor": "the same creator's hands demonstrating the product naturally",
                "camera_style": "short-form vertical video, modern smartphone 4K 60fps aesthetic, crisp focus, natural lighting, locked-frame comparison",
            },
            tiktok_vi_queries=([
                f"{idea_clean}",
                f"review {idea_clean}",
                f"{idea_clean} có tốt không",
                f"test {idea_clean} thực tế",
                f"mẹo dùng {idea_clean}",
            ] if vi else [
                f"{idea_clean}",
                f"{idea_clean} review",
                f"is {idea_clean} worth it",
                f"{idea_clean} real test",
                f"{idea_clean} tips",
            ]),
            douyin_zh_queries=[f"{zh_name} 测评", f"{zh_name} 实测", f"{zh_name} 对比"] if zh_name else [],
            global_en_queries=[
                f"{idea_clean} review demo",
                f"{idea_clean} before after viral tiktok",
            ],
            hashtags_vi=[f"#{slug_tag}", f"#review{slug_tag}", "#reviewthucte" if vi else "#honestreview"],
            hashtags_zh=[f"#{zh_name}"] if zh_name else [],
            compliance_rules=list(COMPLIANCE_GUARDRAILS),
        )

    # Generate direct one-click search URLs for TikTok & Douyin
    profile.search_urls = {
        "tiktok_vi": [
            f"https://www.tiktok.com/search/video?q={urllib.parse.quote(q)}"
            for q in profile.tiktok_vi_queries[:5]
        ],
        "douyin_zh": [
            f"https://www.douyin.com/search/{urllib.parse.quote(q)}?type=video"
            for q in profile.douyin_zh_queries[:5]
        ],
        "tiktok_global": [
            f"https://www.tiktok.com/search/video?q={urllib.parse.quote(q)}"
            for q in profile.global_en_queries[:3]
        ],
    }
    return profile
