"""Multi-Genre Video Templates & Dynamic Scene Builder Engine.

Allows creating ANY type of video with ANY number of scenes (1 to 30+ scenes),
any aspect ratio (9:16, 16:9, 1:1, 4:3, 3:4), and any target duration (5s to 120s).
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional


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
        "name": "🔥 Phong Cách Kênh Ngoại Triệu View (3–4 Cảnh Đảo Ngược: Kết Quả → Quá Trình)",
        "default_scenes": 4,
        "default_duration": 13.0,
        "default_ratio": "9:16",
        "description": "Mở màn bằng thành quả đẹp hoàn hảo (0-4s) -> Cận cảnh Macro bề mặt -> Cận cảnh thao tác vật lý ASMR -> Kéo 1 đường biến đổi Trước/Sau.",
    },
    {
        "id": "product-demo",
        "name": "🛒 Review & Demo Sản Phẩm Bán Hàng (TikTok Shop / Affiliate)",
        "default_scenes": 6,
        "default_duration": 24.0,
        "default_ratio": "9:16",
        "description": "Cấu trúc Hook nỗi đau -> Cơ chế sản phẩm -> Demo thực tế -> Kiểm chứng -> Kêu gọi hành động. Tùy chọn 3, 5, 6, 8 hoặc 12 cảnh.",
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


def build_default_style_bible(topic: str, genre: str, aspect_ratio: str) -> Dict[str, str]:
    """Generate a smart default Visual Continuity Bible for any topic and genre."""
    orient = "9:16 vertical portrait" if aspect_ratio == "9:16" else (
        "16:9 widescreen cinematic" if aspect_ratio == "16:9" else f"{aspect_ratio} format"
    )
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
            "product_anchor": f"{topic} creating an ultra-glossy, mirror-reflective finish on the surface",
            "environment_anchor": "relatable bright Southeast Asian / Vietnamese residential room with natural window light, wooden furniture, and realistic floor/wall textures",
            "character_anchor": "a skilled worker or homeowner's hands applying and leveling the product smoothly",
            "camera_style": f"{orient} handheld smartphone POV aesthetic (iPhone 16 Pro 4K), realistic fluid and mirror reflection physics",
        }
    return {
        "product_anchor": f"high-detail authentic {topic} with consistent shape, color, and packaging",
        "environment_anchor": "bright modern Vietnamese home interior with clean surfaces and soft natural daylight",
        "character_anchor": "a young Vietnamese creator's clean hands interacting naturally with the subject",
        "camera_style": f"{orient} short-form video, crisp smartphone camera aesthetic (4K 60fps), natural indoor lighting, realistic physics",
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
    env = bible.get("environment_anchor", "bright modern interior")
    char = bible.get("character_anchor", "creator's hands")
    cam_style = bible.get("camera_style", f"{aspect_ratio} high-definition video")

    user_lines = _parse_user_script_lines(custom_script)
    if user_lines:
        scene_count = len(user_lines)
    scene_count = max(1, min(35, int(scene_count)))

    avg_dur = round(max(1.5, float(target_duration) / scene_count), 2)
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
                "on_screen_text": f"CẢNH {s_num:02d} · {topic.upper()[:24]}",
                "image_prompt": img_p,
                "video_prompt": vid_p,
            })
        return scenes

    # Genre-specific dynamic blueprints that scale cleanly to ANY scene_count (1..30)
    if genre == "ai-reverse-loop":
        blueprint = [
            ("HOOK-RESULT", "WIDE / POV TILT-DOWN", "push 1.00>1.16",
             f"Mở cửa bước vào không gian {topic} đã hoàn thiện đẹp bóng loáng như gương, phản chiếu ánh sáng cửa sổ chân thực",
             f"Bạn có muốn một không gian với {topic} đẹp bóng loáng cỡ này không?",
             f"{topic.upper()} · ĐẸP NHƯ GƯƠNG",
             f"Handheld eye-level POV shot walking through a wooden doorway into {env}, revealing the finished result of {prod} gleaming with a mirror-like reflection of the window light. Style: {cam_style}",
             f"Camera performs a smooth handheld push-in (1.00x to 1.16x) while tilting downward toward the glossy surface of {prod} in {env}, highlighting crisp window reflections."),
            ("MACRO-DETAIL", "CLOSE-UP / MACRO", "pull 1.10>1.00",
             f"Cận cảnh Macro sát bề mặt hoàn thiện của {topic}, soi rõ độ bóng, kết cấu mịn và độ sạch không tì vết",
             f"Nhìn cận cảnh bề mặt này xem, vừa sạch vừa sáng bóng không một vết gợn.",
             "CẬN CẢNH ĐỘ BÓNG HOÀN HẢO",
             f"Extreme macro top-down close-up shot of the finished surface of {prod} in {env}, showing fine texture granules and a crystal-clear specular light reflection. Style: {cam_style}",
             f"Macro camera slowly pulls back (1.10x to 1.00x) and pans across the glossy surface of {prod}, light reflections gliding smoothly across the texture."),
            ("PROCESS-POUR", "CLOSE-UP / LOW-ANGLE", "push 1.00>1.12",
             f"Quay ngược về quá trình thực hiện: Cận cảnh đổ/thả hoặc kích hoạt {topic} trực tiếp trên bề mặt thô ban đầu (ASMR thị giác)",
             f"Bí quyết nằm ở bước sử dụng {topic} cực kỳ đơn giản ngay tại nhà này đây.",
             "QUÁ TRÌNH THỰC HIỆN ĐƠN GIẢN",
             f"Low-angle close-up in the exact same room ({env}): {char} applying or pouring {prod} onto the raw untreated surface, rich physical texture and contrast. Style: {cam_style}",
             f"Camera pushes in slightly (1.00x to 1.12x) as {char} pours/applies {prod} onto the surface with satisfying fluid/material physics in {env}."),
            ("SWIPE-COMPARE", "MEDIUM / SPLIT-ACTION", "pan down 6%",
             f"Kéo một đường dứt khoát biến đổi bề mặt: Một nửa bên trái đã hoàn thiện sáng bóng nhờ {topic}, nửa bên phải vẫn là bề mặt cũ",
             f"Chỉ một lượt kéo là khác biệt hoàn toàn, bấm vào giỏ hàng hoặc bình luận để xem chi tiết nhé!",
             "BIẾN ĐỔI TRƯỚC & SAU TRONG 1 LƯỢT",
             f"Medium low-angle shot in {env}: {char} gliding a tool/mop with {prod} across the surface; the left half is gleaming and finished while the right half is raw untreated surface. Style: {cam_style}",
             f"Smooth continuous motion in {env}: {char} pushes the applicator/mop across the surface, transforming the raw right side into the gleaming finished left side in real time."),
        ]
    elif genre == "food-fnb":
        blueprint = [
            ("HOOK-MONEYSHOT", "CLOSE-UP / MACRO", "push 1.02>1.16",
             f"Cận cảnh Money Shot hấp dẫn nhất của {topic}: nước sốt sánh mịn chảy tràn / khói thơm bốc lên dưới ánh nắng",
             f"Nhìn lớp sốt sóng sánh của món {topic} này thì sao mà kìm lòng nổi!",
             f"{topic.upper()} · NGON KHÓ CƯỠNG",
             f"Extreme macro money-shot of {prod} in {env}: glistening sauce pouring in slow motion with delicate steam rising against warm backlight. Style: {cam_style}",
             f"High-speed macro camera pushes in as rich glossy sauce pours over {prod}, steam curling upward naturally."),
            ("INGREDIENTS", "MEDIUM / TABLETOP", "pan right 6%",
             f"Nguyên liệu tươi ngon chuẩn bị cho món {topic} đặt trên bàn gỗ ấm cúng",
             f"Từng nguyên liệu đều được chọn lọc tươi mới mỗi ngày.",
             "NGUYÊN LIỆU TƯƠI MỚI 100%",
             f"Top-down tabletop shot in {env}: fresh vibrant ingredients for {prod} arranged artfully with {char}. Style: {cam_style}",
             f"Camera pans smoothly right across the fresh ingredients as {char} preps {prod} on the wooden board."),
            ("COOKING-ACTION", "CLOSE-UP / MACRO", "push 1.00>1.12",
             f"Khoảnh khắc chế biến / pha chế {topic} sôi động với hiệu ứng thị giác và âm thanh ASMR",
             f"Chế biến chuẩn vị để giữ trọn độ giòn ngon và hương thơm đặc trưng.",
             "CHẾ BIẾN TẠI CHỖ · CHUẨN VỊ",
             f"Close-up action shot in {env}: {char} cooking/crafting {prod} with sizzling texture and dynamic motion. Style: {cam_style}",
             f"Dynamic close-up camera captures {char} finishing {prod} with realistic sizzle, droplets, and rising aroma."),
            ("TASTE-REVEAL", "MEDIUM / POV", "pull 1.10>1.00",
             f"Cận cảnh thưởng thức / cắt mở bên trong món {topic} đầy đặn, hấp dẫn",
             f"Cắn một miếng là cảm nhận ngay vị ngon đậm đà tan trong miệng.",
             "ĐẬM ĐÀ · ĐẦY ĐẶN",
             f"Close-up POV shot in {env}: {char} lifting a bite/piece of {prod} toward the camera lens, showing rich interior texture. Style: {cam_style}",
             f"Camera pulls back slightly as {char} lifts the fresh {prod} toward the lens, showcasing its irresistible texture."),
            ("CTA-LOCATION", "WIDE / HERO", "push 1.00>1.10",
             f"Toàn cảnh bàn ăn / sản phẩm {topic} hoàn chỉnh kèm lời mời đặt hàng hoặc ghé quán",
             f"Đặt ngay hôm nay hoặc ghé trải nghiệm trực tiếp để nhận ưu đãi nhé!",
             "ĐẶT NGAY HÔM NAY",
             f"Hero tabletop portrait of the complete {prod} setup in {env}, warm inviting atmosphere. Style: {cam_style}",
             f"Gentle push-in on the hero presentation of {prod} in {env} with warm natural lighting."),
        ]
    elif genre == "cinematic-story":
        blueprint = [
            ("OPENING-WORLD", "WIDE / ESTABLISHING", "push 1.00>1.12",
             f"Toàn cảnh mở màn thế giới điện ảnh của {topic} với ánh sáng và không khí ấn tượng",
             f"Trong một không gian nơi {topic} bắt đầu câu chuyện...",
             f"{topic.upper()}",
             f"Cinematic wide establishing shot of {env} featuring {prod}, dramatic volumetric lighting and atmospheric depth. Style: {cam_style}",
             f"Slow cinematic crane push-in through {env}, revealing {prod} under dramatic lighting."),
            ("CHARACTER-INTRO", "MEDIUM / PORTRAIT", "pan right 6%",
             f"Nhân vật chính xuất hiện tương tác với {topic}, biểu cảm có chiều sâu",
             f"Mọi thứ thay đổi kể từ khoảnh khắc phát hiện ra điều đặc biệt này.",
             "KHOẢNH KHẮC KHỞI ĐẦU",
             f"Medium cinematic shot in {env}: {char} discovering and interacting with {prod}, shallow depth of field. Style: {cam_style}",
             f"Camera tracks gently to the right as {char} reaches toward {prod} with natural expressive movement."),
            ("TURNING-POINT", "CLOSE-UP / MACRO", "push 1.02>1.16",
             f"Cận cảnh chi tiết cao trào xoay quanh {topic}",
             f"Từng chi tiết nhỏ đều ẩn chứa một sức mạnh bất ngờ.",
             "ĐIỂM BÙNG NỔ",
             f"Extreme close-up cinematic shot of {prod} held by {char} in {env}, intricate reflections and dramatic rim light. Style: {cam_style}",
             f"Tight focus push-in on {prod} as light shifts dynamically across the frame."),
            ("CLIMAX-ACTION", "WIDE / DYNAMIC", "pull 1.12>1.00",
             f"Cảnh hành động / biến đổi cao trào nhất của câu chuyện {topic}",
             f"Và đây chính là khoảnh khắc ấn tượng nhất mà ai cũng chờ đợi.",
             "CAO TRÀO ẤN TƯỢNG",
             f"Dynamic wide-angle cinematic shot in {env}: {char} and {prod} in full motion at the climax of the scene. Style: {cam_style}",
             f"Smooth sweeping camera pull-back capturing the full transformation of {prod} in {env}."),
            ("ENDING-RESONANCE", "MEDIUM / HERO", "push 1.00>1.08",
             f"Khung hình kết thúc lắng đọng, khắc sâu hình ảnh {topic}",
             f"Một dấu ấn khó quên cho bất kỳ ai từng chứng kiến.",
             "DẤU ẤN TRỌN VẸN",
             f"Final hero shot of {prod} and {char} in {env}, warm golden-hour lighting and balanced composition. Style: {cam_style}",
             f"Gentle slow push-in to a poised final frame of {prod} in {env}."),
        ]
    else:
        # Flexible Product Demo / Tutorial / General Blueprint
        blueprint = [
            ("HOOK-BEFORE", "CLOSE-UP / MACRO", "push 1.02>1.14",
             f"Cận cảnh vấn đề / vết bẩn / sự bất tiện trước khi dùng {topic} gây chú ý ngay giây đầu tiên",
             f"Đừng xử lý theo cách cũ nếu bạn vẫn đang gặp tình trạng bất tiện thế này,",
             "CÁCH CŨ VẪN BẤT TIỆN?",
             f"High-angle close-up POV shot in {env}: showing the messy before-state problem before using {prod}, high visual contrast. Style: {cam_style}",
             f"Camera pushes in (1.02x to 1.14x) on the messy problem state in {env}, realistic physical textures."),
            ("HOOK-AFTER", "CLOSE-UP / MACRO", "pull 1.10>1.00",
             f"Cùng góc máy đó: Kéo 1 đường / sử dụng {topic} tới đâu giải quyết sạch gọn tới đó trong 1.5 giây",
             f"chỉ cần một bước với {topic} này là thấy ngay sự khác biệt!",
             "1 BƯỚC · KHÁC BIỆT NGAY",
             f"Exact matched-frame close-up in {env}: {prod} gliding across the problem area, leaving a spotless gleaming result behind it. Style: {cam_style}",
             f"Locked camera perspective in {env}: {prod} moves smoothly across the frame, instantly transforming the surface clean."),
            ("PAIN-POINT", "MEDIUM / POV", "pan left 6%",
             f"Diễn tả nỗi đau thực tế khi dùng các giải pháp thông thường kém hiệu quả, tốn thời gian",
             f"Bình thường mỗi lần dọn dẹp vừa tốn công sức vừa mất nhiều thời gian.",
             "TỐN THỜI GIAN & CÔNG SỨC",
             f"Medium POV shot in {env}: {char} dealing with the bulky, inconvenient old method. Style: {cam_style}",
             f"Camera pans left in {env} as {char} struggles with the old inconvenient method."),
            ("PRODUCT-HERO", "CLOSE-UP / HERO", "push 1.00>1.10",
             f"Cận cảnh giới thiệu {topic} rõ nét trên tay kèm thiết kế thông minh, nhỏ gọn",
             f"Từ ngày chuyển qua dùng {topic} này thì mọi việc nhẹ nhàng hơn hẳn.",
             f"{topic.upper()[:28]}",
             f"Crisp close-up product hero shot in {env}: {char} holding {prod} clearly in natural daylight. Style: {cam_style}",
             f"Smooth camera push-in (1.00x to 1.10x) as {char} presents {prod} toward the lens in {env}."),
            ("MECHANISM-REHOOK", "CLOSE-UP / MACRO", "push 1.02>1.14",
             f"Khoảnh khắc cơ chế đặc biệt nhất của {topic} hoạt động (tự tan / sủi bọt / kích hoạt tức thì)",
             f"Cơ chế thông minh giúp phát huy tác dụng chỉ sau vài giây mà cực kỳ an toàn.",
             "CƠ CHẾ THÔNG MINH · TỨC THÌ",
             f"Extreme macro shot in {env}: {char} activating/dissolving {prod} with vivid micro-bubbles and realistic physics. Style: {cam_style}",
             f"High-detail macro motion in {env}: {prod} activates/dissolves rapidly with realistic physical dynamics."),
            ("DEMO-ACTION", "MEDIUM / POV", "pan right 6%",
             f"Thao tác sử dụng {topic} thực tế mượt mà, giải quyết triệt để vấn đề ngay trước ống kính",
             f"Thao tác nhẹ nhàng tới đâu là bề mặt sạch sáng và gọn gàng tới đó.",
             "HIỆU QUẢ TRỰC QUAN",
             f"Top-down POV action shot in {env}: {char} using {prod} smoothly across the surface with visible transformation. Style: {cam_style}",
             f"Camera glides with the action in {env} as {prod} effortlessly completes the task in one continuous pass."),
            ("PROOF-TEST", "CLOSE-UP / MACRO", "push 1.00>1.12",
             f"Kiểm chứng độ sạch / chất lượng hoàn hảo sau khi dùng {topic} dưới ánh sáng tự nhiên",
             f"Kiểm chứng trực tiếp tại chỗ cho mọi người xem: sạch bong và khô thoáng!",
             "KIỂM CHỨNG THỰC TẾ 100%",
             f"Close-up verification shot in {env}: {char} testing the pristine finished surface after using {prod}. Style: {cam_style}",
             f"Camera pushes in as {char} wipes/tests the gleaming surface in {env}, proving a spotless result."),
            ("CTA-CLOSE", "MEDIUM / HERO", "push 1.00>1.10",
             f"Cầm {topic} trước không gian hoàn thiện sạch đẹp, chỉ hướng giỏ hàng / kêu gọi hành động",
             f"Dùng cực kỳ tiết kiệm, mình để sẵn ở giỏ hàng góc trái cho cả nhà tham khảo nha!",
             "THAM KHẢO NGAY GIỎ HÀNG",
             f"Medium hero CTA shot in {env}: {char} holding {prod} in front of the pristine finished background, gesturing toward the bottom-left cart zone. Style: {cam_style}",
             f"Camera pushes in gently on {prod} held in focus against the sparkling clean background in {env}."),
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
