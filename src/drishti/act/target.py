"""Clicking the control a name resolved to, on whichever desktop this is.

`client/byname.py` answers which element a spoken name means; this is the other half -
the pointer actually going to that element's box and pressing it. It is three events
and no OS call of its own, so it works on every backend: XTest on Linux, SendInput on
Windows, a CGEvent on macOS.

The box is the element's own rectangle, so a click here is the check that the tree and
the pointer agree. A control with no box is not clicked: half a rectangle is not a
place, and guessing one would be the pixel-guessing this product exists not to do.
"""

from __future__ import annotations

from typing import Any

from .events import OSEvent


def centre(rect: Any) -> tuple[int, int] | None:
    """The middle of an element's box, or None when it has no box to click.

    Takes a `structure.elements.Rect`, a `(x, y, w, h)` tuple, or the `rect` list a
    reader emits, because those are the three shapes this passes through.
    """
    if rect is None:
        return None
    if hasattr(rect, "x") and hasattr(rect, "width"):
        x, y, w, h = int(rect.x), int(rect.y), int(rect.width), int(rect.height)
    else:
        try:
            x, y, w, h = (int(value) for value in rect)
        except (TypeError, ValueError):
            return None
    if w <= 0 or h <= 0:
        return None
    return x + w // 2, y + h // 2


def click_rect(backend: Any, rect: Any, button: str = "left") -> tuple[int, int] | None:
    """Move to the middle of the box and click it. Answers where the click went."""
    point = centre(rect)
    if point is None:
        return None
    x, y = point
    backend.post(OSEvent(kind="mouse_move", x=float(x), y=float(y)))
    backend.post(OSEvent(kind="mouse_down", x=float(x), y=float(y), button=button))
    backend.post(OSEvent(kind="mouse_up", x=float(x), y=float(y), button=button))
    return point
