"""Module 1: Idea-to-Keyword & Cross-Platform Search Query Expansion Engine.

Expands a raw product/content idea (e.g., "miếng lau sàn") into:
- Niche classification & target customer persona
- Pain points (nỗi đau khách hàng) & Visual satisfaction triggers (điểm nổ thị giác)
- Multi-platform search queries & direct URLs:
  * TikTok Việt Nam (keywords, hashtags, hook search phrases)
  * Douyin / 抖音 Trung Quốc (Chinese product terms, viral demonstration suffixes)
  * TikTok Global (English viral product demo queries)
- Compliance guardrails (Vietnamese Advertising Law & TikTok Shop moderation rules)
"""
from __future__ import annotations

import json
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
    from flow_studio_app import paths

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
    "TUYỆT ĐỐI KHÔNG dùng từ tuyệt đối hóa bị cấm trên TikTok Shop & Luật Quảng Cáo VN: 'tốt nhất thị trường', 'số 1', 'độc quyền'.",
    "KHÔNG cam kết hiệu quả tức thì/tuyệt đối: Thay 'tẩy sạch 100% mọi vết bẩn ngay lập tức' -> 'hỗ trợ làm sạch nhanh các vết bẩn bám trên sàn'.",
    "KHÔNG cam kết hoàn tiền: Tránh các câu 'Không sạch hoàn tiền', 'Hổng sạch hổng lấy tiền' (dễ bị quét vi phạm chính sách TikTok Shop).",
    "KHÔNG tự nhận chỉ số y tế khi chưa có giấy công bố trên màn hình: Thay 'Diệt khuẩn 99.9%' -> 'Làm sạch bụi bẩn, khử mùi hôi giúp sàn nhà thoáng sạch'.",
    "Nếu dự định chạy Ads (Quảng cáo TikTok): Tránh chia đôi màn hình gắn nhãn chữ 'TRƯỚC / SAU' trực diện gây phản cảm; hãy để cảnh quay liền mạch (match-frame) tự chứng minh kết quả.",
]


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
        # Dynamic fallback for any arbitrary product/content idea
        usps = custom_usps if custom_usps else [
            f"Giải quyết nhanh gọn vấn đề truyền thống chỉ với 1 bước sử dụng {idea_clean}",
            f"Thiết kế thông minh, tiết kiệm thời gian và công sức mỗi ngày",
            f"Hiệu quả nhìn thấy rõ bằng mắt thường ngay trong lần thử đầu tiên",
            f"Chi phí tiết kiệm, an toàn và tiện lợi cho gia đình hiện đại",
        ]
        slug_tag = "".join(c for c in idea_lower if c.isalnum())
        profile = IdeaResearchProfile(
            idea=idea_clean,
            category="product-demo",
            product_name_vi=idea_clean.title(),
            product_name_zh=f"{idea_clean} (同款测评/神器)",
            product_name_en=f"{idea_clean} Viral Product Demo",
            usps=usps,
            pain_points=[
                f"Cách làm truyền thống tốn thời gian, lỉnh kỉnh và hiệu quả thấp khi chưa có {idea_clean}",
                f"Mua phải sản phẩm kém chất lượng trên thị trường không giải quyết triệt để vấn đề",
                f"Tốn nhiều chi phí và công sức dọn dẹp/xử lý mỗi ngày",
            ],
            visual_triggers=[
                f"Cận cảnh tình huống rắc rối/vết bẩn/bất tiện nhất trước khi dùng {idea_clean} (0-1.5s)",
                f"Thao tác sử dụng {idea_clean} cực kỳ đơn giản, mượt mà, có hiệu ứng thị giác rõ nét",
                f"So sánh kết quả Trước & Sau trong cùng một góc máy cố định (Locked Camera Frame)",
                f"Kiểm chứng thực tế không cắt ghép (One-take proof test) để tăng độ tin cậy",
            ],
            visual_anchors={
                "product_anchor": f"a modern, high-quality {idea_clean} product in clean minimal packaging, hero product shot",
                "environment_anchor": "a bright, authentic modern Vietnamese home interior with natural daylight and clean surfaces",
                "character_anchor": "a young Vietnamese creator's hands demonstrating the product naturally on tabletop / floor",
                "camera_style": "9:16 vertical short-form video, iPhone 16 Pro 4K 60fps aesthetic, crisp focus, natural lighting, locked-frame comparison",
            },
            tiktok_vi_queries=[
                f"{idea_clean}",
                f"review {idea_clean}",
                f"{idea_clean} có tốt không",
                f"test {idea_clean} thực tế",
                f"mẹo dùng {idea_clean}",
            ],
            douyin_zh_queries=[
                f"{idea_clean} 测评",
                f"家居神器 实测",
                f"好物测评 前后对比",
            ],
            global_en_queries=[
                f"{idea_clean} review demo",
                f"{idea_clean} before after viral tiktok",
            ],
            hashtags_vi=[f"#{slug_tag}", "#reviewthucte", "#donnhathongminh", "#tiktokshopvn"],
            hashtags_zh=["#好物测评", "#生活神器", "#真实测评"],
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


def save_research_profile(profile: IdeaResearchProfile, out_dir: Path) -> Path:
    """Save the expanded research profile as JSON and Markdown."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "01_idea_research.json"
    md_path = out_dir / "01_idea_research.md"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(profile.to_dict(), f, ensure_ascii=False, indent=2)

    lines = [
        f"# 01. Nghiên cứu Ý tưởng & Từ khóa Đa Kênh: {profile.product_name_vi}",
        "",
        f"- **Ý tưởng gốc:** `{profile.idea}`",
        f"- **Ngách (Playbook Category):** `{profile.category}`",
        f"- **Tên tiếng Trung (Douyin 抖音):** `{profile.product_name_zh}`",
        f"- **Tên tiếng Anh (TikTok Global):** `{profile.product_name_en}`",
        "",
        "## 1. Điểm bán hàng độc nhất (USPs)",
    ]
    for usp in profile.usps:
        lines.append(f"- {usp}")

    lines.extend(["", "## 2. Nỗi đau khách hàng mục tiêu (Customer Pain Points)"])
    for idx, pp in enumerate(profile.pain_points, 1):
        lines.append(f"{idx}. {pp}")

    lines.extend(["", "## 3. Điểm nổ thị giác (Visual Satisfaction Triggers - Yếu tố giữ chân 3 giây đầu)"])
    for idx, vt in enumerate(profile.visual_triggers, 1):
        lines.append(f"{idx}. **{vt}**")

    lines.extend(["", "## 4. Bộ từ khóa & Link săn Video Viral trên TikTok & Douyin"])
    lines.append("### 🇻🇳 TikTok Việt Nam")
    for q, url in zip(profile.tiktok_vi_queries, profile.search_urls.get("tiktok_vi", [])):
        lines.append(f"- `{q}` — [Mở tìm kiếm TikTok]({url})")
    lines.append(f"- **Hashtags:** `{' '.join(profile.hashtags_vi)}`")

    lines.extend(["", "### 🇨🇳 Douyin (抖音 - Nguồn mô-típ gốc Trung Quốc)"])
    for q, url in zip(profile.douyin_zh_queries, profile.search_urls.get("douyin_zh", [])):
        lines.append(f"- `{q}` — [Mở tìm kiếm Douyin]({url})")
    lines.append(f"- **Hashtags Douyin:** `{' '.join(profile.hashtags_zh)}`")

    lines.extend(["", "### 🌍 TikTok Global (English)"])
    for q, url in zip(profile.global_en_queries, profile.search_urls.get("tiktok_global", [])):
        lines.append(f"- `{q}` — [Mở tìm kiếm Global]({url})")

    lines.extend(["", "## 5. Quy chuẩn Đồng nhất Hình ảnh AI (Visual Consistency Anchors)"])
    for k, v in profile.visual_anchors.items():
        lines.append(f"- **{k}:** `{v}`")

    lines.extend(["", "## 6. Lưu ý Kiểm duyệt & Luật Quảng Cáo (Compliance Guardrails)"])
    for rule in profile.compliance_rules:
        lines.append(f"- ⚠️ {rule}")

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    return md_path
