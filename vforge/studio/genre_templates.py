"""Multi-Genre Video Templates & Dynamic Scene Builder Engine.

Allows creating ANY type of video with ANY number of scenes (1 to 30+ scenes),
any aspect ratio (9:16, 16:9, 1:1, 4:3, 3:4), and any target duration (5s to 120s).

The templates are NICHE-NEUTRAL scaffolds: they only use the topic / product the user typed (`topic_or_product`) and
never assume an industry, an object or a market. The audience market and language come from `vforge.config.defaults`
("market", "language"): voice-over and on-screen text are written in "vi" when that is the configured language and in
English otherwise. Scene descriptions (`description_vi`) stay in "vi" because the operator reads them in the Web Studio.
The agent is expected to rewrite every scene from the research (brief.json / plan.json); these are only starting points.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from vforge.config import defaults


VIDEO_GENRES: List[dict] = [
    {
        "id": "freeform-script",
        "name": "✨ Tự Do Sáng Tạo Theo Kịch Bản / Ý Tưởng (Freeform Builder)",
        "default_scenes": 5,
        "default_duration": 20.0,
        "default_ratio": "9:16",
        "description": "Nhập bất kỳ ý tưởng hoặc dán kịch bản từng dòng — hệ thống tự động tách thành số cảnh bạn muốn (từ 1 đến 30 cảnh).",
    },
    {
        "id": "ai-reverse-loop",
        "name": "🔥 Kết Quả Trước, Tua Ngược Về Ban Đầu (3–4 Cảnh: Kết Quả → Quá Trình)",
        "default_scenes": 4,
        "default_duration": 13.0,
        "default_ratio": "9:16",
        "description": "Mở bằng kết quả cuối cùng (0-4s) -> Cận cảnh chi tiết của kết quả -> Tua ngược về trạng thái ban đầu -> Một cú máy liền mạch đi từ ban đầu tới kết quả.",
    },
    {
        "id": "product-demo",
        "name": "🛒 Review & Demo Sản Phẩm Bán Hàng (TikTok Shop / Affiliate)",
        "default_scenes": 6,
        "default_duration": 24.0,
        "default_ratio": "9:16",
        "description": "Cấu trúc Hook vấn đề -> Giới thiệu sản phẩm -> Điểm khác biệt -> Demo thực tế -> Kiểm chứng -> Kêu gọi hành động. Tùy chọn 3, 5, 6, 8 hoặc 12 cảnh.",
    },
    {
        "id": "cinematic-story",
        "name": "🎬 Phim Ngắn AI / Kể Chuyện (Storytelling) / Hoạt Hình 3D / MV",
        "default_scenes": 6,
        "default_duration": 30.0,
        "default_ratio": "16:9",
        "description": "Kể chuyện điện ảnh hoặc hoạt hình Pixar/Anime với nhân vật và bối cảnh đồng nhất xuyên suốt các cảnh (16:9 hoặc 9:16).",
    },
    {
        "id": "food-fnb",
        "name": "🍜 Ẩm Thực / Đồ Ăn / Nhà Hàng / Cafe (Food & Beverage)",
        "default_scenes": 5,
        "default_duration": 18.0,
        "default_ratio": "9:16",
        "description": "Tập trung vào khoảnh khắc Money Shot: rót sốt, kéo phô mai, khói bốc nghi ngút, âm thanh ASMR giòn rụm.",
    },
    {
        "id": "fashion-beauty",
        "name": "💄 Thời Trang / Mỹ Phẩm / Làm Đẹp (Lookbook & Beauty)",
        "default_scenes": 5,
        "default_duration": 18.0,
        "default_ratio": "9:16",
        "description": "Tôn vinh chất liệu sản phẩm, kết cấu kem/serum cận cảnh, làn da căng bóng hoặc biến hình trang phục theo nhịp.",
    },
    {
        "id": "real-estate-interior",
        "name": "🏡 Bất Động Sản / Kiến Trúc / Cải Tạo Không Gian Sống",
        "default_scenes": 5,
        "default_duration": 22.0,
        "default_ratio": "9:16",
        "description": "Mở cửa bước vào không gian đắt giá nhất -> Lia máy mượt mà qua từng góc phòng với ánh sáng tự nhiên.",
    },
    {
        "id": "tutorial-diy",
        "name": "🛠️ Hướng Dẫn Từng Bước / Mẹo Vặt / DIY (How-To Tutorial)",
        "default_scenes": 5,
        "default_duration": 20.0,
        "default_ratio": "9:16",
        "description": "Mở đầu bằng thành quả hoàn thiện ('3 bước trong 1 phút') -> Hướng dẫn trực quan Bước 1, Bước 2, Bước 3 -> Kết quả.",
    },
    {
        "id": "viral-url-clone",
        "name": "🔗 Tải & Sao Chép Cấu Trúc Từ Link Video Viral (Facebook Reel / TikTok / Shorts)",
        "default_scenes": 4,
        "default_duration": 15.0,
        "default_ratio": "9:16",
        "description": "Tự động tải video từ URL, giải phẫu số cảnh cắt và thời lượng từng cảnh để tạo bộ khung kịch bản tương ứng.",
    },
]


def _audience() -> Tuple[str, str]:
    """(market, language) of the target audience from the config, e.g. ("VN", "vi"). Never raises."""
    try:
        market = str(defaults.get("market") or "").strip()
        language = str(defaults.get("language") or "").strip().lower()
    except Exception:  # a broken workspace config must never break scene scaffolding
        market, language = "", ""
    return market or "VN", language or "vi"


def _is_vi(language: str) -> bool:
    return re.split(r"[-_]", language or "")[0] == "vi"


def _local(market: str) -> str:
    return f"familiar to the {market}-market audience"


def build_default_style_bible(topic: str, genre: str, aspect_ratio: str) -> Dict[str, str]:
    """Generate a default Visual Continuity Bible for any topic and genre (no industry, object or market assumed)."""
    orient = "9:16 vertical portrait" if aspect_ratio == "9:16" else (
        "16:9 widescreen cinematic" if aspect_ratio == "16:9" else f"{aspect_ratio} format"
    )
    market, _ = _audience()
    local = _local(market)
    if genre == "cinematic-story":
        return {
            "product_anchor": f"main subject/prop featuring {topic} with consistent design details and textures",
            "environment_anchor": f"cinematic world setting for {topic}, rich atmospheric depth, volumetric lighting",
            "character_anchor": "consistent lead character appearance, expressive face, detailed wardrobe across all shots",
            "camera_style": f"{orient} film look, ARRI Alexa 35mm anamorphic lens, shallow depth of field, natural color grading",
        }
    if genre == "food-fnb":
        return {
            "product_anchor": f"appetizing hero dish/drink of {topic} with fresh glistening ingredients and rising steam",
            "environment_anchor": "warm modern artisan kitchen and wooden dining table with soft directional window backlight",
            "character_anchor": "chef or creator's clean hands plating, pouring, and presenting the dish",
            "camera_style": f"{orient} high-speed macro food cinematography, 100mm macro lens, crisp specular highlights",
        }
    if genre == "ai-reverse-loop":
        return {
            "product_anchor": f"{topic} shown in its finished, best-possible end state, identical in every shot",
            "environment_anchor": f"one fixed real-world setting where {topic} naturally belongs, {local}, soft natural light, unchanged between shots",
            "character_anchor": "the same person's hands carrying out the process, consistent skin tone, sleeves and accessories",
            "camera_style": f"{orient} handheld smartphone POV, matching locked frames between the end result and the starting state, realistic physics",
        }
    if genre == "fashion-beauty":
        return {
            "product_anchor": f"{topic} with consistent color, texture, material and packaging details",
            "environment_anchor": f"clean softly lit studio or vanity corner, {local}, neutral backdrop",
            "character_anchor": f"the same model/creator, {local}, consistent face, hair, skin tone and outfit across all shots",
            "camera_style": f"{orient} beauty and fashion cinematography, soft key light, 85mm portrait and 100mm macro texture shots",
        }
    if genre == "real-estate-interior":
        return {
            "product_anchor": f"{topic}: the same space, layout, materials and furnishings in every shot",
            "environment_anchor": f"the interior and surroundings of {topic}, natural daylight through the windows, true-to-life colors",
            "character_anchor": "an optional presenter or visitor walking through the space, consistent outfit",
            "camera_style": f"{orient} smooth gimbal walkthrough, wide 16-24mm lens, straight verticals, balanced exposure",
        }
    if genre == "tutorial-diy":
        return {
            "product_anchor": f"{topic}: the same tools, materials and work-in-progress object in every step",
            "environment_anchor": f"a tidy, well-lit workspace, {local}",
            "character_anchor": "the same instructor's hands, consistent sleeves and accessories, clear deliberate gestures",
            "camera_style": f"{orient} top-down and 45-degree tutorial framing, steady camera, every step clearly visible",
        }
    return {
        "product_anchor": f"high-detail authentic {topic} with consistent shape, color, and packaging",
        "environment_anchor": f"a bright, realistic everyday setting where {topic} naturally belongs, {local}, soft natural daylight",
        "character_anchor": f"the same creator, {local}, hands interacting naturally with {topic}",
        "camera_style": f"{orient} short-form video, crisp smartphone camera aesthetic (4K 60fps), natural lighting, realistic physics",
    }


def _parse_user_script_lines(script_text: str) -> List[str]:
    """Split user-provided freeform script or bullet points into individual scene descriptions."""
    if not script_text or not script_text.strip():
        return []
    raw_lines = [ln.strip() for ln in script_text.strip().splitlines() if ln.strip()]
    cleaned = []
    for ln in raw_lines:
        # Remove leading "Cảnh 1:", "Shot 1 -", "1.", "- "
        c = re.sub(r"^(?:cảnh|shot|scene|bước|step)\s*\d+\s*[:.\-–]\s*", "", ln, flags=re.IGNORECASE)
        c = re.sub(r"^\d+\s*[:.)\-–]\s*", "", c).strip()
        if c:
            cleaned.append(c)
    return cleaned


def build_dynamic_scenes(
    topic: str,
    genre: str,
    aspect_ratio: str = "9:16",
    scene_count: int = 5,
    target_duration: float = 20.0,
    custom_script: str = "",
    style_bible: Optional[Dict[str, str]] = None,
) -> List[dict]:
    """Build a flexible list of N scenes (from 1 to 30+) tailored to the genre, topic, and user script."""
    bible = style_bible or build_default_style_bible(topic, genre, aspect_ratio)
    prod = bible.get("product_anchor", topic)
    env = bible.get("environment_anchor", "a realistic everyday setting")
    char = bible.get("character_anchor", "the creator's hands")
    cam_style = bible.get("camera_style", f"{aspect_ratio} high-definition video")

    _, language = _audience()
    vi = _is_vi(language)

    def T(text_vi: str, text_en: str) -> str:
        """Audience-facing text (voice-over, on-screen text) in the configured language."""
        return text_vi if vi else text_en

    user_lines = _parse_user_script_lines(custom_script)
    if user_lines:
        scene_count = len(user_lines)
    scene_count = max(1, min(35, int(scene_count)))

    avg_dur = defaults.clamp_scene_duration(float(target_duration) / scene_count)
    cameras = ["push 1.00>1.12", "pull 1.10>1.00", "pan right 6%", "push 1.02>1.14", "pan left 6%"]
    transitions = ["pushCut", "slide left", "zoomThrough", "fade", "slide right"]
    framings = ["CLOSE-UP / MACRO", "MEDIUM / POV", "WIDE / ESTABLISHING", "CLOSE-UP / DETAIL"]
    expressive_tags = [
        "[excited gasp] [exclaims]",
        "[chuckles] [excitedly]",
        "[cheerfully] [chuckles]",
        "[excited gasp] [exclaims]",
        "[cheerfully] [chuckles]",
        "[sighs] [exclaims]",
        "[giggles] [excitedly]",
        "[exclaims] [chuckles]",
        "[laughs] [shouting]",
    ]
    consistency_lock = f"[CONSISTENCY LOCK: Same character ({char}); same environment ({env}); same product ({prod})] "
    title = topic.upper()

    scenes: List[dict] = []

    # If user provided custom script lines, convert each line into a tailored scene
    if user_lines:
        for i, line_vi in enumerate(user_lines):
            s_num = i + 1
            if i == 0:
                phase = "HOOK"
            elif i == len(user_lines) - 1 and len(user_lines) > 1:
                phase = "CTA-CLOSE"
            else:
                phase = f"SCENE-{s_num:02d}"

            cam = cameras[i % len(cameras)]
            trans = "–" if i == 0 else transitions[i % len(transitions)]
            frm = framings[i % len(framings)]
            vo_tagged = line_vi if ("[" in line_vi and "]" in line_vi) else f"{expressive_tags[i % len(expressive_tags)]} {line_vi}"

            img_p = (
                f"{consistency_lock}{frm} shot in {env}: {line_vi}. Featuring {prod} and {char}. "
                f"Visual style: {cam_style}, photorealistic lighting and textures."
            )
            vid_p = (
                f"{consistency_lock}Camera performs {cam} in {aspect_ratio} format. Action in scene: {line_vi}. "
                f"Smooth realistic physical motion, consistent lighting in {env}, duration {avg_dur:.1f}s."
            )
            scenes.append({
                "scene_order": s_num,
                "phase_label": phase,
                "duration_sec": avg_dur,
                "framing": frm,
                "camera_move": cam,
                "transition_type": trans,
                "description_vi": line_vi,
                "voiceover_vi": vo_tagged,
                "on_screen_text": f"{T('CẢNH', 'SCENE')} {s_num:02d} · {title[:24]}",
                "image_prompt": img_p,
                "video_prompt": vid_p,
            })
        return scenes

    # A closing call to action that fits any topic and any platform (link, shop tab, message...).
    cta_close = (
        "CTA-CLOSE", "MEDIUM / HERO", "push 1.00>1.10",
        f"Khung hình kết với {topic} rõ nét và lời kêu gọi hành động (xem liên kết / giỏ hàng / nhắn tin)",
        T(f"Muốn biết thêm về {topic} thì xem liên kết bên dưới nhé!", f"Want to know more about {topic}? Check the link below!"),
        T("TÌM HIỂU NGAY", "LEARN MORE"),
        f"Medium hero CTA shot in {env}: {char} presenting {prod} toward the camera, name and logo readable, clean uncluttered background. Style: {cam_style}",
        f"Camera pushes in gently on {prod}, held in sharp focus with its name and logo readable in {env}.",
    )

    # Genre-specific dynamic blueprints that scale cleanly to ANY scene_count (1..30).
    # Each beat: (phase, framing, camera, description_vi, voice-over, on-screen text, image prompt, video prompt).
    if genre == "ai-reverse-loop":
        blueprint = [
            ("RESULT-FIRST", "WIDE / POV TILT-DOWN", "push 1.00>1.16",
             f"Mở bằng kết quả cuối cùng đẹp nhất của {topic} (0-4 giây đầu), chưa giải thích gì",
             T("Bạn có tin kết quả này bắt đầu từ một thứ rất bình thường không?", "Would you believe this started from something completely ordinary?"),
             T(f"{title[:24]} · KẾT QUẢ CUỐI", f"{title[:24]} · THE END RESULT"),
             f"Eye-level POV shot in {env}: the finished end result of {prod} at its most impressive, clean composition, natural light. Style: {cam_style}",
             f"Camera performs a smooth handheld push-in (1.00x to 1.16x) toward the finished result of {prod} in {env}, revealing it in full."),
            ("RESULT-DETAIL", "CLOSE-UP / MACRO", "pull 1.10>1.00",
             f"Cận cảnh chi tiết của kết quả {topic}: chất liệu, đường nét, điểm khiến người xem muốn xem lại",
             T("Nhìn kỹ chi tiết này xem, đây là điều ai cũng hỏi.", "Look closely at this detail, it is what everyone asks about."),
             T("CẬN CẢNH KẾT QUẢ", "THE RESULT UP CLOSE"),
             f"Extreme macro close-up of the finished {prod} in {env}, fine texture and crisp detail, gentle specular light. Style: {cam_style}",
             f"Macro camera slowly pulls back (1.10x to 1.00x) and glides across the finished {prod}, light moving smoothly over its texture."),
            ("REWIND-START", "CLOSE-UP / LOW-ANGLE", "push 1.00>1.12",
             f"Tua ngược về trạng thái ban đầu: cùng góc máy, mọi thứ trước khi có {topic}",
             T(f"Tua lại từ đầu nhé, lúc chưa có {topic} thì trông thế này.", f"Let's rewind: this is how it looked before {topic}."),
             T("TUA NGƯỢC VỀ BAN ĐẦU", "REWIND TO THE START"),
             f"Same framing and same place ({env}): the original starting state before {prod}, plain and unfinished, {char} about to begin. Style: {cam_style}",
             f"Camera pushes in slightly (1.00x to 1.12x) on the starting state in {env} as {char} begins working with {prod}, natural realistic motion."),
            ("TRANSFORM-CTA", "MEDIUM / ONE TAKE", "pan right 6%",
             f"Một cú máy liền mạch đi từ trạng thái ban đầu tới kết quả nhờ {topic}, kết bằng lời mời xem chi tiết",
             T(f"Chỉ một lượt là từ ban đầu thành kết quả, xem chi tiết {topic} ở liên kết bên dưới nhé!",
               f"One pass from start to finish. See the details of {topic} in the link below!"),
             T("TỪ BAN ĐẦU ĐẾN KẾT QUẢ", "FROM START TO RESULT"),
             f"Medium shot in {env}: {char} working with {prod}; one side of the frame still shows the starting state, the other already shows the finished result. Style: {cam_style}",
             f"One continuous take in {env}: {char} works with {prod} as the camera pans right, the starting state turning into the finished result in real time."),
        ]
    elif genre == "food-fnb":
        blueprint = [
            ("HOOK-MONEYSHOT", "CLOSE-UP / MACRO", "push 1.02>1.16",
             f"Cận cảnh Money Shot hấp dẫn nhất của {topic}: nước sốt sánh mịn chảy tràn / khói thơm bốc lên dưới ánh nắng",
             T(f"Nhìn món {topic} này thì sao mà kìm lòng nổi!", f"How could anyone resist {topic} like this!"),
             T(f"{title} · NGON KHÓ CƯỠNG", f"{title} · IRRESISTIBLE"),
             f"Extreme macro money-shot of {prod} in {env}: glistening sauce pouring in slow motion with delicate steam rising against warm backlight. Style: {cam_style}",
             f"High-speed macro camera pushes in as rich glossy sauce pours over {prod}, steam curling upward naturally."),
            ("INGREDIENTS", "MEDIUM / TABLETOP", "pan right 6%",
             f"Nguyên liệu chuẩn bị cho món {topic} đặt trên bàn gỗ ấm cúng",
             T("Từng nguyên liệu đều được chọn kỹ mỗi ngày.", "Every ingredient is picked with care, every day."),
             T("NGUYÊN LIỆU TƯƠI MỚI", "FRESH INGREDIENTS"),
             f"Top-down tabletop shot in {env}: fresh vibrant ingredients for {prod} arranged artfully with {char}. Style: {cam_style}",
             f"Camera pans smoothly right across the fresh ingredients as {char} preps {prod} on the wooden board."),
            ("COOKING-ACTION", "CLOSE-UP / MACRO", "push 1.00>1.12",
             f"Khoảnh khắc chế biến / pha chế {topic} sôi động với hiệu ứng thị giác và âm thanh ASMR",
             T("Chế biến tại chỗ để giữ trọn hương vị đặc trưng.", "Made on the spot to keep every bit of flavor."),
             T("CHẾ BIẾN TẠI CHỖ", "MADE ON THE SPOT"),
             f"Close-up action shot in {env}: {char} cooking/crafting {prod} with sizzling texture and dynamic motion. Style: {cam_style}",
             f"Dynamic close-up camera captures {char} finishing {prod} with realistic sizzle, droplets, and rising aroma."),
            ("TASTE-REVEAL", "MEDIUM / POV", "pull 1.10>1.00",
             f"Cận cảnh thưởng thức / cắt mở bên trong món {topic} đầy đặn, hấp dẫn",
             T("Thử một miếng là hiểu vì sao ai cũng quay lại.", "One bite and you understand why people keep coming back."),
             T("ĐẬM ĐÀ · ĐẦY ĐẶN", "RICH · GENEROUS"),
             f"Close-up POV shot in {env}: {char} lifting a bite/piece of {prod} toward the camera lens, showing rich interior texture. Style: {cam_style}",
             f"Camera pulls back slightly as {char} lifts the fresh {prod} toward the lens, showcasing its irresistible texture."),
            ("CTA-LOCATION", "WIDE / HERO", "push 1.00>1.10",
             f"Toàn cảnh bàn ăn / sản phẩm {topic} hoàn chỉnh kèm lời mời đặt hàng hoặc ghé quán",
             T("Đặt ngay hoặc ghé trải nghiệm trực tiếp nhé!", "Order now or come and try it in person!"),
             T("ĐẶT NGAY HÔM NAY", "ORDER TODAY"),
             f"Hero tabletop portrait of the complete {prod} setup in {env}, warm inviting atmosphere. Style: {cam_style}",
             f"Gentle push-in on the hero presentation of {prod} in {env} with warm natural lighting."),
        ]
    elif genre == "cinematic-story":
        blueprint = [
            ("OPENING-WORLD", "WIDE / ESTABLISHING", "push 1.00>1.12",
             f"Toàn cảnh mở màn thế giới điện ảnh của {topic} với ánh sáng và không khí ấn tượng",
             T(f"Trong một không gian nơi {topic} bắt đầu câu chuyện...", f"In a world where {topic} begins the story..."),
             f"{title}",
             f"Cinematic wide establishing shot of {env} featuring {prod}, dramatic volumetric lighting and atmospheric depth. Style: {cam_style}",
             f"Slow cinematic crane push-in through {env}, revealing {prod} under dramatic lighting."),
            ("CHARACTER-INTRO", "MEDIUM / PORTRAIT", "pan right 6%",
             f"Nhân vật chính xuất hiện tương tác với {topic}, biểu cảm có chiều sâu",
             T("Mọi thứ thay đổi kể từ khoảnh khắc phát hiện ra điều đặc biệt này.", "Everything changed the moment this was discovered."),
             T("KHOẢNH KHẮC KHỞI ĐẦU", "WHERE IT BEGINS"),
             f"Medium cinematic shot in {env}: {char} discovering and interacting with {prod}, shallow depth of field. Style: {cam_style}",
             f"Camera tracks gently to the right as {char} reaches toward {prod} with natural expressive movement."),
            ("TURNING-POINT", "CLOSE-UP / MACRO", "push 1.02>1.16",
             f"Cận cảnh chi tiết cao trào xoay quanh {topic}",
             T("Từng chi tiết nhỏ đều ẩn chứa một điều bất ngờ.", "Every small detail hides a surprise."),
             T("ĐIỂM BÙNG NỔ", "THE TURNING POINT"),
             f"Extreme close-up cinematic shot of {prod} held by {char} in {env}, intricate reflections and dramatic rim light. Style: {cam_style}",
             f"Tight focus push-in on {prod} as light shifts dynamically across the frame."),
            ("CLIMAX-ACTION", "WIDE / DYNAMIC", "pull 1.12>1.00",
             f"Cảnh hành động / biến đổi cao trào nhất của câu chuyện {topic}",
             T("Và đây chính là khoảnh khắc ai cũng chờ đợi.", "And this is the moment everyone was waiting for."),
             T("CAO TRÀO", "THE CLIMAX"),
             f"Dynamic wide-angle cinematic shot in {env}: {char} and {prod} in full motion at the climax of the scene. Style: {cam_style}",
             f"Smooth sweeping camera pull-back capturing the full transformation of {prod} in {env}."),
            ("ENDING-RESONANCE", "MEDIUM / HERO", "push 1.00>1.08",
             f"Khung hình kết thúc lắng đọng, khắc sâu hình ảnh {topic}",
             T("Một dấu ấn khó quên cho bất kỳ ai từng chứng kiến.", "A mark no one who saw it will forget."),
             T("DẤU ẤN TRỌN VẸN", "THE LASTING MARK"),
             f"Final hero shot of {prod} and {char} in {env}, warm golden-hour lighting and balanced composition. Style: {cam_style}",
             f"Gentle slow push-in to a poised final frame of {prod} in {env}."),
        ]
    elif genre == "product-demo":
        blueprint = [
            ("HOOK-PROBLEM", "CLOSE-UP / MACRO", "push 1.02>1.14",
             f"Gọi tên vấn đề hoặc mong muốn của người xem mà {topic} giải quyết, gây chú ý ngay giây đầu tiên",
             T("Nếu bạn cũng từng gặp chuyện này thì xem hết video nhé,", "If this has ever happened to you, watch till the end,"),
             T("BẠN CŨNG GẶP CHUYỆN NÀY?", "SOUND FAMILIAR?"),
             f"Close-up POV shot in {env}: the everyday problem or unmet need that {prod} addresses, shown clearly, high visual contrast. Style: {cam_style}",
             f"Camera pushes in (1.02x to 1.14x) on the problem moment in {env}, realistic textures and natural motion."),
            ("HOOK-ANSWER", "CLOSE-UP / MACRO", "pull 1.10>1.00",
             f"Cùng góc máy đó: {topic} xuất hiện và cho thấy khác biệt ngay lập tức",
             T(f"vì {topic} này cho thấy khác biệt ngay từ lần đầu!", f"because {topic} shows the difference from the very first try!"),
             T("KHÁC BIỆT NGAY TỪ LẦN ĐẦU", "THE DIFFERENCE, RIGHT AWAY"),
             f"Matched-frame close-up in {env}: {prod} entering the frame and visibly changing the situation for the better. Style: {cam_style}",
             f"Locked camera perspective in {env}: {prod} comes into frame and the situation visibly improves in one smooth motion."),
            ("PRODUCT-HERO", "CLOSE-UP / HERO", "push 1.00>1.10",
             f"Cận cảnh giới thiệu {topic} rõ nét trên tay, thấy rõ thiết kế, bao bì, chữ và logo",
             T(f"Đây là {topic}, nhìn kỹ thiết kế nè.", f"Meet {topic}, take a closer look at the design."),
             f"{title[:28]}",
             f"Crisp close-up product hero shot in {env}: {char} holding {prod} clearly in natural daylight, name and logo readable. Style: {cam_style}",
             f"Smooth camera push-in (1.00x to 1.10x) as {char} presents {prod} toward the lens in {env}."),
            ("KEY-FEATURE", "CLOSE-UP / MACRO", "push 1.02>1.14",
             f"Khoảnh khắc tính năng hoặc điểm khác biệt nổi bật nhất của {topic} hoạt động rõ trên hình",
             T("Điểm đáng tiền nhất nằm ngay ở đây.", "The best part is right here."),
             T("ĐIỂM KHÁC BIỆT", "WHAT MAKES IT DIFFERENT"),
             f"Macro close-up in {env}: the standout feature of {prod} in action, every detail visible. Style: {cam_style}",
             f"High-detail macro motion in {env}: the standout feature of {prod} works in real time with realistic physical dynamics."),
            ("DEMO-ACTION", "MEDIUM / POV", "pan right 6%",
             f"Sử dụng {topic} thực tế, liền mạch, ngay trước ống kính",
             T("Dùng thực tế thì đơn giản thế này thôi.", "In real use, it is this simple."),
             T("DÙNG THỬ THỰC TẾ", "REAL-LIFE DEMO"),
             f"POV action shot in {env}: {char} using {prod} naturally, the result building up on screen. Style: {cam_style}",
             f"Camera follows the action in {env} as {char} uses {prod} in one continuous pass."),
            ("PROOF-TEST", "CLOSE-UP / MACRO", "push 1.00>1.12",
             f"Kiểm chứng kết quả sau khi dùng {topic} trong một cú máy, không cắt ghép",
             T("Kiểm chứng trực tiếp cho mọi người xem luôn nè!", "Here is the proof, in one take!"),
             T("KIỂM CHỨNG TRỰC TIẾP", "PROOF IN ONE TAKE"),
             f"Close-up verification shot in {env}: {char} showing the result achieved with {prod}, clear and honest. Style: {cam_style}",
             f"Camera pushes in as {char} demonstrates the result of {prod} in {env}, one take, no cuts."),
            cta_close,
        ]
    elif genre == "fashion-beauty":
        blueprint = [
            ("HOOK-LOOK", "MEDIUM / PORTRAIT", "push 1.00>1.12",
             f"Mở bằng diện mạo hoàn thiện nổi bật nhất với {topic}",
             T(f"Đây là diện mạo với {topic}, bạn thấy sao?", f"This is the look with {topic}, what do you think?"),
             T(f"{title[:24]} · DIỆN MẠO MỚI", f"{title[:24]} · THE LOOK"),
             f"Portrait shot in {env}: {char} showing the finished look with {prod}, flattering soft light. Style: {cam_style}",
             f"Slow push-in as {char} turns toward the camera with the finished look featuring {prod} in {env}."),
            ("TEXTURE", "CLOSE-UP / MACRO", "pull 1.10>1.00",
             f"Cận cảnh chất liệu / kết cấu / màu sắc của {topic}",
             T("Nhìn cận chất liệu này mà xem.", "Look at this texture up close."),
             T("CẬN CẢNH CHẤT LIỆU", "TEXTURE UP CLOSE"),
             f"Macro close-up in {env}: the texture, color and finish of {prod}, crisp detail. Style: {cam_style}",
             f"Macro camera glides slowly across {prod}, soft light revealing its texture and finish."),
            ("APPLY-STYLE", "MEDIUM / POV", "pan right 6%",
             f"Thao tác dùng / phối {topic} từng bước, nhịp nhàng",
             T("Cách dùng đơn giản, chỉ vài giây thôi.", "Using it takes just a few seconds."),
             T("CÁCH DÙNG · CÁCH PHỐI", "HOW TO USE · HOW TO STYLE"),
             f"Medium shot in {env}: {char} applying or styling {prod} step by step, graceful hand movement. Style: {cam_style}",
             f"Camera pans right with {char} applying or styling {prod} in {env}, smooth rhythmic motion."),
            ("TRANSFORM-BEAT", "MEDIUM / MATCH CUT", "push 1.02>1.14",
             f"Biến đổi theo nhịp nhạc: cùng khung hình, trước và sau khi có {topic}",
             T("Một cú chuyển là thấy khác biệt.", "One transition and you see the difference."),
             T("KHÁC BIỆT TRONG MỘT NHỊP", "ONE BEAT, NEW LOOK"),
             f"Matched-frame shot in {env}: {char} in the same pose, now with {prod}, consistent framing and light. Style: {cam_style}",
             f"Locked framing in {env}: a beat-synced transformation as {char} appears with {prod}, natural motion."),
            cta_close,
        ]
    elif genre == "real-estate-interior":
        blueprint = [
            ("ENTRANCE", "WIDE / POV WALK-IN", "push 1.00>1.16",
             f"Mở cửa bước vào không gian ấn tượng nhất của {topic}",
             T(f"Bước vào {topic} và đây là thứ bạn thấy đầu tiên.", f"Step into {topic}: this is the first thing you see."),
             f"{title[:28]}",
             f"Eye-level POV shot walking through the entrance into {env}, the most impressive space of {prod} revealed. Style: {cam_style}",
             f"Smooth gimbal push-in (1.00x to 1.16x) through the entrance into {env}, revealing the space."),
            ("WALKTHROUGH", "WIDE / ESTABLISHING", "pan right 6%",
             f"Lia máy mượt qua từng khu vực của {topic}, cho thấy bố cục và công năng",
             T("Bố cục thông thoáng, mỗi khu vực một công năng riêng.", "An open layout, every area with its own purpose."),
             T("BỐ CỤC TỔNG THỂ", "THE LAYOUT"),
             f"Wide interior shot of {prod} in {env}: the connected living areas, straight verticals, natural light. Style: {cam_style}",
             f"Camera pans slowly right across {prod}, revealing how the areas connect, steady gimbal motion."),
            ("DETAIL", "CLOSE-UP / DETAIL", "pull 1.10>1.00",
             f"Cận cảnh vật liệu, hoàn thiện và chi tiết thiết kế của {topic}",
             T("Để ý chi tiết hoàn thiện này nhé.", "Notice the finishing details."),
             T("CHI TIẾT HOÀN THIỆN", "FINISHING DETAILS"),
             f"Close-up detail shot in {env}: materials, joints and design details of {prod}, soft raking light. Style: {cam_style}",
             f"Camera slowly pulls back (1.10x to 1.00x) from a design detail of {prod} in {env}."),
            ("LIGHT-VIEW", "WIDE / WINDOW", "push 1.00>1.10",
             f"Ánh sáng tự nhiên và tầm nhìn ra bên ngoài của {topic}, khoảnh khắc đẹp nhất trong ngày",
             T("Và đây là khoảnh khắc đẹp nhất trong ngày.", "And this is the best moment of the day."),
             T("ÁNH SÁNG · TẦM NHÌN", "LIGHT · VIEW"),
             f"Wide shot in {env}: daylight pouring through the windows of {prod}, the outside view visible. Style: {cam_style}",
             f"Gentle push-in toward the window light in {env}, light shifting softly across {prod}."),
            ("CTA-CLOSE", "WIDE / HERO", "pull 1.10>1.00",
             f"Toàn cảnh {topic} kèm lời mời đặt lịch tham quan / liên hệ",
             T("Đặt lịch tham quan qua liên kết bên dưới nhé!", "Book a viewing through the link below!"),
             T("ĐẶT LỊCH THAM QUAN", "BOOK A VIEWING"),
             f"Hero wide shot of {prod} in {env}, balanced composition, inviting atmosphere. Style: {cam_style}",
             f"Slow pull-back revealing the whole of {prod} in {env}, calm steady motion."),
        ]
    elif genre == "tutorial-diy":
        n_steps = max(1, scene_count - 2)
        blueprint = [
            ("RESULT-FIRST", "MEDIUM / HERO", "push 1.00>1.12",
             f"Mở bằng thành quả hoàn thiện: {topic} chỉ sau {n_steps} bước",
             T(f"Làm được thế này chỉ với {n_steps} bước thôi, xem nè!", f"You can do this in just {n_steps} steps, watch!"),
             T(f"{n_steps} BƯỚC · {title[:20]}", f"{n_steps} STEPS · {title[:20]}"),
             f"Hero shot in {env}: the finished result of {prod}, clean and complete. Style: {cam_style}",
             f"Camera pushes in gently on the finished result of {prod} in {env}."),
        ]
        for k in range(1, n_steps + 1):
            blueprint.append((
                f"STEP-{k:02d}", framings[k % len(framings)], cameras[k % len(cameras)],
                f"Bước {k}: thao tác thứ {k} để thực hiện {topic}, rõ tay, rõ dụng cụ",
                T(f"Bước {k}, làm thế này.", f"Step {k}: do this."),
                T(f"BƯỚC {k}", f"STEP {k}"),
                f"Tutorial shot in {env}: {char} performing step {k} of {prod}, tools and materials clearly visible. Style: {cam_style}",
                f"Steady camera in {env}: {char} performs step {k} of {prod} slowly and clearly, hands never leaving the frame.",
            ))
        blueprint.append((
            "RESULT-CTA", "MEDIUM / HERO", "push 1.00>1.10",
            f"Kết quả hoàn chỉnh của {topic}, mời lưu video và làm theo",
            T("Lưu video lại để làm theo nhé!", "Save this video and try it yourself!"),
            T("LƯU LẠI ĐỂ LÀM THEO", "SAVE IT · TRY IT"),
            f"Final hero shot in {env}: {char} presenting the finished {prod}. Style: {cam_style}",
            f"Camera pushes in gently on the finished {prod} in {env}.",
        ))
    elif genre == "viral-url-clone":
        blueprint = [
            ("HOOK-CLONE", "CLOSE-UP / POV", "push 1.02>1.14",
             f"Tái tạo hook của video mẫu với {topic}: cùng nhịp, cùng kiểu mở đầu",
             T(f"Khoan lướt, xem {topic} làm được gì nè!", f"Wait, look what {topic} can do!"),
             f"{title[:28]}",
             f"Close-up POV shot in {env}: {prod} in the same opening composition as the reference video. Style: {cam_style}",
             f"Camera pushes in (1.02x to 1.14x) on {prod} in {env}, matching the rhythm of the reference opening."),
            ("BUILD-UP", "MEDIUM / POV", "pan right 6%",
             "Phần thân theo đúng cấu trúc của video mẫu: diễn biến, tăng dần sự tò mò",
             T("Và mọi chuyện bắt đầu từ đây.", "And this is where it starts."),
             T("DIỄN BIẾN", "WHAT HAPPENS"),
             f"Medium shot in {env}: {char} with {prod}, the story building up as in the reference video. Style: {cam_style}",
             f"Camera pans right following {char} and {prod} in {env}, natural continuous motion."),
            ("PAYOFF", "CLOSE-UP / DETAIL", "push 1.00>1.12",
             f"Khoảnh khắc đáp án của video mẫu, thay bằng điểm mạnh nhất của {topic}",
             T("Đây chính là khoảnh khắc đáng xem nhất.", "This is the moment worth waiting for."),
             T("KHOẢNH KHẮC ĐÁNG XEM", "THE PAYOFF"),
             f"Close-up shot in {env}: the strongest moment of {prod}, clear and satisfying. Style: {cam_style}",
             f"Camera pushes in on the payoff moment of {prod} in {env}, realistic physics."),
            cta_close,
        ]
    else:
        # Generic frame for any topic (freeform without a script, or a genre without its own frame)
        blueprint = [
            ("HOOK", "CLOSE-UP / POV", "push 1.02>1.14",
             f"Mở bằng khoảnh khắc gây chú ý nhất liên quan tới {topic} ngay giây đầu tiên",
             T(f"Khoan lướt, điều này về {topic} sẽ làm bạn bất ngờ!", f"Wait, this about {topic} will surprise you!"),
             T(f"{title[:24]} · XEM NGAY", f"{title[:24]} · WATCH THIS"),
             f"Close-up POV shot in {env}: the most striking moment involving {prod}, high visual contrast. Style: {cam_style}",
             f"Camera pushes in (1.02x to 1.14x) on {prod} in {env}, realistic textures and natural motion."),
            ("CONTEXT", "MEDIUM / POV", "pan left 6%",
             f"Bối cảnh: người xem đang ở đâu, cần gì, vì sao {topic} đáng quan tâm",
             T("Ai cũng từng ở trong tình huống này.", "We have all been here."),
             T("BẠN CÓ THẤY QUEN?", "SOUND FAMILIAR?"),
             f"Medium POV shot in {env}: {char} in the everyday situation where {prod} matters. Style: {cam_style}",
             f"Camera pans left in {env} following {char} through the everyday situation."),
            ("REVEAL", "CLOSE-UP / HERO", "push 1.00>1.10",
             f"Giới thiệu {topic} rõ nét, đúng hình dáng và màu sắc thật",
             T(f"Và đây là {topic}.", f"And this is {topic}."),
             f"{title[:28]}",
             f"Crisp close-up hero shot in {env}: {char} presenting {prod} clearly in natural daylight. Style: {cam_style}",
             f"Smooth camera push-in (1.00x to 1.10x) as {char} presents {prod} toward the lens in {env}."),
            ("DETAIL", "CLOSE-UP / MACRO", "pull 1.10>1.00",
             f"Cận cảnh chi tiết hoặc điểm khác biệt đáng nhớ nhất của {topic}",
             T("Chi tiết này mới là điều đáng nói.", "This detail is what really matters."),
             T("CHI TIẾT ĐÁNG NHỚ", "THE DETAIL THAT MATTERS"),
             f"Extreme macro close-up in {env}: the most memorable detail of {prod}, crisp texture. Style: {cam_style}",
             f"Macro camera slowly pulls back (1.10x to 1.00x) from the key detail of {prod} in {env}."),
            ("EXPERIENCE", "MEDIUM / POV", "pan right 6%",
             f"Trải nghiệm {topic} trong tình huống thực tế, cảm xúc tự nhiên",
             T("Trải nghiệm thật thì cảm giác thế này.", "This is how it feels in real life."),
             T("TRẢI NGHIỆM THỰC TẾ", "REAL EXPERIENCE"),
             f"Medium POV shot in {env}: {char} experiencing {prod} naturally, genuine reaction. Style: {cam_style}",
             f"Camera glides right with {char} experiencing {prod} in {env}, one continuous natural motion."),
            cta_close,
        ]

    # Scale the blueprint dynamically to match the exact requested `scene_count`
    for i in range(scene_count):
        s_num = i + 1
        if scene_count == 1:
            bp = blueprint[0]
        elif i == scene_count - 1:
            bp = blueprint[-1]
        else:
            # Map index proportionally across the blueprint
            bp_idx = min(len(blueprint) - 2, int(round(i * (len(blueprint) - 1) / max(scene_count - 1, 1))))
            bp = blueprint[bp_idx]
            # If user requested more scenes than blueprint length, vary the camera & angle on extra demo beats
            if i >= len(blueprint) - 1:
                bp = blueprint[(i % (len(blueprint) - 2)) + 1]

        phase, frm, cam, desc_vi, vo_vi, ost, img_p, vid_p = bp
        trans = "–" if i == 0 else transitions[i % len(transitions)]
        vo_tagged = vo_vi if ("[" in vo_vi and "]" in vo_vi) else f"{expressive_tags[i % len(expressive_tags)]} {vo_vi}"
        img_locked = img_p if img_p.startswith("[CONSISTENCY LOCK:") else f"{consistency_lock}{img_p}"
        vid_locked = vid_p if vid_p.startswith("[CONSISTENCY LOCK:") else f"{consistency_lock}{vid_p}"

        scenes.append({
            "scene_order": s_num,
            "phase_label": phase,
            "duration_sec": avg_dur,
            "framing": frm,
            "camera_move": cam,
            "transition_type": trans,
            "description_vi": desc_vi,
            "voiceover_vi": vo_tagged,
            "on_screen_text": ost,
            "image_prompt": img_locked,
            "video_prompt": f"{vid_locked} Target duration: {avg_dur:.1f}s.",
        })

    return scenes
