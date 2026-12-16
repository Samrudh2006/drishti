"""The living mark: an eye whose lens is the pupil, driven by real agent state.

The mark is not decoration and it is not on a timer. Every position it takes is a
function of the state the agent is actually in, so it can never suggest that
something is happening when nothing is:

* `idle`   - still. No animation at all, because an idle animation is what makes
             a desktop widget annoying within a day.
* `listening` - the lens opens a little and the pupil drifts toward the cursor,
             so the user can see what it is attending to.
* `thinking` - the pupil makes a small circular sweep, the one motion that reads
             as "working" without claiming progress.
* `acting` - the pupil centres, and blinks once when the action completes.
* `error`  - the pupil contracts and the mark takes a red tint.

`MarkState` carries the time and the cursor, so the whole thing is a pure
function of (phase, elapsed, cursor) and is tested without a screen.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .theme import PillTheme

PHASES = ("idle", "listening", "thinking", "acting", "error")


@dataclass(frozen=True)
class MarkState:
    phase: str = "idle"
    t: float = 0.0
    cursor: tuple[float, float] = (0.0, 0.0)
    blink_at: float | None = None

    def animates(self) -> bool:
        """Whether anything about this mark changes over time."""
        return self.phase != "idle"


def blink_progress(state: MarkState, theme: PillTheme) -> float | None:
    """0..1 through a single blink, or None when no blink is running."""
    if state.blink_at is None:
        return None
    elapsed = state.t - state.blink_at
    if elapsed < 0 or elapsed > theme.blink_seconds:
        return None
    return elapsed / theme.blink_seconds


def lens_openness(state: MarkState, theme: PillTheme) -> float:
    """How open the lens is, 0..1.2. A blink closes it briefly."""
    base = theme.lens_listening if state.phase == "listening" else 1.0
    if state.phase == "error":
        base *= theme.lens_error
    progress = blink_progress(state, theme)
    if progress is not None:
        base *= 1.0 - math.sin(math.pi * progress) * 0.92
    return base


def pupil_offset(state: MarkState, theme: PillTheme) -> tuple[float, float]:
    """The pupil's offset inside the lens, in lens radii (-1..1)."""
    if state.phase == "listening":
        dx = max(-1.0, min(1.0, state.cursor[0])) * theme.drift
        dy = max(-1.0, min(1.0, state.cursor[1])) * theme.drift
        return (dx, dy)
    if state.phase == "thinking":
        angle = 2.0 * math.pi * (state.t / theme.sweep_seconds)
        return (math.cos(angle) * theme.sweep, math.sin(angle) * theme.sweep)
    return (0.0, 0.0)


def pupil_radius(state: MarkState, theme: PillTheme) -> float:
    """The pupil's radius as a fraction of the lens height."""
    base = theme.pupil_radius
    if state.phase == "error":
        return base * theme.pupil_error
    if state.phase == "listening":
        return base * 1.06
    return base


def mark_tint(state: MarkState, theme: PillTheme) -> tuple[int, int, int, int]:
    """The mark's colour: the normal ink, or the error tint."""
    if state.phase == "error":
        return theme.mark_error
    if state.phase == "acting":
        return theme.mark_acting
    if state.phase == "listening":
        return theme.wave_colour  # marigold: the live state, in the brand's live colour
    return theme.mark_lens


def mark_from_phase(phase: str) -> str:
    """The pill's phase, mapped onto the mark's five states."""
    return {
        "hold": "idle",
        "listen": "listening",
        "confirm": "thinking",
        "say": "thinking",
        "plan": "acting",
        "stopped": "idle",
        "error": "error",
    }.get(phase, "idle")
