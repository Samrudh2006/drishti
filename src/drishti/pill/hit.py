"""What a press on the surface landed on, worked out from the geometry it was drawn with.

The surface is one bitmap in a layered window, so there are no child controls to
click: a press arrives as a point, and something has to say what is under it. That
something is here, and it reads the same numbers the painter drew with - the frame's
own geometry and the two answer boxes - so a target cannot drift from the picture
the person is looking at.

The surface is the eye. The two answers to a question are buttons, because
authorising an action is the one thing a person has to do with the pointer. The eye
itself is not a button: it is the handle, the thing you take hold of to move the
surface, which is why it reports its own name rather than nothing. There is no gear
here any more and no mode tabs: those came off the face, so a press anywhere else is
nothing rather than a target left over from a panel that no longer exists.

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
# The eye: a press here starts a drag rather than an answer. It is the one part of the
# surface that is a handle, and the only part that moves the window.
EYE = "eye"
NOTHING = ""


def hit_test(geometry: dict[str, Any], theme: PillTheme, x: float, y: float) -> str:
    """What is at this point: "yes", "no", "mode", "eye", or "" for everything else.

    The answers are read from the same boxes the frame paints, so this cannot answer
    with a button that was not drawn. The eye is read from the box it was drawn in, so
    the handle is exactly the thing the person can see, and the empty surface around it
    is not a handle: a press on the card's margin is nothing.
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
    # The eye, last: a press inside its own box is the handle. The answers and the mode
    # word sit below the eye and are checked first, so a card that grows over the eye's
    # box cannot turn an answer into a drag.
    eye = geometry.get("eye")
    if isinstance(eye, tuple) and len(eye) == 4:
        ex0, ey0, ex1, ey1 = (float(value) for value in eye)
        if ex0 <= x <= ex1 and ey0 <= y <= ey1:
            return EYE
    return NOTHING


def target_for(approved: bool) -> str:
    """The name a press on one of the two answers reports."""
    return YES if approved else NO
