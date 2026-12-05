"""`<workspace>/autonomy.json`: what the PERSON has pre-approved, so the agent reads a file instead of asking each time.

The file is written by the person only. The agent never creates or edits it (`guard_hook` blocks writes to it), and
nothing in the toolkit writes it. Every key is optional; a missing file or key means "ask / use the safe default".

    {
      "allow_reference_download": false,   # `research-add` may download the reference videos without asking
      "skip_research_depth_gate": false,   # the person supplied a full script: plan-validate need not demand deep research
      "fallback_voice_id": "",             # ElevenLabs voice to use when the configured voice is rejected
      "max_retries": 1,                    # how many times a missing scene is retried automatically (0-5)
      "notes": "free text for the agent"
    }
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from vforge.core import database as core_db
from vforge.core import paths

FILE_NAME = "autonomy.json"
DEFAULT_MAX_RETRIES = 1
MAX_RETRIES_LIMIT = 5

DEFAULTS: Dict[str, Any] = {
    "allow_reference_download": False,
    "skip_research_depth_gate": False,
    "fallback_voice_id": "",
    "max_retries": DEFAULT_MAX_RETRIES,
    "notes": "",
}


def _file() -> Path:
    paths.require_workspace()  # no workspace, no autonomy file
    return Path(core_db.PROJECT_ROOT) / FILE_NAME


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def normalize(raw: Any) -> Dict[str, Any]:
    """Merge a parsed JSON value over DEFAULTS; wrong types fall back to the default (never raise)."""
    data = dict(DEFAULTS)
    if not isinstance(raw, dict):
        return data
    data["allow_reference_download"] = _truthy(raw.get("allow_reference_download", False))
    data["skip_research_depth_gate"] = _truthy(raw.get("skip_research_depth_gate", False))
    data["fallback_voice_id"] = str(raw.get("fallback_voice_id") or "").strip()
    try:
        retries = int(raw.get("max_retries", DEFAULT_MAX_RETRIES))
    except (TypeError, ValueError):
        retries = DEFAULT_MAX_RETRIES
    data["max_retries"] = max(0, min(MAX_RETRIES_LIMIT, retries))
    data["notes"] = str(raw.get("notes") or "")[:2000]
    return data


def load(path: Path | None = None) -> Dict[str, Any]:
    """Effective autonomy settings of the active workspace (defaults when the file is absent or unreadable)."""
    try:
        target = path or _file()
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, paths.WorkspaceError):
        return normalize(None)
    return normalize(raw)


def exists() -> bool:
    try:
        return _file().is_file()
    except paths.WorkspaceError:
        return False


def get(key: str) -> Any:
    return load()[key]
