"""Where the mouse is, on whichever desktop this client is running on.

The check that proves a click landed reads the pointer back: the aimed point is in
the line the client wrote, and the landed point is read from the OS rather than
assumed. On Windows that read is `GetCursorPos` through `win_input`; on X11 it is
`XQueryPointer`. Both are here behind one name so the check itself has no platform
in it, and so a desktop that can say neither answers None - which the caller treats
as "not measured", never as a pass.

Linux is read-only here: the pointer is moved by the input lane (`act/linux.py`,
XTest), and this module never posts anything.
"""

from __future__ import annotations

import sys
import time
from typing import Callable

# The same window the Windows read-back waits inside, so a check on either desktop
# gives the OS the same time to apply a move before calling it a miss.
DEADLINE_S = 1.5
STEP_S = 0.02
TOLERANCE = 8


def pointer() -> tuple[int, int] | None:
    """Where the pointer is now, in screen pixels. None when this box cannot say."""
    if sys.platform == "win32":
        from .win_input import pointer as read_windows

        return read_windows()
    if sys.platform.startswith("linux"):
        try:
            from drishti._x11 import X11Error, open_display
        except Exception:
            return None
        try:
            display = open_display()
        except X11Error:
            return None
        try:
            x, y = display.pointer()
            return int(round(x)), int(round(y))
        except Exception:
            return None
        finally:
            display.close()
    return None


def pointer_within(
    x: int,
    y: int,
    tolerance: int = TOLERANCE,
    *,
    reader: Callable[[], tuple[int, int] | None] | None = None,
    deadline_s: float = DEADLINE_S,
    step_s: float = STEP_S,
) -> tuple[int, int] | None:
    """Where the pointer is once it has arrived at (x, y), or its last answer.

    A cursor move is applied by the server on its own time, so reading once right
    after a click reports a click that did land as one that missed. This waits,
    inside a deadline, for the pointer to come within `tolerance`, and hands back the
    last answer either way: the caller judges it with the tolerance it already used,
    so a click that never arrived still fails.
    """
    read = reader if reader is not None else pointer
    deadline = time.monotonic() + deadline_s
    at = read()
    while time.monotonic() < deadline and (
        at is None or abs(at[0] - x) > tolerance or abs(at[1] - y) > tolerance
    ):
        time.sleep(step_s)
        at = read()
    return at
