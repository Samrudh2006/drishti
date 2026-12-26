"""Which visible windows belong to a vault application, as Windows reports them.

This is the half that cannot be tested anywhere but Windows: the enumeration, the
process behind each window, and the rectangle it occupies in screen pixels. The
decision and the blackout are in `capture/vault.py` and are tested anywhere.

Nothing here treats silence as safety. A window whose process cannot be read comes back
as a problem line rather than being skipped quietly, and an enumeration that throws
comes back as a problem line too - the caller puts them where a person will see them.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from drishti.capture.vault import SeenWindow


def _on_windows() -> bool:
    return sys.platform == "win32"


def _executable_of(user32: object, kernel32: object, hwnd: int) -> str:
    """The executable name behind one window, or "" when Windows will not say."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))  # type: ignore[attr-defined]
    if not pid.value:
        return ""
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # type: ignore[attr-defined]
    if not handle:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):  # type: ignore[attr-defined]
            return ""
        return buffer.value.rsplit("\\", 1)[-1]
    finally:
        kernel32.CloseHandle(handle)  # type: ignore[attr-defined]


def seen_windows() -> tuple[list[SeenWindow], list[str]]:
    """Every visible window with the executable that owns it, and what went wrong.

    Off Windows this returns nothing and no problems: there is nothing to black out,
    and saying "could not enumerate" every frame on macOS would be noise rather than a
    warning.
    """
    if not _on_windows():
        return [], []
    from drishti import win_signatures
    from drishti.structure.win_windows import list_windows

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        win_signatures.declare(user32, "user32")
        win_signatures.declare(kernel32, "kernel32")
        windows = list_windows(titles=False)
    except Exception as exc:  # noqa: BLE001 - a failed enumeration is the point
        return [], [f"could not enumerate the windows on screen: {exc}"]
    seen: list[SeenWindow] = []
    problems: list[str] = []
    for window in windows:
        left, top, width, height = window.rect
        if width <= 0 or height <= 0:
            continue
        try:
            executable = _executable_of(user32, kernel32, window.hwnd)
        except Exception as exc:  # noqa: BLE001 - one unreadable window must not stop the rest
            problems.append(f"could not read the process behind a window at {left},{top}: {exc}")
            executable = ""
        seen.append(SeenWindow((left, top, width, height), executable))
    return seen, problems
