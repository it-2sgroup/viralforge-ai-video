"""Edit plan in the format of the current `short-video-kit` (a Scenes table + an Overlays table, columns found by name).

`vf edit` exports a pack for the kit: the clips of the video (`shot_NN.mp4`), the voice-over when there is one, and this
`edit-plan.md`, which `plan_to_project.py` compiles into a Remotion `project.json`. The plan describes what the master
already is: every scene is one clip of exactly the planned length, already at the project speed, so the plan cuts
nothing and speeds nothing up again (a scene whose trimmed shot is missing falls back to its raw 8-second clip with a
`Speed` of the project speed).
"""
from __future__ import annotations

import re
from typing import List, Optional

PLAYBOOK = "product-demo"
VALID_TRANSITIONS = {"fade", "slide", "wipe", "iris", "pushcut", "zoomthrough", "blurdissolve", "whip", "flip", "crosszoom", "cut"}
# phase label words -> the playbook's beat type
_BEATS = (
    ("HOOK", "HOOK"), ("PROBLEM", "PROBLEM"), ("PAIN", "PROBLEM"), ("REVEAL", "REVEAL"), ("PROOF", "REVEAL"),
    ("TWIST", "REVEAL"), ("CTA", "CTA-CLOSE"), ("CLOSE", "CTA-CLOSE"),
)
_CAMERA_OK = re.compile(r"^(?:(?:push|pull)\s+[\d.]+\s*>\s*[\d.]+|pan\s+(?:left|right|up|down)(?:\s+\d+%)?|hold(?:\s+[\d.]+)?)$", re.IGNORECASE)


def cell(text: Optional[str]) -> str:
    """One table cell: no pipes, no line breaks."""
    return " ".join(str(text or "").replace("|", "/").split())


def beat_type(phase_label: str, order: int, total: int) -> str:
    label = (phase_label or "").upper()
    for word, beat in _BEATS:
        if word in label:
            return beat
    if order == 1:
        return "HOOK"
    if order == total:
        return "CTA-CLOSE"
    return "DEMO"


def transition(raw: str, order: int) -> str:
    if order == 1:
        return "–"
    first = (raw or "").strip().split(" ")[0].lower()
    return (raw or "").strip() if first in VALID_TRANSITIONS else "cut"


def camera(raw: str) -> str:
    """The scene's camera move when the kit understands it; blank otherwise (the compiler then uses its own pattern)."""
    text = cell(raw)
    return text if _CAMERA_OK.match(text) else ""


def overlay_rows(scenes: List[dict], starts: List[float], ends: List[float]) -> List[str]:
    rows: List[str] = []
    total = len(scenes)
    for i, sc in enumerate(scenes):
        text = cell(sc.get("on_screen_text"))
        if not text:
            continue
        order = i + 1
        zone, tone = ("top", "–") if order == 1 else (("lower", "cta") if order == total else ("upper", "–"))
        rows.append(f"| {len(rows) + 1} | {starts[i]:.2f} | {max(ends[i] - 0.1, starts[i] + 0.5):.2f} | title | {zone} | {tone} | style=outline; lines={text} |")
    return rows


def build_edit_plan(title: str, scenes: List[dict], clip_names: List[str], speed: float, has_voice: bool, raw_clips: List[bool]) -> str:
    """The edit plan as Markdown. `scenes` are DB rows as dicts; `clip_names[i]` is the file of scene i inside `clips/`;
    `raw_clips[i]` is True when that file is the raw 8-second clip (it then gets a Speed column value)."""
    total = len(scenes)
    starts: List[float] = []
    ends: List[float] = []
    cursor = 0.0
    scene_rows: List[str] = []
    for i, sc in enumerate(scenes):
        order = i + 1
        dur = round(float(sc.get("duration_sec") or 4.0), 2)
        start, end = round(cursor, 2), round(cursor + dur, 2)
        cursor = end
        starts.append(start)
        ends.append(end)
        spd = f"{speed:g}x" if raw_clips[i] and abs(speed - 1.0) > 1e-6 else ""
        audio = "VO" if has_voice and cell(sc.get("voiceover_vi")) else "–"
        scene_rows.append(
            f"| {order} | {start:.2f} | {end:.2f} | {clip_names[i]} | 0.0 | {beat_type(sc.get('phase_label') or '', order, total)} | "
            f"{transition(sc.get('transition_type') or '', order)} | {camera(sc.get('camera_move') or '')} | {spd} | {cell(sc.get('description_vi'))} | {audio} |"
        )
    lines = [
        f"# Edit Plan — {cell(title)}",
        "",
        f"**Playbook:** {PLAYBOOK}  ",
        "**Platform:** tiktok  ",
        f"**Target runtime:** {cursor:.1f}s  ",
        "**Subject:** exported from ViralForge; every scene is one finished clip of the planned length",
        "",
        "## Scenes",
        "",
        "| # | Start | End | Source | In | Type | Transition | Camera | Speed | Shot | Audio |",
        "|---|-------|-----|--------|----|------|------------|--------|-------|------|-------|",
        *scene_rows,
        "",
        "## Overlays",
        "",
        "| # | Start | End | Component | Zone | Tone | Content |",
        "|---|-------|-----|-----------|------|------|---------|",
        *overlay_rows(scenes, starts, ends),
        "",
        "## Voiceover script",
        "",
        "| Scene | Line |",
        "|-------|------|",
        *[f"| {i + 1} | {cell(sc.get('voiceover_vi'))} |" for i, sc in enumerate(scenes) if cell(sc.get("voiceover_vi"))],
        "",
    ]
    return "\n".join(lines)
