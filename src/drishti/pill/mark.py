"""The seven state marks: one shape per state, drawn from geometry.

Every state the pill can be in has its own mark, so no state borrows another's
shape. Each mark is a stroke on a 24 unit grid with at most one dot, and every
number below is in those units: the drawing code scales that grid to whatever box
the pill gives it, which is how the same shape reads at 18 px in a task row and at
48 px beside the prompt.

Nothing here animates, on purpose. The pill used to carry a living mark, an eye
whose lens was the pupil, and its motion was a function of the real agent state.
These marks say the same thing with their shape instead, so there is no timer to
get wrong and no way for the mark to suggest that work is happening when it is
not. The states that need to show life already have real data to show it with:
the waveform is microphone level and the steps tick on the client's own
acknowledgements.

One mapping lives here, in `MARK_ICONS`, and a test asserts that all seven states
resolve to their own mark and that no two states share one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# The pill's states, in the order the user meets them. These are the names in
# `pill/model.py`; the marks are named for the states they draw.
STATES = ("hold", "listen", "confirm", "say", "plan", "stopped", "error")

# The grid every mark is drawn on, and the stroke weight on it. The weight is part
# of the drawing, not a scaling artefact: at every size the stroke is 2.2/24 of the
# mark's own width, so a mark is the same drawing at 18 px and at 200 px.
GRID = 24.0
STROKE = 2.2

# One mark per state. This is the only place a state is paired with a shape.
MARK_ICONS: dict[str, str] = {state: state for state in STATES}

# A step row is a different axis: it reports what one step did, not what the agent
# is doing, so it maps onto the marks rather than having marks of its own. A
# pending step has no mark and is drawn as a quiet ring.
STEP_ICONS: dict[str, str] = {"done": "confirm", "running": "plan", "failed": "error"}

# Geometry in grid units. `strokes` are polylines, `arcs` are
# (cx, cy, radius, start_deg, end_deg) drawn clockwise from 3 o'clock the way PIL
# draws them, and `dots` are (cx, cy, radius, accent) where accent means the one
# marigold dot the set allows.
MARKS: dict[str, dict[str, Any]] = {
    # Waiting on you: an open cup with the dot resting in it.
    "hold": {
        "strokes": [[(5.8, 5.6), (5.8, 11.4)], [(18.2, 11.4), (18.2, 5.6)]],
        "arcs": [(12.0, 11.4, 6.2, 0.0, 180.0)],
        "dots": [(12.0, 14.2, 1.9, False)],
    },
    # Hearing you: one arc catching the dot at its mouth.
    "listen": {
        "strokes": [],
        "arcs": [(9.6, 12.0, 7.2, -90.0, 90.0)],
        "dots": [(5.9, 12.0, 1.9, False)],
    },
    # Asking you: the decision point, and the marigold dot is the answer.
    "confirm": {
        "strokes": [[(12.0, 4.4), (19.6, 12.0), (12.0, 19.6), (4.4, 12.0), (12.0, 4.4)]],
        "arcs": [],
        "dots": [(12.0, 12.0, 1.9, True)],
    },
    # Speaking: a speech bubble, its tail cut into the bottom left.
    "say": {
        "strokes": [
            [
                (7.6, 5.4), (16.4, 5.4), (19.0, 8.0), (19.0, 12.4), (16.4, 15.0),
                (11.0, 15.0), (7.6, 18.6), (7.6, 15.0), (5.0, 12.4), (5.0, 8.0),
                (7.6, 5.4),
            ]
        ],
        "arcs": [],
        "dots": [],
    },
    # Working it out: a route with two turns in it.
    "plan": {
        "strokes": [[(4.6, 18.6), (10.6, 18.6), (10.6, 12.6), (15.8, 12.6), (15.8, 6.4), (19.6, 6.4)]],
        "arcs": [],
        "dots": [],
    },
    # Paused by choice: the two bars, and nothing moving through them.
    "stopped": {
        "strokes": [[(9.2, 4.8), (9.2, 19.2)], [(14.8, 4.8), (14.8, 19.2)]],
        "arcs": [],
        "dots": [],
    },
    # Failed: the line crossed out.
    "error": {
        "strokes": [[(6.2, 6.2), (17.8, 17.8)], [(17.8, 6.2), (6.2, 17.8)]],
        "arcs": [],
        "dots": [],
    },
}


@dataclass(frozen=True)
class MarkState:
    """Which mark the pill is showing. The phase is one of `STATES`."""

    phase: str = "hold"

    def animates(self) -> bool:
        """Whether the mark changes over time. None of them do: the shape is the state."""
        return False


def icon_for(phase: str) -> str:
    """The mark for a pill state. An unknown state gets the hold mark, never a blank."""
    return MARK_ICONS.get(phase, "hold")


def geometry(phase: str) -> dict[str, Any]:
    """The drawing for a pill state."""
    return MARKS[icon_for(phase)]


def step_icon(state: str) -> str | None:
    """The mark for a step row, or None when the row has no mark of its own."""
    return STEP_ICONS.get(state)
