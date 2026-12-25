"""SendInput: the drive path.

Structures are defined exactly, because a wrong size here is silently ignored by
Windows rather than raising. `to_absolute` is imported from `drishti.geometry`
so the arithmetic is the same one the tests pin.
"""

from __future__ import annotations

import ctypes
from typing import Any
import sys
import time
from ctypes import wintypes

from drishti import readback
from drishti._win32 import OUR_TAG
from drishti import win_signatures

IS_WIN = sys.platform == "win32"


PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _windll() -> Any:
    """ctypes.windll behind a typed shim, so this imports off Windows."""
    from ctypes import windll  # type: ignore[attr-defined]

    return windll

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTunion(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUTunion)]


INPUT_MOUSE = 0
INPUT_KEYBOARD = 1


def struct_sizes() -> dict[str, int]:
    """What Windows requires: 40 bytes per INPUT on x64, 28 on x86."""
    return {
        "INPUT": ctypes.sizeof(INPUT),
        "MOUSEINPUT": ctypes.sizeof(MOUSEINPUT),
        "KEYBDINPUT": ctypes.sizeof(KEYBDINPUT),
        "expected_INPUT": 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28,
    }


def _send(inputs: list[INPUT]) -> int:
    if not IS_WIN:
        raise OSError("SendInput is a Windows API")
    user32 = _windll().user32
    win_signatures.declare(user32, "user32")
    count = len(inputs)
    array = (INPUT * count)(*inputs)
    sent = int(user32.SendInput(count, array, ctypes.sizeof(INPUT)))
    if sent != count:
        raise OSError(f"SendInput injected {sent} of {count} events")
    return sent


def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    item = INPUT(type=INPUT_MOUSE)
    item.union.mi = MOUSEINPUT(dx, dy, data, flags, 0, OUR_TAG)
    return item


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    # Marked as ours, so the client's own keyboard hook can tell the agent's keys from
    # the person's. Without the mark the hook has only Windows' "injected" flag, which
    # every macro tool and every Remote Desktop session sets as well.
    item = INPUT(type=INPUT_KEYBOARD)
    item.union.ki = KEYBDINPUT(vk, scan, flags, 0, OUR_TAG)
    return item


def move(x: int, y: int, desktop: tuple[int, int, int, int]) -> int:
    from drishti.geometry import to_absolute

    vx, vy, vw, vh = desktop
    dx, dy = to_absolute(x, y, vx, vy, vw, vh)
    return _send([_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, dx, dy)])


def click(x: int, y: int, desktop: tuple[int, int, int, int], button: str = "left", double: bool = False) -> int:
    from drishti.geometry import to_absolute

    vx, vy, vw, vh = desktop
    dx, dy = to_absolute(x, y, vx, vy, vw, vh)
    down = MOUSEEVENTF_LEFTDOWN if button == "left" else MOUSEEVENTF_RIGHTDOWN
    up = MOUSEEVENTF_LEFTUP if button == "left" else MOUSEEVENTF_RIGHTUP
    base = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
    events = [_mouse(base, dx, dy), _mouse(down), _mouse(up)]
    if double:
        events += [_mouse(down), _mouse(up)]
    return _send(events)


def scroll(clicks: int) -> int:
    return _send([_mouse(MOUSEEVENTF_WHEEL, data=int(clicks * 120))])


def type_text(text: str, per_char_s: float = 0.002) -> int:
    from drishti.geometry import utf16_units

    events: list[INPUT] = []
    for unit in utf16_units(text):
        events.append(_key(scan=unit, flags=KEYEVENTF_UNICODE))
        events.append(_key(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
    sent = _send(events)
    if per_char_s:
        time.sleep(min(0.5, per_char_s * len(text)))
    return sent


def press_keys(codes: list[int]) -> int:
    events = [_key(vk=code) for code in codes] + [_key(vk=code, flags=KEYEVENTF_KEYUP) for code in reversed(codes)]
    return _send(events)


# ---------------------------------------------------------------------------
# What is in front
# ---------------------------------------------------------------------------


def pointer() -> tuple[int, int] | None:
    """Where the mouse is now, in screen pixels. None when this box cannot say.

    Used by the check that proves a click landed: the aimed point is in the line the
    brain wrote, and the landed point is read back here rather than assumed.
    """
    try:
        from ctypes import wintypes

        point = wintypes.POINT()
        if not _windll().user32.GetCursorPos(ctypes.byref(point)):
            return None
        return int(point.x), int(point.y)
    except Exception:
        return None


# The window every read-back in the client waits inside, named here so a caller that does
# not pass one still gets the one place's answer.
POINTER_DEADLINE_DEFAULT = readback.DEADLINE_S


def pointer_within(
    x: int,
    y: int,
    tolerance: int = 8,
    *,
    reader: Any = None,
    deadline_s: float = readback.DEADLINE_S,
    step_s: float = readback.STEP_S,
) -> tuple[int, int] | None:
    """Where the pointer is once it has arrived at (x, y), or its last answer.

    The check that proves a click landed reads the pointer straight after the click. A
    cursor move is applied by the OS on its own time, so on a loaded machine that read
    sees the old position and the check reports a click that did land as one that missed -
    the person is told the opposite of the truth about the one thing this product is for.
    This waits, inside a deadline, for the pointer to come within `tolerance`, and hands
    back the last answer either way: the caller judges it with the tolerance it already
    used, so a click that never arrived still fails.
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


def app_name_from_path(path: str) -> str:
    """`C:\\Program Files\\Notepad\\notepad.exe` -> `notepad`.

    The name the brain compares against what it opened, so it is the process name
    without its extension and without its directory, lowercased. Anything empty
    stays empty: a guess here would send a request to the wrong lane.
    """
    name = path.replace("/", "\\").rsplit("\\", 1)[-1].strip()
    if not name:
        return ""
    if name.lower().endswith(".exe"):
        name = name[: -len(".exe")]
    return name.lower()


def foreground_app(dlls: Any = None) -> str:
    """The process name of the window in front, or "" when it cannot be read.

    Empty rather than a guess: the brain omits the line and falls back to refusing
    with a reason, which is better than a confident wrong answer.
    """
    if sys.platform != "win32":
        return ""
    try:
        loader = dlls or _windll()
        user32 = loader.user32
        kernel32 = loader.kernel32
        win_signatures.declare(user32, "user32")
        win_signatures.declare(kernel32, "kernel32")
        hwnd = int(user32.GetForegroundWindow() or 0)  # a null handle is None, not 0
        if not hwnd:
            return ""
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return ""
        try:
            size = wintypes.DWORD(1024)
            path = ctypes.create_unicode_buffer(1024)
            if not kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                return ""
            return app_name_from_path(path.value)
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return ""
