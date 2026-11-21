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


# Built-in domain dictionary for smart Vietnamese -> Douyin (Chinese) & Global (English) mapping
NICHE_KNOWLEDGE_BASE: Dict[str, dict] = {
    "mieng_lau_san": {
        "match_terms": ["miếng lau sàn", "giấy lau sàn", "viên lau sàn", "lau sàn khô", "lau nhà", "floor sheet", "max-kleen", "saiza"],
        "category": "household-cleaning",
        "product_name_vi": "Miếng lau sàn hòa tan SAIZA MAX-KLEEN ULTRA (Túi 30 tờ)",
        "product_name_zh": "浓缩生物酶地板清洁片",
        "product_name_en": "SAIZA MAX-KLEEN ULTRA Dissolvable Floor Cleaning Sheets (30 Sheets)",
        "default_usps": [
            "1 tờ mỏng màu xanh hòa tan hoàn toàn trong nước chỉ sau 3 giây, định lượng chuẩn cho 1 lần lau",
            "Làm sạch bóng bề mặt sàn nhanh chóng, đánh bay vết dầu mỡ, nước tương, bụi bẩn bám dính",
            "Hạn chế nấm mốc, khô nhanh không bết rít và không gây hại bề mặt (dùng cho mọi loại sàn: gạch men, sàn gỗ)",
            "Hương thơm nước hoa dễ chịu lan tỏa khắp nhà, túi zip 30 tờ siêu tiết kiệm thay thế can nước lau sàn 5L nặng nề",
        ],
        "pain_points": [
            "Lau nhà bằng nước lã hoặc nước lau sàn thường bị bết rít, đi chân trần dính nhớp nháp",
            "Sàn nhà có mùi tanh hôi ẩm mốc khó chịu sau khi lau, nhất là ngày nồm ẩm hoặc nhà có trẻ nhỏ, thú cưng",
            "Vết dầu mỡ bếp, nước tương, cà phê, tóc rụng bám chặt trên gạch men trắng",
            "Can nước lau sàn 3-5 lít cồng kềnh, nặng tay, mỗi lần đong đổ dễ quá tay gây lãng phí",
        ],
        "visual_triggers": [
            "Cận cảnh vết bẩn tương phản mạnh (nước tương đen + dầu ăn + tóc) trên nền gạch men trắng bóng",
            "Khoảnh khắc thả 1 tờ giấy mỏng màu xanh dương nhạt SAIZA vào chậu nước trong suốt -> tự tan sủi bọt mịn ngay lập tức",
            "Một đường kéo cây lau nhà phẳng màu trắng dứt khoát đi qua vết bẩn -> chia đôi màn hình 1 bên đen bẩn, 1 bên trắng bóng",
            "Dùng khăn giấy trắng tinh quẹt mạnh lên sàn vừa lau để chứng minh không còn vết bẩn và khô ráo",
            "So sánh 1 bên xách can nước lau sàn 5kg cồng kềnh vs 1 bên cầm túi zip SAIZA MAX-KLEEN ULTRA 30 tờ mỏng nhẹ",
        ],
        "visual_anchors": {
            "product_anchor": "a square pastel-sky-blue dissolvable floor cleaning sheet (11cm x 11cm, smooth matte paper-like sheet texture) pulled from a wide horizontal white-and-light-blue resealable zip pouch printed with 'SAIZA MAX-KLEEN ULTRA' navy-blue logo with pink outline, pink/white camellia and blue cornflower blossoms, and a '30 TỜ' pink badge",
            "environment_anchor": "a bright modern Vietnamese apartment living room and kitchen with large glossy white 80x80cm porcelain floor tiles reflecting soft natural daylight from a balcony window, paired with a clean white flat microfiber mop with a stainless steel handle",
            "character_anchor": "a young Vietnamese woman's clean hands (25-32 years old, natural nails, wearing light beige home loungewear and barefoot on the clean tile floor)",
            "camera_style": "9:16 vertical short-form video, crisp smartphone camera aesthetic (iPhone 16 Pro 24mm lens, 4K 60fps), natural indoor daylight, locked-off tripod perspective for before/after comparisons, realistic fluid and surface reflections",
        },
        "tiktok_vi_queries": [
            "miếng lau sàn tự tan",
            "giấy lau sàn cô đặc",
            "review miếng lau sàn",
            "miếng lau sàn đa năng có tốt không",
            "cách lau sàn nhà hết mùi tanh không bết dính",
            "viên lau sàn thơm lâu",
            "bảo bối lau nhà sạch bóng",
        ],
        "douyin_zh_queries": [
            "地板清洁片",
            "浓缩地板清洁片 测评",
            "多效地板清洁片 去污测试",
            "拖地神器 地板清洁片",
            "地板清洁片 水溶 强力去污",
            "擦地不留水痕 地板片",
        ],
        "global_en_queries": [
            "dissolvable floor cleaning sheets demo",
            "floor cleaning tablets sheet viral tiktok",
            "satisfying floor mop stain test cleaning sheet",
            "concentrated floor cleaner sheet before after",
        ],
        "hashtags_vi": [
            "#mienglausan", "#giaylausan", "#donnhathongminh",
            "#reviewgiadung", "#meovatgiadinh", "#nhasach",
        ],
        "hashtags_zh": [
            "#地板清洁片", "#拖地神器", "#家务好物", "#清洁神器", "#好物推荐",
        ],
    },
    "nuoc_giat_do_lot": {
        "match_terms": ["nước giặt đồ lót", "giặt đồ lót", "dung dịch giặt đồ lót", "underwear detergent"],
        "category": "household-cleaning",
        "product_name_vi": "Nước giặt đồ lót chuyên dụng Enzyme sinh học",
        "product_name_zh": "内衣洗衣液 生物酶去血渍",
        "product_name_en": "Bio-Enzyme Delicate Underwear Laundry Detergent",
        "default_usps": [
            "Công nghệ enzyme sinh học phân hủy vết ố vàng, vết bẩn đặc thù chỉ sau 5 phút ngâm",
            "Độ pH cân bằng dịu nhẹ cho da tay và vùng nhạy cảm, không gây khô cứng sợi vải",
            "Bọt mịn dễ xả sạch, lưu hương nước hoa thanh mát suốt cả ngày",
        ],
        "pain_points": [
            "Giặt chung đồ lót với quần áo ngoài trong máy giặt dễ lây chéo vi khuẩn, nấm ngứa",
            "Vết ố vàng lâu ngày hoặc vết dâu rụng giặt bằng bột giặt thường phải vò mạnh làm hỏng phom",
            "Bột giặt thường có tính kiềm cao làm khô rát da tay và cứng vải đáy quần",
        ],
        "visual_triggers": [
            "Cận cảnh nhấn vòi bơm bọt mịn hoặc gel trong suốt lên vết bẩn trên nền vải sáng màu",
            "Ngâm trong chậu nước trong suốt -> vết bẩn tự tan ra khỏi thớ vải mà chưa cần vò mạnh",
            "Xả dưới vòi nước chảy một lần là sạch bọt hoàn toàn, vắt nhẹ vải mềm mịn",
        ],
        "visual_anchors": {
            "product_anchor": "a minimalist pastel-pink 300ml pump bottle of delicate underwear detergent with clean typography and rich micro-foam nozzle",
            "environment_anchor": "a clean, bright modern bathroom vanity with white ceramic sink, soft warm LED mirror light, and a translucent washbasin",
            "character_anchor": "a young Vietnamese woman's gentle hands (wearing a soft cream cardigan rolled up at the sleeves)",
            "camera_style": "9:16 vertical video, close-up macro tabletop perspective, bright soft bathroom lighting, high clarity water and foam texture",
        },
        "tiktok_vi_queries": [
            "nước giặt đồ lót chuyên dụng",
            "review nước giặt đồ lót",
            "cách giặt đồ lót sạch vết ố vàng",
            "có nên giặt riêng đồ lót không",
        ],
        "douyin_zh_queries": [
            "内衣洗衣液 测评",
            "生物酶内衣清洗剂 去血渍",
            "洗内裤专用洗衣液 强力去污",
        ],
        "global_en_queries": [
            "underwear detergent stain remover demo",
            "bio enzyme delicate laundry wash viral",
        ],
        "hashtags_vi": ["#nuocgiatdolot", "#chamsocphunu", "#reviewlamdep", "#meovatcuocsong"],
        "hashtags_zh": ["#内衣洗衣液", "#女生必备", "#清洁好物"],
    },
    "bot_ve_sinh_may_giat": {
        "match_terms": ["vệ sinh lồng máy giặt", "bột vệ sinh máy giặt", "viên tẩy máy giặt", "washing machine cleaner"],
        "category": "household-cleaning",
        "product_name_vi": "Bột vệ sinh lồng máy giặt hoạt tính sủi bọt",
        "product_name_zh": "洗衣机槽清洗剂 活氧泡腾",
        "product_name_en": "Active Oxygen Washing Machine Drum Cleaner Powder",
        "default_usps": [
            "Công thức oxy hoạt tính sủi bọt đẩy cặn bẩn, mảng bám đen từ khe lồng giặt ra ngoài",
            "Không cần tháo lồng máy giặt, chỉ cần đổ vào và bật chế độ ngâm/vệ sinh lồng",
            "Khử mùi ẩm mốc quần áo sau khi giặt, bảo vệ lồng giặt inox sáng bóng",
        ],
        "pain_points": [
            "Quần áo giặt xong vẫn có mùi hôi ẩm mốc và dính các vảy cặn đen li ti",
            "Mặt trong lồng giặt nhìn sáng nhưng mặt sau tích tụ hàng lớp bùn bẩn sau 6 tháng sử dụng",
            "Thuê thợ tháo lồng máy giặt tốn 400k-600k và mất nhiều thời gian chờ đợi",
        ],
        "visual_triggers": [
            "Mở nắp máy giặt thấy nước ngâm chuyển màu đục ngầu với hàng loạt mảng cặn bẩn nổi lên",
            "Đổ gói bột trắng vào lồng giặt -> sủi bọt oxy trắng xóa mạnh mẽ ngay khi nước xả vào",
            "Dùng vợt vớt mảng cặn bẩn hoặc lau nhẹ gioăng cao su máy giặt sạch bóng như mới",
        ],
        "visual_anchors": {
            "product_anchor": "a clean white-and-blue 250g pouch of active oxygen washing machine drum cleaner powder pouring fine white effervescent granules",
            "environment_anchor": "a realistic Vietnamese home laundry corner with a stainless-steel drum washing machine under bright overhead LED light",
            "character_anchor": "a young homeowner's hands pouring the cleaner packet and inspecting the stainless steel drum",
            "camera_style": "9:16 vertical POV shot looking straight into the washing machine drum, high shutter clarity on swirling water and foam",
        },
        "tiktok_vi_queries": [
            "bột vệ sinh lồng máy giặt",
            "tẩy lồng máy giặt có sạch thật không",
            "cách vệ sinh máy giặt tại nhà",
            "review bột tẩy máy giặt",
        ],
        "douyin_zh_queries": [
            "洗衣机槽清洗剂 测评",
            "洗衣机清洁剂 污垢实测",
            "活氧洗衣机泡腾片 清洗全过程",
        ],
        "global_en_queries": [
            "washing machine cleaner powder disgusting buildup viral",
            "deep clean washing machine drum active oxygen",
        ],
        "hashtags_vi": ["#vesinhmaygiat", "#vesinhlongmaygiat", "#meovatgiadinh", "#reviewgiadung"],
        "hashtags_zh": ["#洗衣机清洁", "#家务清洁", "#清洁神器"],
    },
}


COMPLIANCE_GUARDRAILS = [
    "TUYỆT ĐỐI KHÔNG dùng từ tuyệt đối hóa bị cấm trên TikTok Shop & Luật Quảng Cáo VN: 'tốt nhất thị trường', 'số 1', 'độc quyền'.",
    "KHÔNG cam kết hiệu quả tức thì/tuyệt đối: Thay 'tẩy sạch 100% mọi vết bẩn ngay lập tức' -> 'hỗ trợ làm sạch nhanh các vết bẩn bám trên sàn'.",
    "KHÔNG cam kết hoàn tiền: Tránh các câu 'Không sạch hoàn tiền', 'Hổng sạch hổng lấy tiền' (dễ bị quét vi phạm chính sách TikTok Shop).",
    "KHÔNG tự nhận chỉ số y tế khi chưa có giấy công bố trên màn hình: Thay 'Diệt khuẩn 99.9%' -> 'Làm sạch bụi bẩn, khử mùi hôi giúp sàn nhà thoáng sạch'.",
    "Nếu dự định chạy Ads (Quảng cáo TikTok): Tránh chia đôi màn hình gắn nhãn chữ 'TRƯỚC / SAU' trực diện gây phản cảm; hãy để cảnh quay liền mạch (match-frame) tự chứng minh kết quả.",
]


def expand_idea(idea: str, custom_usps: List[str] | None = None) -> IdeaResearchProfile:
    """Expand a user's product/content idea into a full multi-platform research profile."""
    idea_clean = idea.strip()
    idea_lower = idea_clean.lower()

    matched_key = None
    for key, entry in NICHE_KNOWLEDGE_BASE.items():
        if any(term in idea_lower for term in entry["match_terms"]):
            matched_key = key
            break

    if matched_key:
        kb = NICHE_KNOWLEDGE_BASE[matched_key]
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
