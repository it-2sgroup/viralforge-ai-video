"""Every default value of the pipeline lives here, so that nothing project-specific is scattered through the code.

Lookup order of `get(key)`:
  1. the environment variable listed in ENV_OVERRIDES (also loaded from <workspace>/.env),
  2. `<workspace>/config.json` ({"speed_multiplier": 1.4, "language": "en", ...}),
  3. DEFAULTS below.
Values are cast to the type of the default. Unknown keys raise KeyError (a typo must not silently fall back).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

DEFAULTS: Dict[str, Any] = {
    # Video shape
    "aspect_ratio": "9:16",
    "target_duration_sec": 37.5,  # length of the final master, i.e. AFTER the speed-up
    "scene_count": 9,
    "min_scene_duration_sec": 1.5,
    "max_scene_duration_sec": 6.0,  # maximum duration per scene (and maximum clip length requested on Google Flow)
    "flow_video_duration_sec": 6,  # max seconds requested on Google Flow's duration control (4..6s, never hardcoded 8s)
    "max_ref_images": 5,  # max reference images attached per scene in Google Flow Ingredients mode
    "speed_multiplier": 1.55,  # every scene clip is sped up by this factor in post
    "speed_min": 0.5,
    "speed_max": 2.5,
    # Models (labels as shown in Google Flow / ElevenLabs)
    "image_model": "Nano Banana 2.1",
    "video_model": "Omni 1.2 Flash",
    "voice_model": "eleven_v3",
    "voice_id": "pNInz6obpgDQGcFmaJgB",  # a public ElevenLabs premade voice (Adam, male); set your own in .env
    "voice_gender": "",  # 'male' | 'female' | '' (no requirement): `vf preflight` checks the voice against it
    # Sound and picture of the assembled master
    "loudness_lufs": -14.0,
    "true_peak_db": -1.0,
    "render_fps": 24,
    "render_resolution": "720p",  # '720p' (fast default) or '1080p' (Full HD Lanczos + CAS upscale)
    "upscale_preset": "crisp",  # 'crisp' | 'ultra' | 'fast' | 'realesrgan'
    "upscale_crf": 17,
    "realesrgan_bin": "",  # optional path to realesrgan-ncnn-vulkan binary
    # Google Flow
    "flow_url": "https://flow.google.com",
    "parallel_window": 1,  # scenes sent to Flow at once. 1 = one at a time (safe); >1 risks results going to the wrong scene
    "flow_video_wait_sec": 240,  # base wait for a video wave; stretches while Flow still renders, up to the max below
    "flow_video_max_wait_sec": 900,
    "flow_image_wait_sec": 120,
    "flow_image_max_wait_sec": 300,
    "flow_poll_image_ms": 2000,  # how often the worker looks at Flow while an image renders
    "flow_poll_video_ms": 2500,  # ... while a video renders (the expensive card scan runs less often, see render.py)
    "min_image_short_side": 540,  # a saved scene image whose short side is smaller is a thumbnail and is rejected
    # Audience (used by research queries and prompt scaffolds)
    "language": "vi",
    "market": "VN",
    # Local servers
    "studio_host": "127.0.0.1",
    "studio_port": 8765,
    "editor_port": 3100,
}

ENV_OVERRIDES: Dict[str, str] = {
    "aspect_ratio": "DEFAULT_ASPECT_RATIO",
    "speed_multiplier": "DEFAULT_SPEED_MULTIPLIER",
    "max_scene_duration_sec": "MAX_SCENE_DURATION_SEC",
    "flow_video_duration_sec": "FLOW_VIDEO_DURATION_SEC",
    "max_ref_images": "FLOW_MAX_REF_IMAGES",
    "image_model": "FLOW_IMAGE_MODEL",
    "video_model": "FLOW_VIDEO_MODEL",
    "voice_model": "ELEVENLABS_MODEL_ID",
    "voice_id": "ELEVENLABS_VOICE_ID",
    "render_resolution": "VF_RENDER_RESOLUTION",
    "upscale_preset": "VF_UPSCALE_PRESET",
    "realesrgan_bin": "REALESRGAN_BIN",
    "parallel_window": "FLOW_PARALLEL_WINDOW",
    "flow_video_wait_sec": "FLOW_VIDEO_WAIT_SEC",
    "flow_video_max_wait_sec": "FLOW_VIDEO_MAX_WAIT_SEC",
    "flow_image_wait_sec": "FLOW_IMAGE_WAIT_SEC",
    "flow_image_max_wait_sec": "FLOW_IMAGE_MAX_WAIT_SEC",
    "min_image_short_side": "VF_MIN_IMAGE_SHORT_SIDE",
    "flow_poll_image_ms": "FLOW_POLL_IMAGE_MS",
    "flow_poll_video_ms": "FLOW_POLL_VIDEO_MS",
    "voice_gender": "VF_VOICE_GENDER",
    "studio_port": "VF_STUDIO_PORT",
    "editor_port": "VF_EDITOR_PORT",
    "language": "VF_LANGUAGE",
    "market": "VF_MARKET",
}

CONFIG_FILE = "config.json"


def _workspace_config() -> Dict[str, Any]:
    try:
        from vforge.core import paths

        res = paths.get_resolution()
        if res.mode != "workspace":
            return {}
        data = json.loads((Path(res.path) / CONFIG_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _cast(value: Any, like: Any) -> Any:
    if isinstance(like, bool):
        return str(value).strip().lower() in ("1", "true", "yes", "on")
    if isinstance(like, int):
        return int(float(value))
    if isinstance(like, float):
        return float(value)
    return str(value)


def get(key: str) -> Any:
    default = DEFAULTS[key]
    env_name = ENV_OVERRIDES.get(key)
    if env_name:
        raw = (os.environ.get(env_name) or "").strip()
        if raw:
            try:
                return _cast(raw, default)
            except ValueError:
                pass
    if key in (cfg := _workspace_config()):
        try:
            return _cast(cfg[key], default)
        except (TypeError, ValueError):
            pass
    return default


def speed(value: Any = None) -> float:
    """A playback speed: `value` when given (clamped to the allowed range), else the configured default."""
    try:
        chosen = float(value) if value not in (None, "", 0, 0.0) else float(get("speed_multiplier"))
    except (TypeError, ValueError):
        chosen = float(get("speed_multiplier"))
    return max(float(get("speed_min")), min(float(get("speed_max")), chosen))


def clamp_scene_duration(value: Any, fallback: float = 3.0) -> float:
    """Clamp a scene's `duration_sec` into `[min_scene_duration_sec, max_scene_duration_sec]` (default 1.5s..6.0s)."""
    lo = max(0.5, float(get("min_scene_duration_sec")))
    hi = max(lo, float(get("max_scene_duration_sec")))
    try:
        chosen = float(value) if value not in (None, "", 0, 0.0) else float(fallback)
    except (TypeError, ValueError):
        chosen = float(fallback)
    return round(max(lo, min(hi, chosen)), 2)


def flow_video_seconds(scene_duration_sec: Any = None, speed_multiplier: Any = None) -> int:
    """Target raw video duration (in integer seconds, 4..max_cap) to request on Google Flow's duration control.

    Flow supports 4..8s, and the toolkit caps per-scene Flow generation at `flow_video_duration_sec` (default 6s)
    so scenes never waste credits or stall on hardcoded 8s padding."""
    import math

    cap = max(4, min(8, int(get("flow_video_duration_sec"))))
    if scene_duration_sec in (None, "", 0, 0.0):
        return cap
    try:
        spd = speed(speed_multiplier)
        raw_needed = int(math.ceil(float(scene_duration_sec) * max(1.0, spd)))
    except (TypeError, ValueError):
        return cap
    return max(4, min(cap, raw_needed))


def locked_models() -> Dict[str, str]:
    """The model block written into a new project.json / exported plan."""
    return {
        "image_model": get("image_model"),
        "video_model": get("video_model"),
        "voice_model": get("voice_model"),
        "voice_id": get("voice_id"),
    }
