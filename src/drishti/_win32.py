"""The two Win32 helpers the Windows backends share: a tag, and physical pixels.

ctypes only, so no new dependency. Nothing here is imported on another platform
except the tag, which is plain data and is read by the input hooks everywhere.

Why DPI awareness matters more than it looks: without it Windows reports and accepts
virtualised coordinates at any scaling other than 100 percent, so a screenshot's
rects, the pointer's position and an injected click would each be measured in a
different space. Per-monitor awareness is what makes them all the same physical
virtual-screen pixels.
"""

from __future__ import annotations

import ctypes
import sys
from typing import TypeAlias

# typeshed declares ctypes.WinDLL for Windows targets only, and CI's type check runs on
# Linux, where the name does not exist. This module is imported on Windows alone, and
# WinDLL is a CDLL subclass whose calls go through CDLL's dynamic attribute access, so
# off Windows the alias names the type the checker should use, not one that runs.
if sys.platform == "win32":
    _Dll: TypeAlias = ctypes.WinDLL
else:
    _Dll: TypeAlias = ctypes.CDLL

# The mark our own injected events carry in dwExtraInfo, so the input hook can tell
# agent input from the person's own. Quartz has the same idea as kCGEventSourceUserData.
OUR_TAG = 0x05C7D1FE

# Per-monitor awareness, the v1 API's number for it.
_PER_MONITOR = 2

# Set once the process is in per-monitor mode; the calls are process-wide, so asking
# twice is wasted work and, on some hosts, an error.
_DPI_AWARE = False


def _ask_for_per_monitor_v2(user32: _Dll) -> bool:
    """Windows 10 1703 and later: per-monitor v2, which also follows the window
    across monitors. False when the host has no such call or refuses it."""
    set_context = getattr(user32, "SetProcessDpiAwarenessContext", None)
    if set_context is None:
        return False
    return bool(set_context(ctypes.c_void_p(-4)))


def _ask_for_per_monitor_v1(shcore: _Dll) -> bool:
    """Older builds: the v1 call. True when Windows accepted it."""
    return bool(shcore.SetProcessDpiAwareness(_PER_MONITOR) == 0)


def _already_per_monitor(shcore: _Dll) -> bool:
    """Whether the host is in per-monitor mode already.

    Windows refuses a change when a mode is set, and a host that set per-monitor
    before we started is the outcome we wanted, so it is not a failure.
    """
    current = ctypes.c_int()
    if shcore.GetProcessDpiAwareness(None, ctypes.byref(current)) != 0:
        return False
    return current.value == _PER_MONITOR


def ensure_dpi_aware() -> None:
    """Put the process in per-monitor DPI-aware mode, once.

    Raises rather than carrying on when the mode cannot be reached and is not
    already in force: the alternative is a session that clicks in the wrong place at
    any scaling other than 100 percent, which is worse than not starting.
    """
    global _DPI_AWARE
    if _DPI_AWARE or sys.platform != "win32":
        return
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    if _ask_for_per_monitor_v2(user32):
        _DPI_AWARE = True
        return
    shcore = ctypes.WinDLL("shcore", use_last_error=True)
    if not _ask_for_per_monitor_v1(shcore) and not _already_per_monitor(shcore):
        raise RuntimeError("Per-monitor DPI awareness unavailable. Run Drishti in a fresh Python process.")
    _DPI_AWARE = True
