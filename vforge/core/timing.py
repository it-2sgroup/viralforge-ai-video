"""Wall-clock timing of every step of a video, stored in `projects/<slug>/project.json` under `timings`.

`vf time <slug>` reads it back, so the real time to make one video is a measurement, not a guess. Recording never breaks
the command that is timed: any problem with the file is swallowed.

    "timings": {"events": [{"step": "gen:videos", "started_at": "2026-12-05T09:00:00+0700",
                            "ended_at": "...", "seconds": 412.3, "ok": true, "note": ""}]}
"""
from __future__ import annotations

import contextlib
import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

MAX_EVENTS = 500
ISO = "%Y-%m-%dT%H:%M:%S%z"


def _manifest(pdir: Path) -> Path:
    return Path(pdir) / "project.json"


def _read(pdir: Path) -> Optional[dict]:
    try:
        data = json.loads(_manifest(pdir).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write(pdir: Path, data: dict) -> None:
    _manifest(pdir).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def begin(pdir: Path, step: str, note: str = "") -> bool:
    """Open an event for `step`. False (and no effect) when the project has no readable project.json."""
    try:
        data = _read(pdir)
        if data is None:
            return False
        events: List[dict] = data.setdefault("timings", {}).setdefault("events", [])
        events.append({"step": step, "started_at": time.strftime(ISO), "_t0": time.time(), "ended_at": None, "seconds": None, "ok": None, "note": note})
        del events[:-MAX_EVENTS]
        _write(pdir, data)
        return True
    except Exception:
        return False


def end(pdir: Path, step: str, ok: bool = True, note: str = "") -> Optional[float]:
    """Close the most recent open event of `step`; returns its duration in seconds (None when nothing was open)."""
    try:
        data = _read(pdir)
        if data is None:
            return None
        events: List[dict] = (data.get("timings") or {}).get("events") or []
        for ev in reversed(events):
            if ev.get("step") == step and ev.get("ended_at") is None:
                seconds = round(max(0.0, time.time() - float(ev.pop("_t0", time.time()))), 1)
                ev.update({"ended_at": time.strftime(ISO), "seconds": seconds, "ok": bool(ok)})
                if note:
                    ev["note"] = note
                _write(pdir, data)
                return seconds
    except Exception:
        pass
    return None


@contextlib.contextmanager
def track(pdir: Path, step: str, note: str = "") -> Iterator[Dict[str, Any]]:
    """`with track(pdir, "gen:videos") as t: ...; t["ok"] = False` records the duration on exit (also on an exception)."""
    state: Dict[str, Any] = {"ok": True, "note": note}
    begun = begin(pdir, step, note)
    try:
        yield state
    except BaseException:
        state["ok"] = False
        raise
    finally:
        if begun:
            end(pdir, step, bool(state.get("ok")), str(state.get("note") or ""))


def run_timed(pdir: Path, step: str, fn: Callable[[], Optional[int]]) -> Optional[int]:
    """Run `fn()` (a command handler returning an exit code) and record its duration; exit code 0/None means ok."""
    with track(pdir, step) as state:
        code = fn()
        state["ok"] = code in (0, None)
        return code


def summary(pdir: Path) -> Dict[str, Any]:
    """Per-step totals plus the wall-clock span and the sum of the time actually spent working."""
    data = _read(pdir) or {}
    events = [e for e in ((data.get("timings") or {}).get("events") or []) if isinstance(e, dict)]
    steps: Dict[str, Dict[str, Any]] = {}
    active = 0.0
    open_steps: List[str] = []
    for ev in events:
        name = str(ev.get("step") or "?")
        row = steps.setdefault(name, {"step": name, "runs": 0, "failed": 0, "seconds": 0.0})
        row["runs"] += 1
        if ev.get("ended_at") is None:
            open_steps.append(name)
            continue
        if ev.get("ok") is False:
            row["failed"] += 1
        sec = float(ev.get("seconds") or 0.0)
        row["seconds"] = round(row["seconds"] + sec, 1)
        active += sec
    first = min((e["started_at"] for e in events if e.get("started_at")), default="")
    last = max((e["ended_at"] for e in events if e.get("ended_at")), default="")
    wall = None
    if first and last:
        try:
            wall = round(time.mktime(time.strptime(last, ISO)) - time.mktime(time.strptime(first, ISO)), 1)
        except ValueError:
            wall = None
    return {
        "events": len(events),
        "steps": sorted(steps.values(), key=lambda r: -r["seconds"]),
        "active_seconds": round(active, 1),
        "wall_seconds": wall,
        "first_started_at": first,
        "last_ended_at": last,
        "open_steps": open_steps,
    }


def clear(pdir: Path) -> bool:
    data = _read(pdir)
    if data is None or "timings" not in data:
        return False
    data.pop("timings", None)
    _write(pdir, data)
    return True


def fmt(seconds: Optional[float]) -> str:
    if seconds is None:
        return "?"
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return (f"{h}g " if h else "") + (f"{m}p " if (m or h) else "") + f"{sec}s"
