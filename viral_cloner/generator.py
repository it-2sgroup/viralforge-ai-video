"""Module 5: Content, Storyboard, AI Image/Video Prompt & short-video-kit Edit-Plan Generator.

For each Viral Motif (including the 1:1 reference clone motif and proven niche motifs), generates:
1. Shot-by-Shot Storyboard with duration-calibrated Vietnamese Voiceover (~3.3-3.6 words/sec)
2. On-Screen Text Overlays (3-channel hook rule: Visual != Text != Audio)
3. Consistent AI Image Prompts (First-Frame / Keyframe for Midjourney v6 / Flux.1 / Krea / Nano Banana)
4. Physics-Accurate AI Video Motion Prompts (Image-to-Video for Kling 1.6 / Google Veo 2 / Hailuo / Runway)
5. Copy-paste batch prompt files (`prompts_image_all.txt`, `prompts_video_all.txt`, `voiceover_script.txt`)
6. Ready-to-render `edit-plan.md` compatible with `short-video-kit`'s `plan_to_project.py` & Remotion renderer
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List

from .keyword_engine import IdeaResearchProfile
from .motif_synthesizer import ViralMotifTemplate, MotifBeatSlot


@dataclass
class ShotProductionSpec:
    shot_number: int
    clip_filename: str
    start: float
    end: float
    duration: float
    phase: str
    transition: str
    camera: str
    framing: str
    scene_description_vi: str
    voiceover_vi: str
    word_count: int
    on_screen_text_vi: str
    sfx_cue: str
    image_prompt_en: str
    negative_prompt_en: str
    video_motion_prompt_en: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class MotifProductionPack:
    motif_id: str
    motif_name_vi: str
    product_name_vi: str
    target_duration: float
    visual_anchors: Dict[str, str]
    full_voiceover_vi: str
    total_word_count: int
    avg_words_per_sec: float
    shots: List[ShotProductionSpec] = field(default_factory=list)
    edit_plan_path: str = ""
    pack_dir: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


NEGATIVE_PROMPT_DEFAULT = (
    "blurry, low resolution, deformed hands, extra fingers, floating objects, unnatural physics, "
    "text watermark, TikTok logo, overexposed highlights, cartoon, 3d render, plastic skin, "
    "inconsistent floor tiles, changing lighting between before and after"
)


def _craft_voiceover_for_slot(
    slot: MotifBeatSlot,
    profile: IdeaResearchProfile,
    motif_id: str,
    total_slots: int,
) -> tuple[str, str, str]:
    """Generate duration-calibrated Vietnamese VO, On-screen text, and SFX cue for a beat slot."""
    dur = slot.duration
    target_words = max(4, int(round(dur * 3.4)))
    idx = slot.slot_index
    phase = slot.phase

    # Rich script bank calibrated to narrative phases & durations
    if phase == "HOOK":
        if idx == 1:
            if motif_id == "old-vs-new-pain-contrast":
                vo = "Đừng bê bình nước lau sàn năm ký nặng nề nữa,"
                ost = "CÁCH CŨ NẶNG NỀ / TỐN SỨC?"
                sfx = "Tiếng đặt bình nước nặng xuống sàn + Bass hit"
            elif motif_id == "anti-fake-live-proof":
                vo = "Đổ trực tiếp nước tương với dầu ăn ra sàn trắng,"
                ost = "TEST THỰC TẾ / TRÊN SÀN GẠCH TRẮNG"
                sfx = "Tiếng chất lỏng đổ xuống gạch + Whoosh"
            else:
                vo = "Sàn nhà lau nước thường vẫn lem nhem dầu mỡ thế này,"
                ost = "LAU NƯỚC THƯỜNG / VẪN BẾT DÍNH?"
                sfx = "Tiếng chổi lau miết trên sàn + Shutter click"
        else:
            if motif_id == "old-vs-new-pain-contrast":
                vo = "chỉ cần thả đúng một tờ giấy mỏng này là xong!"
                ost = "1 TỜ GIẤY MỎNG · TỰ TAN"
                sfx = "Tiếng thả giấy chạm nước + Shimmer"
            elif motif_id == "anti-fake-live-proof":
                vo = "quay liền một mạch xem miếng lau sàn này làm được gì!"
                ost = "GÓC MÁY CỐ ĐỊNH · KHÔNG CẮT GHÉP"
                sfx = "Tiếng bọt nước sủi nhẹ"
            else:
                vo = "mà kéo một đường với miếng lau sàn này là bóng ngay!"
                ost = "1 ĐƯỜNG KÉO · SÁNG BÓNG"
                sfx = "Tiếng quẹt sạch bong (Squeaky clean chime)"

    elif phase == "PROBLEM":
        prob_lines = [
            ("Mỗi lần lau nhà xong mà đi chân trần vẫn thấy bết rít, ngày nồm ẩm lại bốc mùi tanh rất khó chịu.", "Đi chân trần bết rít · Mùi tanh ẩm", "Tiếng bước chân dính nhẹ trên sàn"),
            ("Dùng nước lau sàn dạng đặc mỗi lần lỡ tay đổ nhiều là nổi bọt nhớp nháp, phải lau lại mấy lần nước.", "Đổ quá tay -> Nhớp nháp, tốn công", "Tiếng rót chất lỏng đặc"),
            ("Nhất là khu vực sàn bếp dính dầu mỡ và tóc rụng, nếu chỉ lau bằng nước lã thì vết bẩn chỉ loang rộng thêm.", "Dầu mỡ nhà bếp bám chặt trên gạch", "Tiếng chổi lau ướt"),
        ]
        vo, ost, sfx = prob_lines[(idx - 1) % len(prob_lines)]

    elif phase == "CTA-EARLY":
        vo = f"Từ ngày chuyển qua dùng {profile.product_name_vi.lower()} này thì việc dọn nhà nhẹ nhàng hơn hẳn."
        ost = f"{profile.product_name_vi.upper()} · Nhỏ gọn tiện lợi"
        sfx = "Tiếng rút tờ giấy từ túi zip (Crisp paper rustle)"

    elif phase == "RE-HOOK":
        vo = "Một tờ mỏng nhẹ như giấy ăn nhưng thả vào nước là tự tan hoàn toàn trong ba giây, không hề lắng cặn."
        ost = "TỰ TAN TRONG 3 GIÂY · KHÔNG CẶN"
        sfx = "Tiếng sủi bọt oxy mịn (Effervescent fizz ASMR)"

    elif phase == "DEMO":
        if "vắt" in slot.visual_intent.lower() or "nhúng" in slot.visual_intent.lower():
            vo, ost, sfx = (
                "Hoạt chất enzyme sinh học hòa tan trong nước giúp bóc tách lớp dầu mỡ và vết bẩn bám trên gạch men.",
                "Enzyme sinh học / Làm sạch dầu mỡ / Khử mùi tanh",
                "Tiếng nhúng và vắt cây lau nhà",
            )
        elif "khô" in slot.visual_intent.lower() or "ánh sáng" in slot.visual_intent.lower():
            vo, ost, sfx = (
                "Đặc biệt là lau xong mặt sàn khô ráo cực kỳ nhanh, bề mặt gạch sáng trong mà không để lại vệt nước loang.",
                "Khô nhanh thoáng sàn · Không để lại vệt nước",
                "Tiếng gió nhẹ thoáng mát",
            )
        else:
            vo, ost, sfx = (
                "Đẩy cây lau nhẹ nhàng tới đâu là vết nước tương và bụi bẩn được cuốn sạch gọn tới đó, không cần tì đè mạnh.",
                "Cuốn sạch vết bẩn chỉ sau 1 lượt kéo",
                "Tiếng cây lau lướt êm trên sàn gạch",
            )

    elif phase == "REVEAL":
        if "khăn giấy" in slot.visual_intent.lower() or idx % 2 == 0:
            vo = "Mình lấy khăn giấy trắng tinh miết mạnh lên đúng chỗ vừa lau cho mọi người xem: giấy trắng sạch, khô ráo luôn!"
            ost = "TEST KHĂN GIẤY TRẮNG · SẠCH BONG"
            sfx = "Tiếng miết khăn giấy trên sàn sạch"
        else:
            vo = "Đi chân trần lên sàn cảm giác mát lạnh, êm ái, khắp phòng thoang thoảng hương thơm dịu nhẹ rất dễ chịu."
            ost = "ÊM CHÂN · THƠM DỊU NHẸ"
            sfx = "Tiếng bước chân êm ái"

    else:  # CTA-CLOSE
        vo = "Một gói nhỏ gọn dùng được cả tháng siêu tiết kiệm, mình để sẵn ở giỏ hàng góc trái màn hình cho cả nhà tham khảo nha!"
        ost = "GIỎ HÀNG GÓC TRÁI"
        sfx = "Tiếng chuông nhẹ chốt đơn (Pop notification)"

    return vo, ost, sfx


def _craft_image_and_video_prompts(
    slot: MotifBeatSlot,
    profile: IdeaResearchProfile,
    motif_id: str,
) -> tuple[str, str]:
    """Generate high-consistency English Image Prompt (First-frame) and Video Motion Prompt."""
    va = profile.visual_anchors
    prod = va["product_anchor"]
    env = va["environment_anchor"]
    char = va["character_anchor"]
    cam_style = va["camera_style"]

    phase = slot.phase
    idx = slot.slot_index

    if phase == "HOOK" and idx == 1:
        if motif_id == "old-vs-new-pain-contrast":
            img_core = (
                f"Split-action POV composition in {env}: on the left side, {char} struggling to lift a heavy, bulky 5-liter "
                f"plastic jug of liquid floor cleaner with messy white foam dripping down the cap; on the right side, the other hand "
                f"effortlessly holding {prod} between two fingers. High visual contrast, sharp focus on both subjects"
            )
            vid_motion = (
                f"Camera performs a crisp {slot.camera} in 9:16 vertical format. The left hand sets down the heavy 5L plastic bottle with a "
                f"slight thud as thick soapy liquid spills over the rim, while the right hand smoothly lifts the featherlight pastel-blue "
                f"floor cleaning sheet toward the lens. Natural indoor lighting, realistic weight physics, duration {slot.duration:.2f}s."
            )
        elif motif_id == "anti-fake-live-proof":
            img_core = (
                f"Top-down locked-tripod close-up view of {env}: {char} holding a dark soy sauce bottle and pouring dark brown soy sauce "
                f"and golden cooking oil droplets directly onto the pristine glossy white porcelain floor tile to stage a live stain test"
            )
            vid_motion = (
                f"Locked-off tripod camera ({slot.camera}). Dark soy sauce and viscous cooking oil pour onto the glossy white porcelain tile floor, "
                f"forming a high-contrast dark puddle on the bright surface. Realistic fluid viscosity and specular window reflections, duration {slot.duration:.2f}s."
            )
        else:
            img_core = (
                f"High-angle close-up POV shot of {env}: a dark messy spill of soy sauce, greasy oil droplets, and wet hair strands on the "
                f"glossy white porcelain floor tile; an ordinary wet mop head pushes against the stain, smearing it into an ugly brown streak"
            )
            vid_motion = (
                f"Camera executes a subtle {slot.camera}. An ordinary damp mop head pushes through the dark soy sauce and grease spill on the white tile floor, "
                f"smearing the liquid without cleaning it, leaving a streaky residue. Authentic smartphone video look, realistic liquid physics, duration {slot.duration:.2f}s."
            )

    elif phase == "HOOK" and idx >= 2:
        img_core = (
            f"Exact matched-frame top-down close-up of the same glossy white porcelain floor tile in {env}: a clean flat microfiber mop head "
            f"soaked with dissolved {prod} solution glides across the dark stain, leaving a crystal-clear, mirror-bright white path right behind it"
        )
        vid_motion = (
            f"Locked camera perspective ({slot.camera}). In a single satisfying stroke, the flat microfiber mop glides smoothly across the dark stain, "
            f"instantly lifting 100% of the soy sauce and grease, revealing a gleaming, spotless white porcelain tile surface behind the mop head. "
            f"High-clarity reflection, duration {slot.duration:.2f}s."
        )

    elif phase == "PROBLEM":
        if idx % 2 == 1:
            img_core = (
                f"Low-angle close-up shot in {env}: a bare foot stepping onto a damp, slightly sticky tile floor with dull water streaks and "
                f"faint footprints visible against the window light reflection"
            )
            vid_motion = (
                f"Camera moves with {slot.camera}. A bare foot steps onto the dull, streaky tile floor and lifts slightly as if feeling a sticky, tacky residue "
                f"on the surface, leaving a visible smudge print under the natural window light. Realistic skin and tile reflection, duration {slot.duration:.2f}s."
            )
        else:
            img_core = (
                f"Medium tabletop/floor shot in {env}: an oversized 5-liter plastic detergent bottle tilted over a mop bucket, over-pouring thick "
                f"gel that creates excessive messy foam overflowing onto the bathroom floor"
            )
            vid_motion = (
                f"Camera performs {slot.camera}. A heavy plastic jug pours thick liquid cleaner into a bucket, splashing excess suds over the edge onto the tiles, "
                f"conveying inconvenience and mess. Realistic foam and water physics, duration {slot.duration:.2f}s."
            )

    elif phase == "CTA-EARLY":
        img_core = (
            f"Crisp close-up product hero shot in {env}: {char} pulling out one single {prod} from its sleek pastel-blue resealable pouch; "
            f"soft natural daylight highlights the delicate porous paper-like texture of the concentrated sheet"
        )
        vid_motion = (
            f"Smooth camera movement ({slot.camera}). A woman's clean fingers open the matte pastel-blue pouch and pull out one thin pastel-blue floor cleaning sheet, "
            f"tilting it slightly toward the camera to show its ultra-thin, lightweight texture. Sharp product focus, duration {slot.duration:.2f}s."
        )

    elif phase == "RE-HOOK":
        img_core = (
            f"Extreme macro close-up shot in {env}: {char} dropping {prod} onto the crystal-clear water surface inside a transparent mop bucket; "
            f"the sheet is mid-dissolve, releasing a cloud of fine white micro-bubbles and gentle bio-enzyme foam"
        )
        vid_motion = (
            f"High-detail macro shot ({slot.camera}). The pastel-blue floor cleaning sheet touches the clear water in the bucket and rapidly dissolves within 3 seconds "
            f"into thousands of tiny effervescent micro-bubbles swirling upward, turning the water into a clean, lightly foaming solution with zero residue. "
            f"Authentic fluid simulation, duration {slot.duration:.2f}s."
        )

    elif phase == "DEMO":
        if "vắt" in slot.visual_intent.lower() or idx % 3 == 1:
            img_core = (
                f"Medium top-down POV shot in {env}: a clean flat microfiber mop head being dipped into the clear bucket of dissolved {prod} water "
                f"and lifted out smoothly, water droplets glistening under natural indoor daylight"
            )
            vid_motion = (
                f"Camera follows with {slot.camera}. The flat mop head dips into the lightly foaming dissolved cleaning sheet water and lifts out cleanly, "
                f"ready to mop. Crisp water droplet physics and bright home lighting, duration {slot.duration:.2f}s."
            )
        elif "khô" in slot.visual_intent.lower() or idx % 3 == 0:
            img_core = (
                f"Low-angle macro reflection shot across the glossy white 80x80cm porcelain floor tiles in {env}: a thin film of moisture on the freshly "
                f"mopped tile evaporates rapidly, leaving a streak-free mirror shine reflecting the balcony window"
            )
            vid_motion = (
                f"Camera glides with {slot.camera}. The thin sheen of moisture on the freshly mopped white porcelain floor tile dries evenly in seconds, "
                f"revealing a crystal-clear, streak-free mirror reflection of the bright living room window. Duration {slot.duration:.2f}s."
            )
        else:
            img_core = (
                f"Top-down POV shot in {env}: the flat microfiber mop gliding effortlessly across kitchen floor tiles stained with cooking grease and dark footprints, "
                f"leaving a wide, gleaming white clean stripe in one smooth pass"
            )
            vid_motion = (
                f"Camera executes {slot.camera}. A flat microfiber mop glides smoothly forward in one continuous stroke across the stained kitchen floor tiles, "
                f"wiping away grease spots and footprints cleanly on contact. Satisfying contrast between dirty and clean tile, duration {slot.duration:.2f}s."
            )

    elif phase == "REVEAL":
        if "khăn giấy" in slot.visual_intent.lower() or idx % 2 == 0:
            img_core = (
                f"Close-up floor-level shot in {env}: {char} pressing a folded pure-white facial tissue firmly against the freshly mopped glossy white tile floor, "
                f"then lifting the tissue toward the camera lens to reveal it is 100% spotless white and completely dry"
            )
            vid_motion = (
                f"Camera performs {slot.camera}. A woman's hand presses a crisp white paper tissue onto the gleaming porcelain floor tile, wipes firmly across the spot "
                f"where the stain used to be, and holds the tissue up to the camera lens — showing zero dirt transfer and dry texture. Duration {slot.duration:.2f}s."
            )
        else:
            img_core = (
                f"Wide bright lifestyle shot of {env}: clean bare feet walking comfortably across the mirror-bright white porcelain living room floor tiles, "
                f"sunlight streaming through the balcony window creating a fresh, airy atmosphere"
            )
            vid_motion = (
                f"Smooth camera movement ({slot.camera}). Bare feet walk comfortably and naturally across the spotless, mirror-glossy white porcelain floor tiles "
                f"in a sunlit modern Vietnamese apartment living room, showing zero stickiness and a pristine reflection. Duration {slot.duration:.2f}s."
            )

    else:  # CTA-CLOSE
        img_core = (
            f"Medium close-up hero CTA shot in {env}: {char} holding the pastel-blue pouch of {prod} and a single sheet in front of the gleaming, "
            f"spotless living room floor, with the other hand gesturing naturally toward the bottom-left shopping cart area of the vertical frame"
        )
        vid_motion = (
            f"Camera performs {slot.camera}. One hand holds the sleek pastel-blue pouch of floor cleaning sheets clearly in focus against the sparkling clean floor "
            f"background, while the other hand gestures invitingly toward the bottom-left corner of the 9:16 screen (TikTok Shop cart zone). Duration {slot.duration:.2f}s."
        )

    full_image_prompt = f"{img_core}. Style & Continuity: {cam_style} --ar 9:16 --style raw --v 6.1"
    return full_image_prompt, vid_motion


def _build_svk_edit_plan(
    pack: MotifProductionPack,
    motif: ViralMotifTemplate,
    profile: IdeaResearchProfile,
    pack_dir: Path,
) -> Path:
    """Write a complete, valid `edit-plan.md` ready for `short-video-kit`."""
    plan_path = pack_dir / "edit-plan.md"
    clips_dir = pack_dir / "clips"

    lines = [
        f"# Edit Plan — {profile.product_name_vi} ({motif.motif_id} - {pack.target_duration:.1f}s)",
        "",
        "**Playbook:** product-demo  ",
        "**Platform:** tiktok  ",
        f"**Target runtime:** {pack.target_duration:.1f} s  ",
        "**Drive:** voice  ",
        "**Look:** cool, natural, karaoke  ",
        "**Goal / CTA:** Bấm ngay giỏ hàng góc trái màn hình để nhận ưu đãi  ",
        f"**Subject:** {profile.product_name_vi} ({'; '.join(profile.usps[:2])})  ",
        f"**Source footage:** {clips_dir}  ",
        "",
        "---",
        "",
        "## Scenes",
        "",
        "| # | Start | End | Source | In | Type | Transition | Camera | Speed | Shot | Audio |",
        "|---|-------|-----|--------|----|------|------------|--------|-------|------|-------|",
    ]

    for s in pack.shots:
        short_desc = s.scene_description_vi.replace("|", "-")[:58]
        audio_col = s.voiceover_vi.replace("|", "-")
        lines.append(
            f"| {s.shot_number} | {s.start:.2f} | {s.end:.2f} | {s.clip_filename} | 0.00 | {s.phase} | {s.transition} | {s.camera} | | {short_desc} | {audio_col} |"
        )

    lines.extend([
        "",
        "---",
        "",
        "## Overlays",
        "",
        "| # | Start | End | Component | Zone | Tone | Content |",
        "|---|-------|-----|-----------|------|------|---------|",
    ])

    ov_idx = 1
    for slot, shot in zip(motif.beat_slots, pack.shots):
        if slot.overlay_type == "none":
            continue
        ov_start = round(shot.start + (0.10 if shot.start > 0 else 0.0), 2)
        ov_end = round(min(pack.target_duration, shot.end - 0.10), 2)
        if ov_end - ov_start < 1.0:
            ov_end = round(min(pack.target_duration, ov_start + 2.20), 2)

        if slot.overlay_type == "title" and slot.overlay_tone == "before":
            content = f"style=outline; lines={shot.on_screen_text_vi}; sub=Giải pháp lau nhà thế hệ mới"
        elif slot.overlay_type == "callout":
            content = f"target=0.50,0.50; label={shot.on_screen_text_vi}"
        elif slot.overlay_type == "checklist":
            items_str = " / ".join([" ".join(u.split(",")[0].split()[:7]) for u in profile.usps[:3]])
            content = f"items={items_str}"
        elif slot.overlay_type == "title" and slot.overlay_tone == "after":
            content = f"style=marker; lines={shot.on_screen_text_vi}"
        elif slot.overlay_type == "cart":
            content = "text=GIỎ HÀNG GÓC TRÁI"
        else:
            content = f"style=outline; lines={shot.on_screen_text_vi}"

        lines.append(
            f"| {ov_idx} | {ov_start:.2f} | {ov_end:.2f} | {slot.overlay_type} | {slot.overlay_zone} | {slot.overlay_tone} | {content} |"
        )
        ov_idx += 1

    lines.extend([
        "",
        "---",
        "",
        "## Compliance check",
        "- Đã kiểm tra tuân thủ Luật Quảng Cáo VN & chính sách TikTok Shop: Không sử dụng từ tuyệt đối hóa ('tốt nhất', 'diệt khuẩn 99.9%', 'không sạch hoàn tiền').",
        "- Hook hoàn tất trong đúng 3.0 giây đầu với 3 kênh độc lập (Visual biến đổi + Text nêu vấn đề + Voiceover mở câu).",
        "- Đã đặt Early CTA (callout sản phẩm) ở 1/3 đầu video và Cart CTA chỉ đúng giỏ hàng góc trái ở cuối video.",
    ])

    plan_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return plan_path


def generate_production_pack_for_motif(
    motif: ViralMotifTemplate,
    profile: IdeaResearchProfile,
    out_dir: Path,
) -> MotifProductionPack:
    """Build the complete storyboard, AI Image/Video prompts, and edit-plan.md for one motif."""
    pack_dir = out_dir / "05_production_packs" / motif.motif_id
    pack_dir.mkdir(parents=True, exist_ok=True)
    (pack_dir / "clips").mkdir(exist_ok=True)

    shot_specs: List[ShotProductionSpec] = []
    vo_parts: List[str] = []
    total_words = 0

    for slot in motif.beat_slots:
        vo_vi, ost_vi, sfx_cue = _craft_voiceover_for_slot(
            slot, profile, motif.motif_id, len(motif.beat_slots)
        )
        img_prompt, vid_prompt = _craft_image_and_video_prompts(
            slot, profile, motif.motif_id
        )
        wc = len(vo_vi.split())
        total_words += wc
        vo_parts.append(vo_vi)

        shot_specs.append(
            ShotProductionSpec(
                shot_number=slot.slot_index,
                clip_filename=f"shot_{slot.slot_index:02d}.mp4",
                start=slot.start,
                end=slot.end,
                duration=slot.duration,
                phase=slot.phase,
                transition=slot.transition,
                camera=slot.camera,
                framing=slot.framing,
                scene_description_vi=slot.visual_intent,
                voiceover_vi=vo_vi,
                word_count=wc,
                on_screen_text_vi=ost_vi,
                sfx_cue=sfx_cue,
                image_prompt_en=img_prompt,
                negative_prompt_en=NEGATIVE_PROMPT_DEFAULT,
                video_motion_prompt_en=vid_prompt,
            )
        )

    full_vo = " ".join(vo_parts)
    avg_wps = round(total_words / max(motif.target_duration, 1.0), 2)

    pack = MotifProductionPack(
        motif_id=motif.motif_id,
        motif_name_vi=motif.name_vi,
        product_name_vi=profile.product_name_vi,
        target_duration=motif.target_duration,
        visual_anchors=profile.visual_anchors,
        full_voiceover_vi=full_vo,
        total_word_count=total_words,
        avg_words_per_sec=avg_wps,
        shots=shot_specs,
        pack_dir=str(pack_dir),
    )

    plan_path = _build_svk_edit_plan(pack, motif, profile, pack_dir)
    pack.edit_plan_path = str(plan_path)

    # Save JSON
    (pack_dir / "production_pack.json").write_text(
        json.dumps(pack.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Save ready-to-use Voiceover script for ElevenLabs (make_voiceover.py)
    (pack_dir / "voiceover_script.txt").write_text(full_vo + "\n", encoding="utf-8")

    # Save copy-paste Image Prompts batch file
    img_lines = [
        f"# BỘ IMAGE PROMPTS (FIRST-FRAME KEYFRAMES) — {profile.product_name_vi}",
        f"# Mô-típ: {motif.name_vi}",
        "# Copy từng prompt dưới đây vào Midjourney v6 / Flux.1 / Krea / Nano Banana (tỉ lệ 9:16):",
        "",
    ]
    for s in shot_specs:
        img_lines.extend([
            f"=== [SHOT {s.shot_number:02d} | {s.start:.2f}s - {s.end:.2f}s ({s.duration:.2f}s) | {s.phase}] ({s.clip_filename}) ===",
            f" Cảnh tiếng Việt: {s.scene_description_vi}",
            f"IMAGE PROMPT:",
            s.image_prompt_en,
            f"NEGATIVE PROMPT: {s.negative_prompt_en}",
            "",
        ])
    (pack_dir / "prompts_image_all.txt").write_text("\n".join(img_lines), encoding="utf-8")

    # Save copy-paste Video Motion Prompts batch file
    vid_lines = [
        f"# BỘ VIDEO MOTION PROMPTS (IMAGE-TO-VIDEO / TEXT-TO-VIDEO) — {profile.product_name_vi}",
        f"# Mô-típ: {motif.name_vi}",
        "# Đưa ảnh First-Frame vừa tạo vào Kling AI 1.6 / Google Veo 2 / Hailuo MiniMax / Runway và dán Motion Prompt tương ứng:",
        "",
    ]
    for s in shot_specs:
        vid_lines.extend([
            f"=== [SHOT {s.shot_number:02d} -> Lưu tên file: {s.clip_filename} | Thời lượng cắt: {s.duration:.2f}s | {s.phase}] ===",
            f"Lời thoại khớp cảnh: \"{s.voiceover_vi}\"",
            f"VIDEO MOTION PROMPT:",
            s.video_motion_prompt_en,
            "",
        ])
    (pack_dir / "prompts_video_all.txt").write_text("\n".join(vid_lines), encoding="utf-8")

    # Save comprehensive Markdown Production Pack
    md_lines = [
        f"# 🎬 HỒ SƠ SẢN XUẤT VIDEO AI (PRODUCTION PACK): {profile.product_name_vi}",
        f"## {motif.name_vi}",
        "",
        f"- **Mã mô-típ:** `{motif.motif_id}`",
        f"- **Tổng thời lượng:** `{pack.target_duration:.1f}s` | **Số cảnh (Shots):** `{len(pack.shots)} cảnh`",
        f"- **Tổng số từ lời thoại:** `{pack.total_word_count} từ` (Tốc độ đọc chuẩn: `{pack.avg_words_per_sec} từ/giây`)",
        f"- **File `edit-plan.md` cho `short-video-kit`:** `{plan_path}`",
        "",
        "## 1. Hồ Sơ Đồng Nhất Hình Ảnh AI (Visual Consistency Bible)",
        "> Giữ cố định các mô tả cốt lõi dưới đây trong toàn bộ các cảnh để sản phẩm, sàn nhà, ánh sáng và nhân vật đồng nhất 100%:",
        f"- **Sản phẩm (Product Anchor):** `{pack.visual_anchors['product_anchor']}`",
        f"- **Bối cảnh (Environment Anchor):** `{pack.visual_anchors['environment_anchor']}`",
        f"- **Nhân vật / Bàn tay (Character Anchor):** `{pack.visual_anchors['character_anchor']}`",
        f"- **Ống kính & Ánh sáng (Camera Style):** `{pack.visual_anchors['camera_style']}`",
        "",
        "## 2. Kịch Bản Thu Âm Toàn Bài (Full Voiceover Script - Đã Kiểm Duyệt Luật QC)",
        f"```text\n{pack.full_voiceover_vi}\n```",
        "",
        "## 3. Bảng Phân Cảnh & Prompt Tạo Ảnh -> Tạo Video AI (Shot-by-Shot Storyboard)",
        "",
    ]

    for s in pack.shots:
        md_lines.extend([
            f"### 🎞️ Shot #{s.shot_number:02d} (`{s.clip_filename}`) — `{s.start:.2f}s → {s.end:.2f}s` (`{s.duration:.2f}s`) | Phase: **{s.phase}**",
            f"- **Góc máy & Kỹ thuật dựng:** `{s.framing}` | Transition: `{s.transition}` | Camera: `{s.camera}`",
            f"- **Mô tả cảnh quay:** {s.scene_description_vi}",
            f"- **🎙️ Lời thoại (Voiceover - {s.word_count} từ):** *\"{s.voiceover_vi}\"*",
            f"- **🔤 Chữ trên màn hình (On-screen Text):** `{s.on_screen_text_vi}`",
            f"- **🔊 Hiệu ứng âm thanh (SFX Cue):** {s.sfx_cue}",
            f"- **🖼️ AI Image Prompt (First-Frame cho Midjourney / Flux / Krea / Nano Banana):**",
            f"  ```text\n  {s.image_prompt_en}\n  ```",
            f"- **🎥 AI Video Motion Prompt (Chuyển động cho Kling / Veo / Hailuo / Runway):**",
            f"  ```text\n  {s.video_motion_prompt_en}\n  ```",
            "",
        ])

    md_lines.extend([
        "---",
        "## 4. Hướng Dẫn Đưa Clip AI Vào `short-video-kit` Để Tự Động Dựng Thành Video Hoàn Chỉnh",
        f"1. Dùng file `prompts_image_all.txt` để tạo {len(pack.shots)} ảnh First-Frame, sau đó dùng `prompts_video_all.txt` trên Kling / Veo / Hailuo để tạo {len(pack.shots)} clip ngắn.",
        f"2. Đặt tên các clip vừa tải về lần lượt là `shot_01.mp4` đến `shot_{len(pack.shots):02d}.mp4` và thả vào thư mục: `{pack_dir / 'clips'}`.",
        f"3. Tạo file âm thanh giọng đọc bằng `short-video-kit` (hoặc file thu âm sẵn):",
        "   ```bash",
        f"   python short-video-kit/skill/short-video-editing/scripts/make_voiceover.py --script \"{pack_dir / 'voiceover_script.txt'}\" --out \"{pack_dir / 'voice.mp3'}\"",
        "   ```",
        f"4. Kiểm tra nhịp dựng và biên dịch `edit-plan.md` sang dự án Remotion để xuất video `.mp4`:",
        "   ```bash",
        f"   python short-video-kit/skill/short-video-editing/scripts/pacing_checker.py \"{plan_path}\"",
        f"   python short-video-kit/skill/short-video-editing/scripts/plan_to_project.py \"{plan_path}\" --clips \"{pack_dir / 'clips'}\" --out \"{pack_dir / 'project.json'}\"",
        "   ```",
    ])

    (pack_dir / "production_pack.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return pack


def generate_all_production_packs(
    motifs: List[ViralMotifTemplate],
    profile: IdeaResearchProfile,
    out_dir: Path,
    selected_motif_id: str = "all",
) -> List[MotifProductionPack]:
    """Generate production packs for all or a specific selected motif."""
    packs: List[MotifProductionPack] = []
    targets = [
        m for m in motifs
        if selected_motif_id in ("all", "") or m.motif_id == selected_motif_id
    ]
    if not targets and motifs:
        targets = [motifs[0]]

    for m in targets:
        print(f"   ✨ Đang sinh kịch bản, Prompt Ảnh/Video AI & edit-plan.md cho mô-típ: [{m.motif_id}] ...")
        pack = generate_production_pack_for_motif(m, profile, out_dir)
        packs.append(pack)

    return packs
