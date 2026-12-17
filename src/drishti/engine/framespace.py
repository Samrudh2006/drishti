"""Frame space and screen space, and the one conversion between them.

The model writes coordinates in FRAME space: the picture it was shown, which the
capture caps at `max_edge`. The client acts in SCREEN space: the display's own
pixels. Those are the same numbers only when the frame was not downscaled, which
is why a 640x360 fixture frame never shows the difference and a 1920x1080 laptop
always does: at the cap, a click at the centre of the frame (640, 360) is a click
at (960, 540) on the screen, and without this conversion it lands 320 px left and
180 px high of where the model meant.

The invariant, so nobody has to work it out again:

- everything the model writes is frame space, because the frame is what it saw;
- everything the client supplies by name - element centres, window rects, the
  display's own size - is already screen space, and is never converted here.

The conversion is per axis, because a frame capped on one edge can have a
different ratio on the other, and it rounds to nearest and clamps to the display,
so no click can land outside the screen it was aimed at.
"""

from __future__ import annotations

from typing import Any


def scale_for(frame: Any, display: Any) -> tuple[float, float] | None:
    """Screen pixels per frame pixel, per axis, or None when there is nothing to scale."""
    if frame is None or display is None:
        return None
    frame_w = getattr(frame, "width", 0) or 0
    frame_h = getattr(frame, "height", 0) or 0
    display_w = getattr(display, "width_pt", 0) or 0
    display_h = getattr(display, "height_pt", 0) or 0
    if min(frame_w, frame_h, display_w, display_h) <= 0:
        return None
    return float(display_w) / float(frame_w), float(display_h) / float(frame_h)


def to_screen(x: Any, y: Any, frame: Any, display: Any) -> tuple[int, int]:
    """One point in frame space as a point in screen space."""
    scale = scale_for(frame, display)
    if scale is None:
        return int(x), int(y)
    scale_x, scale_y = scale
    if scale_x == 1.0 and scale_y == 1.0:
        # No downscale: the numbers are already screen pixels and stay untouched.
        return int(x), int(y)
    display_w = int(display.width_pt)
    display_h = int(display.height_pt)
    screen_x = round(float(x) * scale_x)
    screen_y = round(float(y) * scale_y)
    return min(max(screen_x, 0), display_w - 1), min(max(screen_y, 0), display_h - 1)
