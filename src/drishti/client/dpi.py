"""Per-monitor DPI awareness and the virtual desktop rectangle.

Without this the client's coordinates are logical pixels and every click lands
somewhere else on a scaled display. Set it once, before any window or capture.
"""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from typing import Any

IS_WIN = sys.platform == "win32"


def _windll() -> Any:
    """ctypes.windll behind a typed shim, so this imports off Windows."""
    from ctypes import windll  # type: ignore[attr-defined]

    return windll


@dataclass(frozen=True)
class Desktop:
    """The virtual desktop in physical pixels; x/y can be negative."""

    x: int
    y: int
    width: int
    height: int

    def contains(self, px: int, py: int) -> bool:
        return self.x <= px < self.x + self.width and self.y <= py < self.y + self.height


def enable() -> bool:
    """Per-monitor v2, falling back to system DPI awareness. True when set."""
    if not IS_WIN:
        return False
    user32 = _windll().user32
    try:
        # -4 = DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 (Windows 10 1703+)
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return True
    except Exception:
        pass
    try:
        return bool(_windll().shcore.SetProcessDpiAwareness(2))
    except Exception:
        return bool(user32.SetProcessDPIAware())


def desktop() -> Desktop:
    """The virtual desktop rectangle, in physical pixels."""
    if not IS_WIN:
        raise OSError("the virtual desktop is a Windows concept")
    user32 = _windll().user32
    return Desktop(
        x=int(user32.GetSystemMetrics(76)),
        y=int(user32.GetSystemMetrics(77)),
        width=int(user32.GetSystemMetrics(78)),
        height=int(user32.GetSystemMetrics(79)),
    )
