"""How long to wait for Google Flow. A fixed ~4 minute limit gave up on clips that Flow then finished (credits spent, clip
on Flow, toolkit reporting an error). The deadline here stretches while Flow still shows work in progress and when clips
keep arriving, learns from the clips of this run, and only then ends at a hard ceiling.

Pure logic (the clock is injectable), so it is unit-tested without a browser.
"""
from __future__ import annotations

import statistics
import time
from typing import Callable, List, Optional

from vforge.config import defaults


class AdaptiveDeadline:
    """`expired(...)` is asked on every poll of a wave.

    - Until `base` seconds nothing expires.
    - After `base`, it keeps waiting while Flow still has `rendering_cards > 0`, up to `hard_max`.
    - Every clip that completes adds `progress_bonus` seconds (never beyond `hard_max`): a wave that is delivering is not stuck.
    - After `base`, with nothing rendering any more, it ends after `idle_grace` seconds (a late card may still mount).
    `learn(seconds)` feeds the duration of a finished clip; later waves start from ~1.6x the median of what was seen."""

    def __init__(
        self,
        base: float,
        hard_max: float,
        idle_grace: float = 45.0,
        progress_bonus: float = 60.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.base = float(base)
        self.hard_max = max(float(hard_max), float(base))
        self.idle_grace = float(idle_grace)
        self.progress_bonus = float(progress_bonus)
        self.clock = clock
        self.t0 = clock()
        self.bonus = 0.0
        self.completed = 0
        self._idle_since: Optional[float] = None

    def elapsed(self) -> float:
        return self.clock() - self.t0

    def note_completed(self, n: int = 1) -> None:
        self.completed += n
        self.bonus += self.progress_bonus * n
        self._idle_since = None

    def limit(self) -> float:
        return min(self.hard_max, self.base + self.bonus)

    def expired(self, rendering_cards: int) -> bool:
        el = self.elapsed()
        if el >= self.hard_max:
            return True
        if el < self.limit():
            return False
        if rendering_cards > 0:  # Flow is still working: do not give up on a clip that is about to arrive
            self._idle_since = None
            return False
        now = self.clock()
        if self._idle_since is None:
            self._idle_since = now
        return now - self._idle_since >= self.idle_grace


def learned_base(observed: List[float], fallback: float, hard_max: float) -> float:
    """Wait budget for the next wave: ~1.6x the median render time seen in this run (+30 s), never below `fallback`
    and never above `hard_max`. With nothing observed yet it is `fallback`."""
    if not observed:
        return float(fallback)
    guess = statistics.median(observed) * 1.6 + 30.0
    return float(max(fallback, min(hard_max, guess)))


def video_deadline(n_scenes_in_wave: int, observed: Optional[List[float]] = None, clock: Callable[[], float] = time.time) -> AdaptiveDeadline:
    base = float(defaults.get("flow_video_wait_sec")) + 25.0 * max(0, n_scenes_in_wave - 1)
    hard = float(defaults.get("flow_video_max_wait_sec"))
    return AdaptiveDeadline(learned_base(observed or [], base, hard), hard, clock=clock)


def image_deadline(n_scenes_in_wave: int = 1, clock: Callable[[], float] = time.time) -> AdaptiveDeadline:
    base = float(defaults.get("flow_image_wait_sec")) + 15.0 * max(0, n_scenes_in_wave - 1)
    return AdaptiveDeadline(base, float(defaults.get("flow_image_max_wait_sec")), idle_grace=30.0, clock=clock)
