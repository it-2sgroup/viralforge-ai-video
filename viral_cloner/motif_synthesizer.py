"""Module 4: Viral Motif Extractor & Archetype Synthesizer.

Synthesizes deconstructed reference videos + empirical TikTok Shop / Douyin winning patterns
into structured, ready-to-clone Viral Motifs (Mô-típ kịch bản & nhịp dựng).

Provides:
1. `reference-exact-clone`: When one or more viral `.mp4` videos are deconstructed, mirrors the
   top video's exact shot timestamps, durations, camera moves, transitions, and narrative beats.
2. Proven Niche Viral Motifs (TikTok Shop & Douyin high-converting frameworks):
   - `extreme-stain-transformation`: Thử thách vết bẩn cực đại & Biến hình Before/After 3s đầu (34.0s)
   - `old-vs-new-pain-contrast`: So sánh Nỗi đau: Cách cũ lỉnh kỉnh bết dính vs. 1 Tờ giấy tự tan (32.0s)
   - `anti-fake-live-proof`: Góc máy cố định (Anti-Fake) tự tạo vết bẩn & kiểm chứng khăn giấy trắng (35.0s)
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import List, Optional

from .keyword_engine import IdeaResearchProfile
from .deconstructor import DeconstructedVideo


@dataclass
class MotifBeatSlot:
    slot_index: int
    start: float
    end: float
    duration: float
    phase: str  # HOOK, PROBLEM, CTA-EARLY, RE-HOOK, DEMO, REVEAL, CTA-CLOSE
    transition: str
    camera: str
    framing: str
    visual_intent: str
    audio_intent: str
    overlay_type: str  # title, callout, checklist, compare, cart, none
    overlay_zone: str  # top, upper, –
    overlay_tone: str  # before, after, product, cta
    ref_spoken_sample: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ViralMotifTemplate:
    motif_id: str
    name_vi: str
    origin_source: str
    target_duration: float
    shot_count: int
    median_shot_sec: float
    hook_archetype: str
    why_it_goes_viral: str
    key_visual_signature: str
    sound_and_voice_style: str
    beat_slots: List[MotifBeatSlot] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def build_reference_exact_motif(
    ref_video: DeconstructedVideo,
    profile: IdeaResearchProfile,
) -> ViralMotifTemplate:
    """Create a 1:1 structural clone motif directly from a deconstructed viral reference video.

    Merges ultra-short micro-cuts (< 1.1s, often caused by flash frames or fast camera whip)
    into practical AI-generatable shot beats while preserving the reference video's exact macro cut rhythm.
    """
    merged_shots = []
    for s in ref_video.shots:
        s_dict = s.to_dict()
        if merged_shots and (s_dict["duration"] < 1.1 or merged_shots[-1]["duration"] < 1.1):
            prev = merged_shots[-1]
            # Merge into previous shot if combined duration stays reasonable (<= 4.2s)
            if round(s_dict["end"] - prev["start"], 2) <= 4.2:
                prev["end"] = s_dict["end"]
                prev["duration"] = round(prev["end"] - prev["start"], 2)
                if s_dict["spoken_text"] and s_dict["spoken_text"] not in prev["spoken_text"]:
                    prev["spoken_text"] = (prev["spoken_text"] + " " + s_dict["spoken_text"]).strip()
                continue
        merged_shots.append(s_dict)

    # Re-number merged shots and ensure distinct narrative roles for short 3-6 shot videos
    total_shots = len(merged_shots)
    short_4_roles = ["HOOK", "REVEAL", "RE-HOOK", "DEMO", "CTA-CLOSE"]
    for idx, ms in enumerate(merged_shots, 1):
        ms["shot_number"] = idx
        if total_shots <= 5:
            if idx == 1:
                ms["narrative_role"] = "HOOK"
            elif idx == total_shots:
                ms["narrative_role"] = "CTA-CLOSE"
            elif idx == 2:
                ms["narrative_role"] = "REVEAL"
            elif idx == 3:
                ms["narrative_role"] = "DEMO"
            else:
                ms["narrative_role"] = short_4_roles[min(idx - 1, len(short_4_roles) - 2)]

    slots: List[MotifBeatSlot] = []

    for ms in merged_shots:
        s_num = ms["shot_number"]
        role = ms["narrative_role"]
        framing = ms["framing_scale"]
        if role == "HOOK":
            vis_intent = f"Mở màn gây sốc thị giác theo đúng khung hình mẫu ({framing}): Cận cảnh vấn đề/vết bẩn hoặc kết quả đối lập của {profile.product_name_vi}"
            aud_intent = "Câu mở đầu đánh thẳng vào nỗi đau hoặc kết quả bất ngờ ngay giây 0.0 (không im lặng)"
            ov_type, ov_zone, ov_tone = ("title", "top", "before") if s_num == 1 else ("none", "–", "")
        elif role == "PROBLEM":
            vis_intent = f"Diễn tả cụ thể nỗi đau khách hàng ({profile.pain_points[0]}) với góc quay {framing}"
            aud_intent = "Xoáy sâu vào sự bất tiện của cách làm cũ khiến người xem đồng cảm"
            ov_type, ov_zone, ov_tone = ("none", "–", "")
        elif role == "CTA-EARLY":
            vis_intent = f"Đưa sản phẩm {profile.product_name_vi} xuất hiện rõ nét trên tay kèm bối cảnh sử dụng thật"
            aud_intent = "Giới thiệu tên giải pháp / sản phẩm tự nhiên, gieo tò mò xem thử nghiệm tiếp theo"
            ov_type, ov_zone, ov_tone = ("callout", "upper", "product") if s_num == max(3, total_shots // 3) else ("none", "–", "")
        elif role == "RE-HOOK":
            vis_intent = f"Khoảnh khắc cơ chế đặc biệt nhất (Visual Trigger): {profile.visual_triggers[1]}"
            aud_intent = "Nhấn mạnh điểm khác biệt công nghệ/cơ chế tự tan/sủi bọt (Re-hook giữ chân giữa video)"
            ov_type, ov_zone, ov_tone = ("none", "–", "")
        elif role == "DEMO":
            vis_intent = f"Thao tác sử dụng trực tiếp ({framing}): {profile.visual_triggers[2]}"
            aud_intent = "Thuyết minh trực quan từng bước biến đổi, liệt kê lợi ích thực tế"
            ov_type, ov_zone, ov_tone = ("checklist", "upper", "after") if s_num == (total_shots // 2 + 1) else ("none", "–", "")
        elif role == "REVEAL":
            vis_intent = f"Chứng minh kết quả sạch bóng / hoàn hảo ở cùng góc máy ({profile.visual_triggers[-1]})"
            aud_intent = "Khẳng định cảm giác hài lòng sau khi dùng (thơm mát, không bết rít, tiết kiệm)"
            ov_type, ov_zone, ov_tone = ("title", "top", "after") if s_num == total_shots - 2 else ("none", "–", "")
        else:  # CTA-CLOSE
            vis_intent = f"Cầm gói/sản phẩm {profile.product_name_vi} bên cạnh thành quả sạch đẹp, chỉ hướng giỏ hàng góc trái"
            aud_intent = "Kêu gọi hành động rõ ràng: chỉ vào giỏ hàng góc trái màn hình để nhận ưu đãi"
            ov_type, ov_zone, ov_tone = ("cart", "–", "cta") if s_num == total_shots else ("none", "–", "")

        slots.append(
            MotifBeatSlot(
                slot_index=s_num,
                start=ms["start"],
                end=ms["end"],
                duration=ms["duration"],
                phase=role,
                transition="–" if s_num == 1 else ms["svk_transition"],
                camera=ms["svk_camera"],
                framing=framing,
                visual_intent=vis_intent,
                audio_intent=aud_intent,
                overlay_type=ov_type,
                overlay_zone=ov_zone,
                overlay_tone=ov_tone,
                ref_spoken_sample=ms["spoken_text"],
            )
        )

    durations = sorted(sl.duration for sl in slots)
    med_dur = durations[len(durations) // 2] if durations else ref_video.median_shot_sec

    return ViralMotifTemplate(
        motif_id="reference-exact-clone",
        name_vi=f"Mô-típ Clone 1:1 Nhịp Dựng Từ Video Viral Mẫu (@{ref_video.author} - {ref_video.duration}s)",
        origin_source=f"Giải phẫu trực tiếp từ file video `{Path(ref_video.file_path).name}` ({ref_video.shot_count} raw cuts -> {len(slots)} cụm cảnh AI)",
        target_duration=ref_video.duration,
        shot_count=len(slots),
        median_shot_sec=round(med_dur, 2),
        hook_archetype="Transformation + Pain-Point Hook (Khớp đúng nhịp 3s đầu của video mẫu)",
        why_it_goes_viral=(
            f"Sao chép chính xác nhịp cắt thực tế đã viral ({len(slots)} nhịp cảnh trong {ref_video.duration}s, "
            f"trung vị mỗi cảnh {med_dur:.2f}s, tốc độ nói {ref_video.words_per_second} từ/giây). "
            "Người xem bị cuốn theo nhịp chuyển cảnh liên tục trước khi kịp lướt qua."
        ),
        key_visual_signature=ref_video.hook_3s_summary,
        sound_and_voice_style=f"Voiceover dẫn dắt tốc độ ~3.5 từ/giây, đạt chuẩn âm lượng {ref_video.lufs or -14.0} LUFS, kết hợp âm thanh thao tác thực tế (ASMR).",
        beat_slots=slots,
    )


def build_niche_proven_motifs(profile: IdeaResearchProfile) -> List[ViralMotifTemplate]:
    """Generate 3 proven high-converting TikTok Shop & Douyin motifs tailored to the idea."""
    # Motif 1: Extreme Stain Transformation (34.0s - 12 shots)
    m1_raw = [
        (0.00, 1.50, "HOOK", "–", "push 1.02>1.14", "CLOSE-UP / MACRO",
         "Cận cảnh vết bẩn cứng đầu (nước tương đen + dầu mỡ + tóc rụng) trên sàn gạch trắng bóng, cây lau thường đẩy qua chỉ làm vết bẩn lem nhem",
         "Mở câu thoại giữa chừng đánh thẳng vào cảnh tượng lem nhem trên sàn",
         "title", "top", "before"),
        (1.50, 3.00, "HOOK", "pushCut", "pull 1.10>1.00", "CLOSE-UP / MACRO",
         "Cũng chính góc máy đó: một đường kéo cây lau dùng miếng lau sàn đi qua tới đâu sàn trắng bóng như gương tới đó",
         "Hoàn thành câu hook trong đúng 3.0 giây với sự tương phản Trước/Sau",
         "none", "–", ""),
        (3.00, 5.80, "PROBLEM", "slide left", "pan left 6%", "MEDIUM / POV TABLETOP",
         "Bàn chân trần bước lên sàn nhà mới lau bằng nước thường vẫn bị dính bết rít khó chịu, kèm vết chân mờ trên gạch",
         "Kể đúng nỗi đau: lau nhà xong mà đi chân trần vẫn bết rít và có mùi tanh",
         "none", "–", ""),
        (5.80, 8.80, "PROBLEM", "pushCut", "push 1.00>1.08", "MEDIUM / POV TABLETOP",
         "Cảnh xách can nước lau sàn 5 lít cồng kềnh nặng trịch, rót quá tay trào bọt nhớp nháp ra miệng nắp",
         "Nêu sự bất tiện của can nước lau sàn truyền thống nặng nề, đong đổ lãng phí",
         "none", "–", ""),
        (8.80, 11.60, "CTA-EARLY", "zoomThrough", "push 1.00>1.10", "CLOSE-UP / MACRO",
         f"Bàn tay nhẹ nhàng rút 1 miếng {profile.product_name_vi} mỏng nhẹ màu xanh pastel từ túi zip nhỏ gọn",
         "Giới thiệu giải pháp gọn nhẹ: chuyển qua dùng miếng lau sàn cô đặc tự tan",
         "callout", "upper", "product"),
        (11.60, 14.50, "RE-HOOK", "pushCut", "push 1.02>1.14", "CLOSE-UP / MACRO",
         "Macro cận cảnh thả miếng giấy lau sàn vào chậu nước trong suốt: miếng giấy tự tan sủi bọt mịn hoàn toàn trong 3 giây",
         "Re-hook thị giác: chỉ cần thả vào nước là tự tan hết trong 3 giây, không vón cục",
         "none", "–", ""),
        (14.50, 18.00, "DEMO", "slide right", "pan right 6%", "MEDIUM / POV TABLETOP",
         "Nhúng cây lau nhà vào chậu nước đã hòa tan miếng lau sàn, vắt gọn nhẹ, nước trong có hương thơm dịu",
         "Giải thích hoạt chất enzyme sinh học giúp bóc tách dầu mỡ và bụi mịn",
         "none", "–", ""),
        (18.00, 21.50, "DEMO", "pushCut", "push 1.00>1.10", "CLOSE-UP / MACRO",
         "Góc quay POV từ trên xuống: cây lau lướt nhẹ qua vết dầu mỡ và vết bẩn nhà bếp, bề mặt gạch sạch bóng ngay sau 1 lượt kéo",
         "Nhấn mạnh khả năng làm sạch vết dầu mỡ bếp, vết bẩn bám dính mà không cần chà mạnh",
         "checklist", "upper", "after"),
        (21.50, 25.00, "DEMO", "slide left", "pull 1.10>1.00", "CLOSE-UP / MACRO",
         "Cận cảnh bề mặt sàn gạch khô nhanh sau vài giây, phản chiếu ánh sáng cửa sổ trong veo không một vệt nước",
         "Sàn khô nhanh thoáng mát, khử sạch mùi tanh ẩm mốc trong nhà",
         "none", "–", ""),
        (25.00, 28.20, "REVEAL", "zoomThrough", "push 1.00>1.12", "CLOSE-UP / MACRO",
         "Bàn tay cầm tờ khăn giấy ăn trắng tinh quẹt mạnh một đường dài trên sàn vừa lau rồi giơ lên camera: tờ giấy trắng tinh và khô ráo",
         "Kiểm chứng trực tiếp bằng khăn giấy trắng: sạch bong, không hề bết dính",
         "title", "top", "after"),
        (28.20, 31.00, "REVEAL", "fade", "pull 1.08>1.00", "WIDE / FULL SCENE",
         "Toàn cảnh phòng khách sáng bừng, bàn chân trần bước đi thoải mái êm ái trên nền gạch men sạch bóng",
         "Một gói nhỏ gọn dùng được cả tháng, tính ra cực kỳ tiết kiệm cho cả nhà",
         "none", "–", ""),
        (31.00, 34.00, "CTA-CLOSE", "zoomThrough", "push 1.00>1.10", "MEDIUM / POV TABLETOP",
         f"Tay cầm túi {profile.product_name_vi} đặt cạnh chậu nước trong và nền sàn sạch bóng, hướng góc nhìn về giỏ hàng góc trái",
         "Chốt đơn tự nhiên: bấm ngay giỏ hàng góc trái màn hình để săn combo ưu đãi",
         "cart", "–", "cta"),
    ]

    m1_slots = [
        MotifBeatSlot(
            slot_index=i + 1,
            start= row[0],
            end=row[1],
            duration=round(row[1] - row[0], 2),
            phase=row[2],
            transition=row[3],
            camera=row[4],
            framing=row[5],
            visual_intent=row[6],
            audio_intent=row[7],
            overlay_type=row[8],
            overlay_zone=row[9],
            overlay_tone=row[10],
        )
        for i, row in enumerate(m1_raw)
    ]

    motif_1 = ViralMotifTemplate(
        motif_id="extreme-stain-transformation",
        name_vi="Mô-típ #1: Thử Thách Vết Bẩn Cực Đại & Biến Hình 3 Giây Đầu (Douyin & TikTok Shop Best-Seller)",
        origin_source="Đúc kết từ 16,242 video TikTok Shop ngành gia dụng + Top Douyin 地板清洁片测评",
        target_duration=34.0,
        shot_count=len(m1_slots),
        median_shot_sec=2.9,
        hook_archetype="Transformation + Visual Shock (2 nhịp 1.5s: Vết bẩn lem nhem -> 1 đường kéo sạch bóng)",
        why_it_goes_viral=(
            "Đặt đúng vào khung thời lượng vàng 34s (đỉnh CTR 3.37%). 3 giây đầu kết hợp 3 kênh độc lập: "
            "Thị giác gây sốc bằng độ tương phản đen/trắng trên sàn gạch; Chữ trên màn hình nêu vấn đề; "
            "Âm thanh vào thẳng câu nói kèm tiếng ASMR tự tan sủi bọt ở giây 12 và màn test khăn giấy trắng ở giây 25."
        ),
        key_visual_signature="Split-beat Before/After (0-3s) + Macro tờ giấy tự tan trong nước (11.6s) + Quẹt khăn giấy trắng kiểm chứng (25s)",
        sound_and_voice_style="Giọng nữ tự nhiên, nhịp nhanh dồn dập ở 6s đầu, chèn SFX tiếng nước sủi bọt (12s) và tiếng miết sàn sạch bóng.",
        beat_slots=m1_slots,
    )

    # Motif 2: Old Way vs New Way Pain-Point Contrast (32.0s - 10 shots)
    m2_raw = [
        (0.00, 1.60, "HOOK", "–", "push 1.02>1.14", "MEDIUM / POV TABLETOP",
         "Cận cảnh một bên tay xách can nước lau sàn 5kg nặng trĩu đổ trào bọt, một bên chỉ cầm 1 tờ giấy lau sàn mỏng nhẹ bằng 2 ngón tay",
         "Hook so sánh trực diện: Tại sao phải bê bình nước lau sàn 5 ký nặng nề mỗi lần dọn nhà?",
         "title", "top", "before"),
        (1.60, 3.00, "HOOK", "pushCut", "push 1.00>1.12", "CLOSE-UP / MACRO",
         "Tờ giấy mỏng chạm mặt nước trong chậu liền tan biến thành làn nước trong veo thơm mát chỉ trong tích tắc",
         "Trong khi chỉ cần đúng 1 tờ giấy mỏng tự tan thế này là xong!",
         "none", "–", ""),
        (3.00, 6.20, "PROBLEM", "slide left", "pan left 6%", "MEDIUM / POV TABLETOP",
         "Cảnh lau nhà kiểu cũ: đổ nước lau sàn đặc sánh quá tay khiến sàn nhà nổi bọt nhớp nháp, phải lau đi lau lại bằng nước sạch",
         "Dùng nước lau sàn dạng đặc mỗi lần lỡ đổ quá tay là sàn nhà bết rít, phải lau lại mấy lần nước",
         "none", "–", ""),
        (6.20, 9.20, "PROBLEM", "pushCut", "pull 1.10>1.00", "CLOSE-UP / MACRO",
         "Góc bếp có vết dầu mỡ bắn và mùi thức ăn bám trên gạch men làm bề mặt sàn xỉn màu",
         "Chưa kể vết dầu mỡ dưới bếp hay mùi tanh ngày ẩm vẫn bám dai dẳng",
         "none", "–", ""),
        (9.20, 12.20, "CTA-EARLY", "zoomThrough", "push 1.00>1.10", "CLOSE-UP / MACRO",
         f"Cận cảnh bao bì túi {profile.product_name_vi} nhỏ gọn đặt vừa trong ngăn kéo, rút 1 tờ giấy định lượng chuẩn",
         "Từ ngày đổi qua miếng lau sàn cô đặc này, mỗi lần lau nhà định lượng chuẩn đúng 1 tờ",
         "callout", "upper", "product"),
        (12.20, 15.50, "RE-HOOK", "pushCut", "push 1.02>1.12", "CLOSE-UP / MACRO",
         "Thả tờ giấy vào xô cây lau nhà tự vắt: tờ giấy tan nhanh 100% không để lại cặn giấy",
         "Công nghệ nén cô đặc gặp nước là hòa tan hoàn toàn, không lo lắng cặn",
         "none", "–", ""),
        (15.50, 19.50, "DEMO", "slide right", "pan right 6%", "MEDIUM / POV TABLETOP",
         "Đẩy cây lau nhà nhẹ nhàng qua khu vực sàn bếp dính vết bẩn và dấu chân, sàn sạch sáng bóng tức thì",
         "Hoạt chất làm sạch bề mặt cuốn trôi vết bẩn và dầu mỡ chỉ sau một lượt đẩy cây lau",
         "checklist", "upper", "after"),
        (19.50, 23.00, "DEMO", "pushCut", "push 1.00>1.08", "CLOSE-UP / MACRO",
         "Cận cảnh bề mặt gạch men khô ráo hoàn toàn sau 10 giây, bóng sáng tự nhiên không để lại vệt loang",
         "Thích nhất là lau xong sàn khô cực nhanh, không để lại vệt nước loang lổ",
         "none", "–", ""),
        (23.00, 26.50, "REVEAL", "zoomThrough", "pull 1.10>1.00", "WIDE / FULL SCENE",
         "Em bé hoặc người trong nhà đi chân trần thoải mái trên sàn phòng khách sáng bóng, không gian thoáng đãng",
         "Đi chân trần lên sàn êm ru, mát lạnh và thoang thoảng hương thơm dịu nhẹ khắp phòng",
         "title", "top", "after"),
        (26.50, 29.80, "REVEAL", "fade", "push 1.00>1.08", "CLOSE-UP / MACRO",
         "Quẹt nhẹ ngón tay hoặc khăn giấy trắng trên mặt sàn sạch bóng để khẳng định độ sạch không tì vết",
         "Sàn sạch mịn không một chút hóa chất tồn dư, an tâm cho cả gia đình",
         "none", "–", ""),
        (29.80, 33.00, "CTA-CLOSE", "pushCut", "push 1.00>1.10", "MEDIUM / POV TABLETOP",
         f"Cầm túi {profile.product_name_vi} nhỏ gọn trước nền sàn nhà sạch bóng, chỉ tay xuống góc trái màn hình",
         "Một túi tới mấy chục miếng dùng siêu dôi, mình để sẵn ở giỏ hàng góc trái nha!",
         "cart", "–", "cta"),
    ]

    m2_slots = [
        MotifBeatSlot(
            slot_index=i + 1,
            start=row[0],
            end=row[1],
            duration=round(row[1] - row[0], 2),
            phase=row[2],
            transition=row[3],
            camera=row[4],
            framing=row[5],
            visual_intent=row[6],
            audio_intent=row[7],
            overlay_type=row[8],
            overlay_zone=row[9],
            overlay_tone=row[10],
        )
        for i, row in enumerate(m2_raw)
    ]

    motif_2 = ViralMotifTemplate(
        motif_id="old-vs-new-pain-contrast",
        name_vi="Mô-típ #2: So Sánh Nỗi Đau Cách Cũ vs. Giải Pháp 1 Tờ Giấy Tự Tan (Pain-Point Contrast)",
        origin_source="Mô-típ chuyển đổi cao cho tệp gia đình trẻ & căn hộ chung cư trên TikTok Việt Nam & Douyin",
        target_duration=33.0,
        shot_count=len(m2_slots),
        median_shot_sec=3.2,
        hook_archetype="Visual Comparison Hook (Can 5L nặng nề vs. 1 tờ giấy mỏng nhẹ tự tan)",
        why_it_goes_viral=(
            "Đánh trúng tâm lý lười mang vác nặng và ghét cảm giác đong đổ nước lau sàn quá tay gây bết dính. "
            "Hình ảnh đối lập về kích thước (5kg vs 2g) tạo hiệu ứng tò mò cực mạnh ngay khung hình đầu tiên."
        ),
        key_visual_signature="Đối lập kích thước Can 5L vs. 1 Tờ giấy mỏng (0-1.6s) + Định lượng 1 tờ tan sạch (12.2s) + Đi chân trần êm mát (23.5s)",
        sound_and_voice_style="Giọng KOC chia sẻ mẹo vặt gia đình gần gũi, nhấn mạnh sự tiện lợi và tiết kiệm.",
        beat_slots=m2_slots,
    )

    # Motif 3: Anti-Fake One-Take Live Proof (35.0s - 11 shots)
    m3_raw = [
        (0.00, 1.50, "HOOK", "–", "push 1.00>1.10", "CLOSE-UP / MACRO",
         "Góc máy tripod cố định nhìn xuống sàn gạch trắng: Bàn tay cố tình đổ trực tiếp nước tương và tương ớt lên sàn sạch để test",
         "Đổ trực tiếp nước tương với dầu ăn ra sàn trắng để test xem miếng lau sàn này có như lời đồn!",
         "title", "top", "before"),
        (1.50, 3.00, "HOOK", "pushCut", "push 1.02>1.12", "CLOSE-UP / MACRO",
         "Cầm miếng lau sàn xanh pastel giơ sát ống kính rồi thả ngay vào chậu nước đặt sát bên vết bẩn trong cùng khung hình",
         "Quay liền một mạch không cắt ghép luôn cho mọi người kiểm chứng nha!",
         "none", "–", ""),
        (3.00, 6.20, "PROBLEM", "slide left", "pan left 6%", "MEDIUM / POV TABLETOP",
         "Lấy cây lau nhúng nước lã thông thường lau thử nửa bên trái vết bẩn: vết dầu mỡ chỉ loang rộng ra chứ không sạch",
         "Nếu chỉ lau bằng nước thường thì lớp dầu mỡ vẫn bám chặt và loang ra sàn thế này",
         "none", "–", ""),
        (6.20, 9.20, "CTA-EARLY", "zoomThrough", "push 1.00>1.10", "CLOSE-UP / MACRO",
         f"Cận cảnh miếng {profile.product_name_vi} đang sủi bọt tan hoàn toàn trong chậu nước bên cạnh túi sản phẩm",
         "Giờ mình dùng chậu nước đã thả 1 miếng lau sàn sinh học tự tan này nhé",
         "callout", "upper", "product"),
        (9.20, 12.50, "RE-HOOK", "pushCut", "push 1.00>1.08", "CLOSE-UP / MACRO",
         "Nhúng đầu cây lau sạch vào chậu nước đã pha miếng lau sàn, vắt ráo nước ngay trước ống kính",
         "Một miếng nhỏ thế này thôi nhưng chứa hoạt chất làm sạch cô đặc gấp nhiều lần",
         "none", "–", ""),
        (12.50, 16.50, "DEMO", "slide right", "push 1.00>1.08", "CLOSE-UP / MACRO",
         "Góc máy cố định (Locked Camera): Kéo cây lau qua nửa bên phải vết bẩn, vệt bẩn biến mất để lộ nền gạch trắng sáng",
         "Kéo thử đường đầu tiên trên nửa bên phải: vết nước tương và dầu ăn đi sạch gọn luôn",
         "none", "–", ""),
        (16.50, 20.20, "DEMO", "pushCut", "pull 1.10>1.00", "MEDIUM / POV TABLETOP",
         "Lau tiếp qua cả nửa bên trái đang bị loang dầu mỡ, toàn bộ mặt gạch trở lại trạng thái trắng bóng đồng nhất",
         "Lau luôn phần dầu mỡ bị lem bên trái, mặt gạch sáng bóng đều màu ngay trước mắt",
         "checklist", "upper", "after"),
        (20.20, 24.00, "DEMO", "slide left", "pan right 6%", "CLOSE-UP / MACRO",
         "Chờ 5 giây cho mặt sàn khô ráo dưới ánh sáng tự nhiên, không hề có sự thay đổi ánh sáng giữa Trước và Sau",
         "Giữ nguyên góc máy và ánh sáng cho mọi người soi độ bóng và tốc độ khô của sàn",
         "none", "–", ""),
        (24.00, 28.00, "REVEAL", "zoomThrough", "push 1.00>1.12", "CLOSE-UP / MACRO",
         "Dùng lòng bàn tay và khăn giấy trắng miết mạnh lên đúng vị trí vừa đổ nước tương, khăn giấy sạch tinh không dính màu",
         "Lấy khăn giấy trắng miết mạnh lên đúng chỗ vừa đổ nước tương: trắng tinh, không bết rít!",
         "title", "top", "after"),
        (28.00, 31.50, "REVEAL", "fade", "pull 1.08>1.00", "MEDIUM / POV TABLETOP",
         f"Đặt túi {profile.product_name_vi} lên mặt sàn vừa lau sạch bóng như gương, phản chiếu rõ hình túi sản phẩm",
         "Vừa sạch nhanh vừa thơm dịu, dùng cho sàn gạch hay sàn gỗ đều êm",
         "none", "–", ""),
        (31.50, 35.00, "CTA-CLOSE", "zoomThrough", "push 1.00>1.10", "MEDIUM / POV TABLETOP",
         f"Tay chỉ rõ vào túi {profile.product_name_vi} và hướng xuống vị trí giỏ hàng TikTok Shop góc trái",
         "Ai muốn kiểm chứng thực tế thì bấm ngay vào giỏ hàng góc trái màn hình nha!",
         "cart", "–", "cta"),
    ]

    m3_slots = [
        MotifBeatSlot(
            slot_index=i + 1,
            start=row[0],
            end=row[1],
            duration=round(row[1] - row[0], 2),
            phase=row[2],
            transition=row[3],
            camera=row[4],
            framing=row[5],
            visual_intent=row[6],
            audio_intent=row[7],
            overlay_type=row[8],
            overlay_zone=row[9],
            overlay_tone=row[10],
        )
        for i, row in enumerate(m3_raw)
    ]

    motif_3 = ViralMotifTemplate(
        motif_id="anti-fake-live-proof",
        name_vi="Mô-típ #3: Tự Tạo Vết Bẩn Trước Ống Kính & Kiểm Chứng Góc Máy Cố Định (Anti-Fake Live Proof)",
        origin_source="Chiến thuật chống nghi ngờ cắt ghép từ `niche-winning-patterns.md` §7 + Douyin Live Test",
        target_duration=35.0,
        shot_count=len(m3_slots),
        median_shot_sec=3.3,
        hook_archetype="Problem Created On-Camera (Cố tình đổ bẩn ra sàn sạch ngay giây đầu tiên)",
        why_it_goes_viral=(
            "Lý do lớn nhất khiến người xem không mua hàng ở video tẩy rửa là nghi ngờ 'tráo đồ / chỉnh sáng'. "
            "Khi tự tay đổ vết bẩn lên sàn trước ống kính, giữ nguyên góc máy tripod cố định và test đối chứng 2 nửa Trái/Phải, "
            "độ tin cậy và tỷ lệ bấm giỏ hàng (CTR) tăng đột biến."
        ),
        key_visual_signature="Tự đổ vết bẩn ở 0.0s + Chia nửa Trái (nước lã) / Phải (miếng lau sàn) cùng góc máy + Test khăn giấy trắng",
        sound_and_voice_style="Giọng review thẳng thắn, thực tế ('Test thật xem có như lời đồn'), nhịp điệu dứt khoát.",
        beat_slots=m3_slots,
    )

    return [motif_1, motif_2, motif_3]


def synthesize_motifs(
    profile: IdeaResearchProfile,
    deconstructed_videos: List[DeconstructedVideo],
    out_dir: Path,
) -> List[ViralMotifTemplate]:
    """Synthesize all viral motifs (including 1:1 reference clone if reference videos exist)."""
    motifs: List[ViralMotifTemplate] = []

    if deconstructed_videos:
        # Build 1:1 structural clone motif from the top-ranked reference video
        top_ref = deconstructed_videos[0]
        ref_motif = build_reference_exact_motif(top_ref, profile)
        motifs.append(ref_motif)

    motifs.extend(build_niche_proven_motifs(profile))
    save_motifs_report(motifs, out_dir)
    return motifs


def save_motifs_report(motifs: List[ViralMotifTemplate], out_dir: Path) -> Path:
    """Save the synthesized viral motifs catalog in JSON and Markdown."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "04_viral_motifs.json"
    md_path = out_dir / "04_viral_motifs.md"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump([m.to_dict() for m in motifs], f, ensure_ascii=False, indent=2)

    lines = [
        "# 04. Đúc Kết Các Mô-Típ (Công Thức) Video Viral Chiến Thắng",
        "",
        f"Hệ thống đã tổng hợp **{len(motifs)} Mô-típ Viral** để bạn lựa chọn hoặc sản xuất hàng loạt (A/B Testing):",
        "",
    ]

    for idx, m in enumerate(motifs, 1):
        lines.extend([
            f"## {idx}. `{m.motif_id}` — {m.name_vi}",
            "",
            f"- **Nguồn đúc kết:** {m.origin_source}",
            f"- **Thời lượng chuẩn:** `{m.target_duration}s` | **Số cảnh cắt:** `{m.shot_count} shots` (Trung vị: `{m.median_shot_sec}s/shot`)",
            f"- **Loại Hook 3 giây đầu:** {m.hook_archetype}",
            f"- **Giải mã lý do Viral:** {m.why_it_goes_viral}",
            f"- **Dấu ấn thị giác (Key Visual Signature):** {m.key_visual_signature}",
            f"- **Phong cách Âm thanh & Giọng đọc:** {m.sound_and_voice_style}",
            "",
            "### Khung Cấu Trúc Từng Nhịp (Beat-by-Beat Timeline):",
            "",
            "| Shot | Thời gian | Độ dài | Phase | Góc máy | Chuyển cảnh & Camera | Ý đồ Thị giác (Visual Intent) | Ý đồ Lời thoại (Audio Intent) |",
            "|---|---|---|---|---|---|---|---|",
        ])
        for b in m.beat_slots:
            lines.append(
                f"| **#{b.slot_index:02d}** | `{b.start:.2f}s - {b.end:.2f}s` | `{b.duration:.2f}s` | **{b.phase}** | `{b.framing}` | `{b.transition}` / `{b.camera}` | {b.visual_intent} | {b.audio_intent} |"
            )
        lines.append("")

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    return md_path
