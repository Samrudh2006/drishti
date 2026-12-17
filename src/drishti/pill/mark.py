"""The mark's vocabulary: seven states, his seven drawings, and nothing drawn here.

The mark is not decoration and it is not on a timer. Every picture it takes is a
function of the state the agent is actually in, so it can never suggest that
something is happening when nothing is:

* `hold`    - still. The eye at rest, lid open, pupil centred.
* `listen`  - the marigold ring around the iris: it is taking your words.
* `confirm` - the lid comes down and the iris turns to you: it has your words.
* `say`     - the lid half down and the iris brighter: your turn.
* `plan`    - the arc above the lid: it is working the steps out.
* `stopped` - two bars in the pupil: it stopped, and it will not go on.
* `error`   - the red-rust rim and the broken arc: it could not do it.

There are seven because he drew seven, and they are his drawings: this module
names the states and maps the pill's phases onto them, and `draw.STATE_MARKS`
says which file is which. Nothing in here draws a shape. There used to be a
fifth vocabulary of five moods of one flat ellipse, drawn from fractions of a
box; it survived only in the design-preview image after the panel moved to his
artwork, and a mark that survives in one picture is a mark that gets reused, so
it is gone.

What is left is the pulse: an action is still recorded as a pulse, because the
panel's clock and the model's own tests care when an action happened. His marks
are still pictures, so a pulse changes no pixels - it is the record that an
action landed, not a glow.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .theme import PillTheme

# His seven drawings, in the order the page shows them.
PHASES = ("hold", "listen", "confirm", "say", "plan", "stopped", "error")


@dataclass(frozen=True)
class MarkState:
    phase: str = "hold"
    t: float = 0.0
    cursor: tuple[float, float] = (0.0, 0.0)
    blink_at: float | None = None
    # The actions that have not finished pulsing yet, as times, and the moment this
    # state was built. Two actions inside one frame therefore both get a pulse: the
    # second starts when the first ends, rather than replacing it.
    pulses: tuple[float, ...] = ()
    now: float = 0.0

    def animates(self) -> bool:
        """Whether the panel's clock has anything to do in this state.

        This is about time, not about pixels: the run's elapsed clock and the
        pulse timers tick while work is in flight, so the panel repaints and this
        is True. What it paints is his drawing, unchanged, so the picture is the
        same from one frame to the next - the panel's own test asserts exactly
        that, and the two facts are not in conflict.
        """
        return self.phase not in ("hold", "stopped", "error") or bool(self.pulses)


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
    """How far a pulse has lifted, 0..1: a quick rise and a slower settle."""
    if progress is None:
        return 0.0
    rise = max(0.01, min(0.9, theme.pulse_rise))
    if progress < rise:
        return progress / rise
    settle = (progress - rise) / (1.0 - rise)
    return math.pow(max(0.0, 1.0 - settle), 1.6)


def mark_from_phase(phase: str) -> str:
    """The pill's phase, mapped onto the mark's seven states, one to one.

    `fetch` is the one phase with no drawing of its own: a download is work in
    flight, so it shows the arc the working state shows.
    """
    return {
        "hold": "hold",
        "listen": "listen",
        "confirm": "confirm",
        "say": "say",
        "plan": "plan",
        "fetch": "plan",
        "stopped": "stopped",
        "error": "error",
    }.get(phase, "hold")


# A step row reports what one step did, so it shows the drawing for that state
# rather than a shape of its own. One vocabulary, and this is the whole of the
# second mapping it needs.
STEP_MARKS: dict[str, str] = {
    "done": "confirm",
    "running": "plan",
    "failed": "error",
    "pending": "hold",
}


def step_mark(state: str) -> str | None:
    """The mark phase for a step row, or None when the row has no mark."""
    return STEP_MARKS.get(state)
