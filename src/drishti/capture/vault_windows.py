"""Which visible windows belong to a vault application, as Windows reports them.

This is the half that cannot be tested anywhere but Windows: the enumeration, the
process behind each window, and the rectangle it occupies in screen pixels. The
decision and the blackout are in `capture/vault.py` and are tested anywhere.

The enumeration is done here with `user32` directly rather than through
`structure.win_windows`. That module reads other programs' windows through the helper
process, and `tests/test_element_helper.py` holds the rule that the process which has to
survive a UI Automation fault never loads that reader - capture runs in that process.
`EnumWindows` plus `GetWindowRect` reads only the window list and its rectangles, which
is what `closing.py` already does for the same reason.

Nothing here treats silence as safety. A window whose process cannot be read comes back
as a problem line rather than being skipped quietly, and an enumeration that throws
comes back as a problem line too - the caller puts them where a person will see them.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Any

from drishti.capture.vault import SeenWindow


def _on_windows() -> bool:
    return sys.platform == "win32"


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_int32),
        ("top", ctypes.c_int32),
        ("right", ctypes.c_int32),
        ("bottom", ctypes.c_int32),
    ]


def _proc_type() -> Any:
    """WINFUNCTYPE on Windows; CFUNCTYPE is the same convention for the fake-DLL tests."""
    return getattr(ctypes, "WINFUNCTYPE", None) or ctypes.CFUNCTYPE


def _executable_of(user32: Any, kernel32: Any, hwnd: int) -> str:
    """The executable name behind one window, or "" when Windows will not say."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return ""
        return buffer.value.rsplit("\\", 1)[-1]
    finally:
        kernel32.CloseHandle(handle)


def seen_windows() -> tuple[list[SeenWindow], list[str]]:
    """Every visible window with the executable that owns it, and what went wrong.

    Off Windows this returns nothing and no problems: there is nothing to black out,
    and saying "could not enumerate" every frame on macOS would be noise rather than a
    warning.
    """
    if not _on_windows():
        return [], []
    from drishti import win_signatures

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        win_signatures.declare(user32, "user32")
        win_signatures.declare(kernel32, "kernel32")
        # EnumWindows takes the callback, so its signature belongs here rather than in
        # the table, the same way SetWindowsHookExW's does.
        user32.EnumWindows.argtypes = [_proc_type()(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM), wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        handles: list[int] = []

        def collect(hwnd: Any, _extra: Any) -> bool:
            handles.append(int(hwnd))
            return True

        user32.EnumWindows(_proc_type()(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(collect), 0)
    except Exception as exc:  # noqa: BLE001 - a failed enumeration is the point
        return [], [f"could not enumerate the windows on screen: {exc}"]
    seen: list[SeenWindow] = []
    problems: list[str] = []
    for hwnd in handles:
        try:
            if not user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
                continue
            box = _RECT()
            if not user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(box)):
                continue
            width = box.right - box.left
            height = box.bottom - box.top
            if width <= 0 or height <= 0:
                continue
            executable = _executable_of(user32, kernel32, hwnd)
        except Exception as exc:  # noqa: BLE001 - one unreadable window must not stop the rest
            problems.append(f"could not read the window at {hwnd}: {exc}")
            continue
        seen.append(SeenWindow((box.left, box.top, width, height), executable))
    return seen, problems
