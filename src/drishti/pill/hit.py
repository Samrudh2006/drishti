"""What a press on the surface landed on, worked out from the geometry it was drawn with.

The surface is one bitmap in a layered window, so there are no child controls to
click: a press arrives as a point, and something has to say what is under it. That
something is here, and it reads the same numbers the painter drew with - the frame's
own geometry and the two answer boxes - so a target cannot drift from the picture
the person is looking at.

The surface is the eye, and the eye is not a control. The only targets it has are
the two answers to a question, because authorising an action is the one thing a
person has to do with the pointer. There is no gear here any more and no mode tabs:
those came off the face, so a press anywhere else is nothing rather than a target
left over from a panel that no longer exists.

Pure: no window, no Windows, no drawing. The tests press points against a real
geometry.
"""

from __future__ import annotations

from typing import Any

from .draw import decision_boxes_at
from .theme import PillTheme

# The answers, as the names a press reports.
YES = "yes"
NO = "no"
MODE = "mode"
NOTHING = ""


def hit_test(geometry: dict[str, Any], theme: PillTheme, x: float, y: float) -> str:
    """What is at this point: "yes", "no", or "" for everything else.

    The answers are read from the same boxes the frame paints, so this cannot answer
    with a button that was not drawn. A state that is not asking a question has no
    target at all, and says so.
    """
    for approved, (x0, y0, x1, y1) in decision_boxes_at(geometry, theme).items():
        if x0 <= x <= x1 and y0 <= y <= y1:
            return YES if approved else NO
    # The mode word in the footer: the run's mode, and the way to the next one. It
    # exists only while the card does, so a resting surface still has no targets.
    mode = geometry.get("mode_box")
    if isinstance(mode, tuple) and len(mode) == 4:
        mx0, my0, mx1, my1 = (float(value) for value in mode)
        if mx0 <= x <= mx1 and my0 <= y <= my1:
            return MODE
    return NOTHING


def target_for(approved: bool) -> str:
    """The name a press on one of the two answers reports."""
    return YES if approved else NO
