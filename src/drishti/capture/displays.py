"""Display enumeration and cursor position: Quartz on macOS, Win32 on Windows."""

from __future__ import annotations

import sys
from typing import Any

from drishti.engine.types import DisplayGeometry


def _quartz() -> Any:
    import Quartz  # noqa: N813

    return Quartz


def _list_displays_quartz() -> list[DisplayGeometry]:
    Q = _quartz()
    err, ids, count = Q.CGGetActiveDisplayList(16, None, None)
    if err:
        return []
    main = Q.CGMainDisplayID()
    out = []
    for did in list(ids)[:count]:
        b = Q.CGDisplayBounds(did)
        mode = Q.CGDisplayCopyDisplayMode(did)
        scale = 1.0
        if mode is not None and Q.CGDisplayModeGetWidth(mode):
            scale = Q.CGDisplayModeGetPixelWidth(mode) / Q.CGDisplayModeGetWidth(mode)
        out.append(
            DisplayGeometry(
                display_id=int(did),
                x=float(b.origin.x),
                y=float(b.origin.y),
                width_pt=float(b.size.width),
                height_pt=float(b.size.height),
                scale=float(scale),
                is_main=int(did) == int(main),
            )
        )
    out.sort(key=lambda d: (not d.is_main, d.x, d.y))
    return out


def _cursor_position_quartz() -> tuple[float, float]:
    Q = _quartz()
    p = Q.CGEventGetLocation(Q.CGEventCreate(None))
    return float(p.x), float(p.y)


def list_displays() -> list[DisplayGeometry]:
    if sys.platform == "win32":
        from .displays_win import list_displays as _win_list

        return _win_list()
    if sys.platform.startswith("linux"):
        from .displays_linux import list_displays as _linux_list

        return _linux_list()
    return _list_displays_quartz()


def cursor_position() -> tuple[float, float]:
    if sys.platform == "win32":
        from .displays_win import cursor_position as _win_cursor

        return _win_cursor()
    if sys.platform.startswith("linux"):
        from .displays_linux import cursor_position as _linux_cursor

        return _linux_cursor()
    return _cursor_position_quartz()


def repick(current: DisplayGeometry, index: int = 0) -> DisplayGeometry | None:
    """The display to grab now, or None when the one in hand is still the right one.

    A session outlives the display set it started on: a monitor is unplugged, a laptop
    docks, the person drags the window they asked about onto the other screen. The
    capturer holds one geometry and grabs with it on every frame, so the pick has to be
    made again; this answers the only question the caller has, which is whether making
    it again changed anything.

    No active display - the screen asleep or locked - keeps the geometry in hand: a grab
    with a stale geometry fails and says so, which is recoverable, where replacing it
    with nothing is not.
    """
    try:
        fresh = pick_display(index)
    except RuntimeError:
        return None
    return None if fresh == current else fresh


def display_at(x: float, y: float, displays: list[DisplayGeometry] | None = None) -> DisplayGeometry | None:
    for d in displays or list_displays():
        if d.x <= x < d.x + d.width_pt and d.y <= y < d.y + d.height_pt:
            return d
    return None


def pick_display(index: int = 0) -> DisplayGeometry:
    """index 0 = display under the cursor; 1..N = sorted list (main first)."""
    displays = list_displays()
    if not displays:
        raise RuntimeError("no active display: the screen is asleep or locked, wake it and retry")
    if index > 0:
        return displays[min(index, len(displays)) - 1]
    x, y = cursor_position()
    return display_at(x, y, displays) or displays[0]
