"""Display enumeration and cursor position on Linux, through XRandR.

XRandR reports one rectangle per monitor in virtual-screen pixels, with the
primary monitor marked, which is the same shape Windows' EnumDisplayMonitors and
Quartz's CGGetActiveDisplayList give us. The origin is the screen's top-left, so
a monitor left of the primary has a negative x - the same convention the capture
rectangles and Mapping already use.

Two honest differences from the other platforms:

* The numbers are pixels, not points, so `scale` is 1.0. X11 has no backing
  scale to divide by; a HiDPI X session reports the scaled size already.
* A Wayland session usually has XWayland, which reports a single "monitor" for
  the whole output. That is not a lie the way a wrong list would be, and the
  capture backend says what it can do, so it is reported as it is.
"""

from __future__ import annotations

from drishti._x11 import X11, open_display
from drishti.engine.types import DisplayGeometry


def list_displays(x: X11 | None = None) -> list[DisplayGeometry]:
    """Every active monitor, main first, then left to right."""
    own = x is None
    display = x if x is not None else open_display()
    try:
        out: list[DisplayGeometry] = []
        for index, monitor in enumerate(display.monitors()):
            out.append(
                DisplayGeometry(
                    display_id=index,
                    x=float(monitor.x),
                    y=float(monitor.y),
                    width_pt=float(monitor.width),
                    height_pt=float(monitor.height),
                    scale=1.0,
                    is_main=bool(monitor.primary),
                )
            )
        out.sort(key=lambda d: (not d.is_main, d.x, d.y))
        return out
    finally:
        if own:
            display.close()


def cursor_position(x: X11 | None = None) -> tuple[float, float]:
    own = x is None
    display = x if x is not None else open_display()
    try:
        return display.pointer()
    finally:
        if own:
            display.close()
