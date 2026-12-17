"""The living mark: a round lens with an iris ring and a catchlight, driven by real agent state.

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
    # The actions that have not finished pulsing yet, as times, and the moment this
    # state was built. Two actions inside one frame therefore both get a pulse: the
    # second starts when the first ends, rather than replacing it.
    pulses: tuple[float, ...] = ()
    now: float = 0.0

    def animates(self) -> bool:
        """Whether anything about this mark changes over time.

        Idle, stopped and error are still pictures: nothing in the mark's drawing
        on those is a function of the clock, so the widget's frame clock has no
        reason to run on them. An error panel repainting the same frame thirty
        times a second is exactly the permanent cost this widget cannot have on
        the laptop that is also running the screen agent.
        """
        return self.phase not in ("idle", "error") or bool(self.pulses)


def pulse_progress(state: MarkState, theme: PillTheme) -> float | None:
    """0..1 through the catchlight pulse that is running, or None.

    Pulses run back to back, in the order the actions happened, so an action that
    lands inside the same frame as the one before it is not swallowed: it starts
    when the previous pulse finishes. The caller bounds the list, which is what
    stops a burst of twenty steps pulsing for four seconds after the work stopped.
    """
    if not state.pulses:
        return None
    end = 0.0
    for at in sorted(state.pulses):
        begin = max(float(at), end)
        if begin <= state.now < begin + theme.pulse_seconds:
            return (state.now - begin) / theme.pulse_seconds
        end = begin + theme.pulse_seconds
    return None


def pulse_lift(progress: float | None, theme: PillTheme) -> float:
    """How far the catchlight is lifted, 0..1: a quick rise and a slower settle."""
    if progress is None:
        return 0.0
    rise = max(0.01, min(0.9, theme.pulse_rise))
    if progress < rise:
        return progress / rise
    settle = (progress - rise) / (1.0 - rise)
    return math.pow(max(0.0, 1.0 - settle), 1.6)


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


def pupil_scale(state: MarkState, theme: PillTheme) -> float:
    """How big the pupil and its iris ring are, as a multiple of the resting size."""
    if state.phase == "error":
        return theme.pupil_error
    if state.phase == "listening":
        return theme.pupil_listening
    return theme.pupil_scale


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
        "fetch": "thinking",
        "stopped": "idle",
        "error": "error",
    }.get(phase, "idle")


# --- the mark's geometry ------------------------------------------------------
# One shape, made of the theme's fractions: the lens, the iris ring inside it, the
# pupil and the catchlight. It lives here rather than in `draw.py` because the
# widget, the preview and the assets all have to draw the same mark, and because a
# shape built from fractions of its own box can be asserted without a screen.


@dataclass(frozen=True)
class Eye:
    """The mark's geometry for one state, in the box it is drawn in."""

    lens: tuple[float, float, float, float]  # x0, y0, x1, y1
    iris: tuple[float, float, float]  # centre x, centre y, radius
    pupil: tuple[float, float, float]
    glint: tuple[float, float, float]
    rim: int  # the outline's stroke width, in pixels
    inner: int  # the iris ring's stroke width, in pixels


def eye(box: tuple[float, float, float, float], state: MarkState, theme: PillTheme) -> Eye:
    """The mark for this state, sized by the box it is drawn in.

    Every length below is a fraction of that box, which is the whole reason the
    mark reads the same at 18 px in a step row and at 280 px in a film end card: a
    fixed two-pixel rim and a one-pixel ring are heavy at 30 px and gone at 280.
    """
    x0, y0, x1, y1 = box
    width = x1 - x0
    cx = (x0 + x1) / 2
    cy = (y0 + y1) / 2
    rx = width / 2
    ry = rx * theme.mark_aspect * max(0.05, min(1.2, lens_openness(state, theme)))
    lens = (cx - rx, cy - ry, cx + rx, cy + ry)

    iris_radius = rx * theme.mark_iris * pupil_scale(state, theme)
    dx, dy = pupil_offset(state, theme)
    iris_x = cx + dx * max(0.0, rx - iris_radius)
    iris_y = cy + dy * max(0.0, ry - iris_radius)
    pupil_radius = iris_radius * theme.mark_pupil
    # The catchlight sits on the lens, up and to the left, and its radius has a
    # floor of one pixel: at 30 px it has to be a cluster that says "lens" rather
    # than a dot that antialiases away.
    # The catchlight is the light, so it is what an action moves: it lifts and
    # settles once per action, which is what makes a press visible as a press.
    glint_radius = max(1.0, rx * theme.mark_glint) * (
        1.0 + theme.pulse_lift * pulse_lift(pulse_progress(state, theme), theme)
    )
    glint = (cx - rx * theme.mark_glint_x, cy - ry * theme.mark_glint_y, glint_radius)
    rim = max(1, int(round(width * theme.mark_rim)))
    return Eye(
        lens=lens,
        iris=(iris_x, iris_y, iris_radius),
        pupil=(iris_x, iris_y, pupil_radius),
        glint=glint,
        rim=rim,
        inner=max(1, rim - 1),
    )


# A step row reports what one step did, so it shows the same eye in the phase that
# matches it rather than a shape of its own. There is one vocabulary in the widget
# and this is the whole of the second mapping it needs.
STEP_MARKS: dict[str, str] = {
    "done": "thinking",
    "running": "acting",
    "failed": "error",
    "pending": "idle",
}


def step_mark(state: str) -> str | None:
    """The mark phase for a step row, or None when the row has no mark."""
    return STEP_MARKS.get(state)
