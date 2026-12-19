"""Which windows are on the desktop the person is looking at, and which are not.

Windows keeps more windows alive than a person can see. A window on another
virtual desktop, a suspended UWP app, and the shell's own furniture all report
themselves visible to IsWindowVisible, and UI Automation will happily read a tree
out of any of them. Reading one costs a full walk, and acting on one is worse:
the click lands on whatever is really at those coordinates.

So the list a caller gets is the windows that could actually be in front of
somebody: visible, not minimized, not cloaked by the compositor, not one of the
shell's own classes, and with a title or a claim to being the foreground window.

The Win32 and DWM calls are injected, so the rules are exercised on a machine
with no Windows at all; what stays unexecuted here is what Windows answers.
"""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from typing import Any, Callable

DWMWA_CLOAKED = 14
DWMWA_EXTENDED_FRAME_BOUNDS = 9

# The shell's own windows: the desktop, the taskbar, the shell's two worker
# windows, and the CoreWindow that hosts UWP surfaces. None of them is an app a
# person asked Drishti to look at.
SHELL_CLASSES = frozenset(
    {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "Windows.UI.Core.CoreWindow",
        "ApplicationFrameWindow",
    }
)


@dataclass(frozen=True)
class Window:
    """One window, with the box it is actually drawn in."""

    hwnd: int
    title: str
    rect: tuple[int, int, int, int]
    foreground: bool = False


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_int32),
        ("top", ctypes.c_int32),
        ("right", ctypes.c_int32),
        ("bottom", ctypes.c_int32),
    ]


def _on_windows() -> bool:
    return sys.platform == "win32"


def _load(name: str) -> Any:
    loader = getattr(ctypes, "WinDLL", None)
    if loader is None:
        raise OSError(f"{name} needs a Windows ctypes build")
    return loader(name, use_last_error=True)


def is_cloaked(hwnd: int, dwm: Any = None) -> bool:
    """Whether the compositor is hiding this window, as on another desktop.

    A cloaked window is not minimized and not invisible: it is drawn nowhere.
    When the call fails the answer is "not cloaked", because refusing to read
    every window because one DWM call failed would be worse than reading one
    window too many.
    """
    if not hwnd:
        return False
    try:
        api = dwm if dwm is not None else _load("dwmapi")
        value = ctypes.c_uint32(0)
        hr = int(api.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value)))
        if hr != 0:
            return False
        return bool(value.value)
    except Exception:
        return False


def window_rect(hwnd: int, dwm: Any = None) -> tuple[int, int, int, int]:
    """The box the window is drawn in, without the invisible resize border.

    DwmGetWindowAttribute's extended frame bounds is the same space WGC and the
    pointer use; GetWindowRect includes the border a person cannot see, which is
    how a click aimed at a window edge ends up 8 px outside it.
    """
    if not hwnd:
        return (0, 0, 0, 0)
    try:
        api = dwm if dwm is not None else _load("dwmapi")
        rect = _RECT()
        hr = int(
            api.DwmGetWindowAttribute(
                ctypes.c_void_p(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)
            )
        )
        if hr == 0:
            return (rect.left, rect.top, max(0, rect.right - rect.left), max(0, rect.bottom - rect.top))
    except Exception:
        pass
    return (0, 0, 0, 0)


def list_windows(
    *,
    user32: Any = None,
    dwm: Any = None,
    cloak: Callable[[int], bool] | None = None,
    rect_of: Callable[[int], tuple[int, int, int, int]] | None = None,
) -> list[Window]:
    """Every window a person could be looking at, in the order Windows lists them."""
    if not _on_windows() and user32 is None:
        return []
    api = user32 if user32 is not None else _load("user32")
    cloaked = cloak if cloak is not None else (lambda hwnd: is_cloaked(hwnd, dwm))
    box = rect_of if rect_of is not None else (lambda hwnd: window_rect(hwnd, dwm))
    foreground = int(api.GetForegroundWindow() or 0)
    found: list[Window] = []

    def visit(hwnd: int, _extra: Any) -> bool:
        handle = int(hwnd)
        try:
            # A window can be destroyed between EnumWindows listing it and anything being
            # asked about it, and on a runner with windows coming and going that happens
            # often enough to matter: the Windows lane crashed four times inside
            # GetWindowTextW on a handle that was already gone. IsWindow immediately before
            # the read narrows the gap to the microseconds after it; nothing in Python can
            # close it, because an access violation is not an exception and no `except`
            # sees it. A window that has gone is not a window to report.
            if not api.IsWindow(ctypes.c_void_p(handle)):
                return True
            if not api.IsWindowVisible(ctypes.c_void_p(handle)):
                return True
            if api.IsIconic(ctypes.c_void_p(handle)):
                return True
            if not api.IsWindow(ctypes.c_void_p(handle)):
                return True
            title = _title(api, handle)
            if _class_name(api, handle) in SHELL_CLASSES:
                return True
            if cloaked(handle):
                return True
            if not title and handle != foreground:
                return True
            found.append(Window(handle, title, box(handle), handle == foreground))
        except Exception:
            # One window that will not answer must not end the list.
            pass
        return True

    api.EnumWindows(_EnumProc(visit), 0)
    return found


# The largest title Windows will give: the shell's own limit, so one call always fits.
_TITLE_MAX = 1024


def _title(api: Any, hwnd: int) -> str:
    """The window's title, in one call.

    It used to ask for the length first and then read the text, which touched a handle
    twice - and a window that dies between those two calls takes the process with it,
    because an access violation is not an exception and no `except` in Python sees it.
    The Windows lane crashed there four times on 9e5d2ce and again on 8e97aa5 with the
    IsWindow guards in place, on a runner whose own tests open and close windows while
    the enumeration is walking the desktop. One call into a fixed buffer removes the
    window between the two calls; it cannot remove the handle dying inside the call.

    The position if it still faults, decided rather than discovered at 2am: a window
    title is best-effort and the element tree is not. A window that dies mid-enumeration
    is ordinary on Windows and no guard inside our process can prevent it, so the
    fallback is a defensive read that carries on - and the product's real dependency,
    the accessibility tree, must never be taken down by a title read.
    """
    buffer = ctypes.create_unicode_buffer(_TITLE_MAX)
    try:
        api.GetWindowTextW(ctypes.c_void_p(hwnd), buffer, _TITLE_MAX)
    except Exception:
        # A backend that refuses the read is a window with no title, not a dead run.
        return ""
    return str(buffer.value or "")


def _class_name(api: Any, hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    api.GetClassNameW(ctypes.c_void_p(hwnd), buffer, 256)
    return str(buffer.value or "")


def _enum_proc_type() -> Any:
    return getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


_EnumProc = _enum_proc_type()
