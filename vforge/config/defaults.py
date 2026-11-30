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
    "speed_multiplier": 1.55,  # every scene clip is sped up by this factor in post
    "speed_min": 0.5,
    "speed_max": 2.5,
    # Models (labels as shown in Google Flow / ElevenLabs)
    "image_model": "Nano Banana 2.1",
    "video_model": "Omni 1.2 Flash",
    "voice_model": "eleven_v3",
    "voice_id": "pNInz6obpgDQGcFmaJgB",  # a public ElevenLabs premade voice; set your own in .env
    # Sound and picture of the assembled master
    "loudness_lufs": -14.0,
    "true_peak_db": -1.0,
    "render_fps": 24,
    # Google Flow
    "flow_url": "https://flow.google.com",
    "parallel_window": 5,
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
    "video_model": "FLOW_VIDEO_MODEL",
    "voice_model": "ELEVENLABS_MODEL_ID",
    "voice_id": "ELEVENLABS_VOICE_ID",
    "parallel_window": "FLOW_PARALLEL_WINDOW",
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


def locked_models() -> Dict[str, str]:
    """The model block written into a new project.json / exported plan."""
    return {
        "image_model": get("image_model"),
        "video_model": get("video_model"),
        "voice_model": get("voice_model"),
        "voice_id": get("voice_id"),
    }
