"""Which Google Flow video model renders which scene.

Most scenes are filler that the cheap, fast default model (Omni 1.2 Flash) renders well enough. A few scenes decide
whether a video goes viral (the hook, the moment that proves the claim, the hero shot where the packaging must be
readable). Those "key scenes" are rendered with the premium model (Veo 3 Quality): more detail, steadier motion,
legible text. Premium renders cost far more Flow credits, so they are capped.

Per scene, the model is decided in this order:
  1. `video_model` set explicitly to a model key  -> that model (`auto` or empty means "no explicit choice")
  2. `key_scene` is true                           -> `veo3-quality`
  3. otherwise                                     -> `omni-flash` (the default)
"""
from __future__ import annotations

import math
import re
from typing import Dict, List, Optional, Sequence, Tuple

DEFAULT_MODEL = "omni-flash"
PREMIUM_MODEL = "veo3-quality"
AUTO = "auto"
MODE_AUTO = AUTO
INPUT_INGREDIENTS = "ingredients"
INPUT_FRAMES = "frames"
MODE_INGREDIENTS = INPUT_INGREDIENTS
MODE_FRAMES = INPUT_FRAMES
INPUT_MODES: Dict[str, dict] = {
    AUTO: {
        "label": "Tự động (Thành phần / Khung hình theo cảnh)",
        "hint": "Có ảnh/prompt Khung cuối thì dùng Khung hình Đầu → Cuối; còn lại dùng Thành phần (tối đa 5 ảnh)",
    },
    INPUT_INGREDIENTS: {
        "label": "Thành phần (tối đa 5 ảnh tham chiếu)",
        "hint": "Đính kèm 1–5 ảnh sản phẩm / nhân vật / bối cảnh vào thanh câu lệnh",
    },
    INPUT_FRAMES: {
        "label": "Khung hình Đầu → Cuối (cảnh khó / biến đổi vật lý)",
        "hint": "Khóa chặt Khung Bắt đầu và Khung Kết thúc trong Google Flow cho cảnh hòa tan, biến hình, trước/sau",
    },
}

# key -> label shown to people, keywords every word of which must appear (case-insensitive) in Flow's model option
MODELS: Dict[str, dict] = {
    "omni-flash": {"label": "Omni 1.2 Flash", "keywords": ["omni", "1.2", "flash"], "tier": "standard", "hint": "Nhanh, rẻ (khoảng 24 tín dụng/clip 8 giây): cảnh thường"},
    "veo3-quality": {"label": "Veo 3 Quality", "keywords": ["veo", "quality"], "tier": "premium", "hint": "Chất lượng cao, khoảng 100 tín dụng/clip 8 giây (gấp hơn 4 lần): cảnh quyết định video viral"},
}


def catalog() -> List[dict]:
    """The models for the UI combobox, plus the `auto` entry."""
    return [{"key": AUTO, "label": "Tự động (theo cảnh quan trọng)", "tier": "auto", "hint": "Cảnh quan trọng dùng Veo 3 Quality, còn lại dùng Omni 1.2 Flash"}] + [
        {"key": k, "label": v["label"], "tier": v["tier"], "hint": v["hint"]} for k, v in MODELS.items()
    ]


def normalize(value: Optional[str]) -> str:
    """A valid model key or `auto`; empty/None -> `auto`. Unknown names return themselves (validation reports them)."""
    v = str(value or "").strip().lower()
    return AUTO if v in ("", AUTO) else v


def is_valid(value: Optional[str]) -> bool:
    return normalize(value) == AUTO or normalize(value) in MODELS


def resolve(scene: dict) -> str:
    """The model key a scene will be rendered with."""
    chosen = normalize(scene.get("video_model"))
    if chosen in MODELS:
        return chosen
    return PREMIUM_MODEL if int(scene.get("key_scene") or 0) else DEFAULT_MODEL


def label(key: str) -> str:
    return MODELS.get(key, {}).get("label", key)


def keywords(key: str) -> Sequence[str]:
    return MODELS.get(key, {}).get("keywords", [])


def option_pattern(key: str):
    """Regex matching Flow's model option text for `key` (all keywords, any order)."""
    kws = keywords(key)
    return re.compile("".join(f"(?=.*{re.escape(k)})" for k in kws), re.IGNORECASE | re.DOTALL) if kws else None


def text_matches(key: str, text: str) -> bool:
    pat = option_pattern(key)
    return bool(pat and pat.search(text or ""))


def group_scenes(scenes: List[dict]) -> List[Tuple[str, List[dict]]]:
    """Scenes grouped by model, default model first (it is the cheap bulk), each group in scene order."""
    groups: Dict[str, List[dict]] = {}
    for sc in scenes:
        groups.setdefault(resolve(sc), []).append(sc)
    ordered = sorted(groups, key=lambda k: (k != DEFAULT_MODEL, k))
    return [(k, groups[k]) for k in ordered]


def premium_budget(scene_count: int) -> int:
    """How many scenes may use the premium model: a quarter of the video, at least 2."""
    return max(2, int(math.ceil(scene_count * 0.25)))


def input_mode_catalog() -> List[dict]:
    """Video input modes for the Web Studio combobox (`auto`, `ingredients`, `frames`)."""
    return [{"key": k, "label": v["label"], "hint": v["hint"]} for k, v in INPUT_MODES.items()]


def normalize_input_mode(value: Optional[str]) -> str:
    v = str(value or "").strip().lower()
    return AUTO if v in ("", AUTO) else v


def is_valid_input_mode(value: Optional[str]) -> bool:
    return normalize_input_mode(value) in INPUT_MODES


def uses_frames_mode(scene: Optional[dict]) -> bool:
    """True when `scene` should render in Google Flow's `Khung hình` (Start -> End frame) mode."""
    sc = scene or {}
    mode = normalize_input_mode(sc.get("video_input_mode"))
    if mode == INPUT_FRAMES:
        return True
    if mode == INPUT_INGREDIENTS:
        return False
    return any(
        bool(str(sc.get(k) or "").strip())
        for k in ("start_frame_relpath", "end_frame_relpath", "end_image_prompt")
    )


def check_plan_scenes(scenes: List[dict]) -> Tuple[List[str], List[str]]:
    """(errors, warnings) about the model / input-mode / key-scene fields of the scenes of a plan."""
    from vforge.flow import image_models

    errors: List[str] = []
    warnings: List[str] = []
    for idx, sc in enumerate(scenes, 1):
        if "video_model" in sc and not is_valid(sc.get("video_model")):
            valid = ", ".join([AUTO] + list(MODELS))
            errors.append(f"Cảnh #{idx:02d}: `video_model` = `{sc.get('video_model')}` không hợp lệ (chọn một trong: {valid}).")
        if "image_model" in sc and not image_models.is_valid(sc.get("image_model")):
            valid_img = ", ".join([image_models.AUTO] + list(image_models.MODELS))
            errors.append(f"Cảnh #{idx:02d}: `image_model` = `{sc.get('image_model')}` không hợp lệ (chọn một trong: {valid_img}).")
        if "video_input_mode" in sc and not is_valid_input_mode(sc.get("video_input_mode")):
            valid_im = ", ".join(INPUT_MODES)
            errors.append(f"Cảnh #{idx:02d}: `video_input_mode` = `{sc.get('video_input_mode')}` không hợp lệ (chọn một trong: {valid_im}).")
    if errors or not scenes:
        return errors, warnings
    n = len(scenes)
    premium = [i for i, sc in enumerate(scenes, 1) if resolve(sc) == PREMIUM_MODEL]
    budget = premium_budget(n)
    if n >= 5 and not premium:
        warnings.append(
            "Chưa có cảnh quan trọng nào (`key_scene: true`): cảnh hook mở đầu, cảnh chứng minh điểm đột biến và cảnh sản phẩm/CTA cuối nên dùng model Veo 3 Quality. "
            "Đặt `key_scene` và `key_reason` trong plan.json hoặc chạy `vf scene-model <slug> --scenes 1,8 --key --reason \"...\"`."
        )
    if len(premium) > budget:
        warnings.append(f"{len(premium)} cảnh dùng Veo 3 Quality (cảnh {', '.join(map(str, premium))}), vượt mức khuyến nghị {budget} cảnh cho video {n} cảnh: tốn nhiều credit Flow. Chỉ giữ cảnh thật sự quyết định video viral.")
    if n >= 5 and premium and 1 not in premium and not str(scenes[0].get("video_model") or "").strip().lower() == DEFAULT_MODEL:
        warnings.append("Cảnh #01 (hook, 3 giây đầu quyết định người xem có dừng lại) chưa dùng Veo 3 Quality. Nếu không cố ý, đặt `key_scene: true` cho cảnh 1.")
    for i in premium:
        sc = scenes[i - 1]
        if int(sc.get("key_scene") or 0) and not str(sc.get("key_reason") or "").strip():
            warnings.append(f"Cảnh #{i:02d}: là cảnh quan trọng nhưng thiếu `key_reason` (vì sao cảnh này quyết định video viral).")
    return errors, warnings
