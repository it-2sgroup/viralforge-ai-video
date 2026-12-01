"""Which Google Flow image model renders each scene's first-frame / end-frame.

Google Flow currently offers three Nano Banana image models in the settings menu (`<flow-menu-item>` without the
`.model-select-option` class that video models use):
  - `nano-banana-2.1`  -> "Nano Banana 2.1"   (fast default, 0 credits)
  - `nano-banana-pro`  -> "Nano Banana Pro"   (high detail, complex packaging & lighting)
  - `nano-banana-lite` -> "Nano Banana 2 Lite" (lightweight fast variant)

Per scene, the image model is decided in this order:
  1. `sc["image_model"]` explicitly set to a known model key (or Flow label)
  2. `defaults.get("image_model")` (configurable via `FLOW_IMAGE_MODEL` in `.env` or `image_model` in `config.json`)
  3. `nano-banana-2.1` fallback
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

from vforge.config import defaults

DEFAULT_MODEL = "nano-banana-2.1"
PRO_MODEL = "nano-banana-pro"
LITE_MODEL = "nano-banana-lite"
AUTO = "auto"

MODELS: Dict[str, dict] = {
    "nano-banana-2.1": {
        "label": "Nano Banana 2.1",
        "keywords": ["nano", "banana", "2.1"],
        "tier": "standard",
        "hint": "Nhanh, ổn định (0 tín dụng): tạo ảnh first-frame tiêu chuẩn",
    },
    "nano-banana-pro": {
        "label": "Nano Banana Pro",
        "keywords": ["nano", "banana", "pro"],
        "tier": "premium",
        "hint": "Chi tiết cao, bám sát chữ trên bao bì và vật lý ánh sáng phức tạp",
    },
    "nano-banana-lite": {
        "label": "Nano Banana 2 Lite",
        "keywords": ["nano", "banana", "lite"],
        "tier": "fast",
        "hint": "Nhẹ, tốc độ phản hồi nhanh",
    },
}

_LABEL_ALIASES: Dict[str, str] = {
    "nano banana 2.1": "nano-banana-2.1",
    "nano banana": "nano-banana-2.1",
    "nanobanana": "nano-banana-2.1",
    "nano banana pro": "nano-banana-pro",
    "nanobananapro": "nano-banana-pro",
    "pro": "nano-banana-pro",
    "nano banana 2 lite": "nano-banana-lite",
    "nano banana lite": "nano-banana-lite",
}


def catalog() -> List[dict]:
    """Image models for the Web Studio combobox, plus `auto` (uses workspace default)."""
    return [
        {
            "key": AUTO,
            "label": "Tự động (theo mặc định dự án)",
            "tier": "auto",
            "hint": "Dùng model ảnh cấu hình trong FLOW_IMAGE_MODEL / config.json (mặc định Nano Banana 2.1)",
        }
    ] + [{"key": k, "label": v["label"], "tier": v["tier"], "hint": v["hint"]} for k, v in MODELS.items()]


def normalize(value: Optional[str]) -> str:
    """Normalize a key or human label (e.g. 'Nano Banana Pro' -> 'nano-banana-pro', '' -> 'auto')."""
    raw = str(value or "").strip()
    if not raw:
        return AUTO
    low = re.sub(r"\s+", " ", raw.lower())
    if low == AUTO:
        return AUTO
    if low in MODELS:
        return low
    if low in _LABEL_ALIASES:
        return _LABEL_ALIASES[low]
    for k, meta in MODELS.items():
        if all(kw in low for kw in meta["keywords"]):
            return k
    return low


def is_valid(value: Optional[str]) -> bool:
    norm = normalize(value)
    return norm == AUTO or norm in MODELS


def default_key() -> str:
    """The configured default image model key from `defaults.get('image_model')`."""
    try:
        cfg = normalize(defaults.get("image_model"))
    except Exception:
        cfg = DEFAULT_MODEL
    return cfg if cfg in MODELS else DEFAULT_MODEL


def resolve(scene: Optional[dict] = None) -> str:
    """The image model key a scene will render with."""
    chosen = normalize((scene or {}).get("image_model"))
    if chosen in MODELS:
        return chosen
    return default_key()


def label(key: str) -> str:
    return MODELS.get(key, {}).get("label", key)


def keywords(key: str) -> Sequence[str]:
    return MODELS.get(key, {}).get("keywords", [])


def option_pattern(key: str):
    """Regex matching Flow's `<flow-menu-item>` text for `key` (all keywords, any order, ignoring emoji)."""
    kws = keywords(key)
    return re.compile("".join(f"(?=.*{re.escape(k)})" for k in kws), re.IGNORECASE | re.DOTALL) if kws else None


def text_matches(key: str, text: str) -> bool:
    pat = option_pattern(key)
    return bool(pat and pat.search(text or ""))


def group_scenes(scenes: List[dict]) -> List[Tuple[str, List[dict]]]:
    """Group scenes by resolved image model, default model first, preserving scene order within each group."""
    groups: Dict[str, List[dict]] = {}
    for sc in scenes:
        groups.setdefault(resolve(sc), []).append(sc)
    ordered = sorted(groups, key=lambda k: (k != DEFAULT_MODEL, k))
    return [(k, groups[k]) for k in ordered]
