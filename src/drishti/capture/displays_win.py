"""Display enumeration and cursor position via Win32 (ctypes).

Coordinates are physical virtual-screen pixels with the origin at the primary
display's top-left, Y growing down. Secondary monitors to the left or above can
therefore have negative origins, matching Mapping's assumptions and mss's
capture rectangles.
"""

from __future__ import annotations

import ctypes
import re
from ctypes import wintypes
from typing import Any

from drishti._win32 import ensure_dpi_aware
from drishti.engine.types import DisplayGeometry

MONITORINFOF_PRIMARY = 1

user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]  # Windows only


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


_MONITORENUMPROC = ctypes.WINFUNCTYPE(  # type: ignore[attr-defined]  # Windows only
    wintypes.BOOL,
    wintypes.HMONITOR,
    wintypes.HDC,
    ctypes.POINTER(wintypes.RECT),
    wintypes.LPARAM,
)


user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFOEXW)]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), _MONITORENUMPROC, wintypes.LPARAM]
user32.EnumDisplayMonitors.restype = wintypes.BOOL


def _display_number(device: str, fallback: int) -> int:
    """'\\\\.\\DISPLAY2' -> 2 (stable per monitor), else the enumeration index."""
    match = re.search(r"(\d+)$", device or "")
    return int(match.group(1)) if match else fallback


def dpi_to_scale(dpi: int | float) -> float:
    """Convert Windows effective DPI (96 = 100%) to a display scale factor."""
    if not dpi or dpi <= 0:
        return 1.0
    return round(float(dpi) / 96.0, 2)


def _monitor_scale(hmonitor: Any) -> float:
    """Read per-monitor effective DPI via shcore.GetDpiForMonitor; fall back to 1.0."""
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)  # type: ignore[attr-defined]
        dpi_x = wintypes.UINT(0)
        dpi_y = wintypes.UINT(0)
        if shcore.GetDpiForMonitor(hmonitor, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) != 0:
            return 1.0
        return dpi_to_scale(dpi_x.value)
    except Exception:
        return 1.0


def list_displays() -> list[DisplayGeometry]:
    ensure_dpi_aware()
    found: list[DisplayGeometry] = []

    monitors: list[Any] = []

    def collect(hmonitor: Any, _hdc: Any, _rect: Any, _lparam: Any) -> bool:
        # The handle, and nothing else: GetMonitorInfoW and the geometry are built below,
        # after the enumeration, so nothing in here can fault the process.
        monitors.append(hmonitor)
        return True

    # Keep a reference to the callback for the duration of the call.
    callback = _MONITORENUMPROC(collect)
    if not user32.EnumDisplayMonitors(None, None, callback, 0):
        raise OSError(ctypes.get_last_error(), "EnumDisplayMonitors failed")  # type: ignore[attr-defined]
    for hmonitor in monitors:
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if not user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            continue
        rect = info.rcMonitor
        found.append(
            DisplayGeometry(
                display_id=_display_number(info.szDevice, len(found) + 1),
                x=float(rect.left),
                y=float(rect.top),
                width_pt=float(rect.right - rect.left),
                height_pt=float(rect.bottom - rect.top),
                scale=_monitor_scale(hmonitor),
                is_main=bool(info.dwFlags & MONITORINFOF_PRIMARY),
            )
        )
    found.sort(key=lambda d: (not d.is_main, d.x, d.y))
    return found


def cursor_position() -> tuple[float, float]:
    ensure_dpi_aware()
    point = wintypes.POINT()
    if not user32.GetCursorPos(ctypes.byref(point)):
        raise OSError(ctypes.get_last_error(), "GetCursorPos failed")  # type: ignore[attr-defined]
    return float(point.x), float(point.y)
