"""The field the caret is in, read from the control that has it.

Undo needs one fact before it may send a backspace: what the focused field holds right
now, and where the caret sits in it. This is where that is read on Windows, and nowhere
else - every other platform, and every Windows control that cannot answer, gets None,
and None is what makes undo refuse instead of deleting text it cannot see.

How: the control that has keyboard focus in the foreground window, by
`GetGUIThreadInfo`, then its text by `WM_GETTEXT` and its selection by `EM_GETSEL`. That
covers the edit controls this program types into, which is where undo has something to
put back.

What it does not cover, and says so by answering None rather than guessing: a browser's
text field, a document surface, anything that draws its own text and has no window of
its own. A refusal that names its limit is worth more than a backspace into a page.

The caret is reported only when there is a caret: a selection answers None, because a
backspace over a selection deletes the selection and not the character before it.
"""

from __future__ import annotations

import sys
from typing import Any

from .undo import Field

__all__ = ["read"]

WM_GETTEXT = 0x000D
WM_GETTEXTLENGTH = 0x000E
EM_GETSEL = 0x00B0


def focused_control() -> int | None:
    """The control that has keyboard focus in the foreground window, or None.

    The handle, not its text: this is what tells a second line of typing that the
    field the first one landed in still has the caret, so typing into it again does
    not need to click and lose whatever the field was showing.

    Asked of the element helper process: `GetGUIThreadInfo` reads the foreground
    program's own thread state, which is the same kind of cross-process call the element
    walk was moved out of this process for. A helper that is dead answers None here,
    exactly as a control that cannot answer does, because the caller's rule is "I cannot
    tell" rather than "this failed".
    """
    if sys.platform != "win32":
        return None
    try:
        from drishti.structure.reader import focused_now

        return focused_now()
    except Exception:
        return None


def read() -> Field | None:
    """The focused field, or None when nothing here can read one.

    Out of process for the same reason as `focused_control`, and with the same answer
    when the helper cannot be asked: None, which is what makes undo refuse rather than
    backspace into a field it cannot see.
    """
    if sys.platform != "win32":
        return None
    try:
        from drishti.structure.reader import field_now

        got = field_now()
    except Exception:
        # A platform call that will not answer is not a reason to fail a command; it
        # is the reason undo says it cannot see the field.
        return None
    if got is None:
        return None
    caret = got.get("caret")
    return Field(text=str(got.get("text") or ""), caret=int(caret) if caret is not None else None)


def _thread_info() -> tuple[Any, Any, Any]:  # pragma: no cover - needs a Windows desktop to answer
    """The foreground thread's focus info and the pieces needed to read a field.

    One struct, two callers: the field's text and caret for undo, and the focused
    control's handle for telling a second line of typing that the field is still
    the one it typed into.
    """
    import ctypes
    from ctypes import wintypes

    class GUITHREADINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("hwndActive", wintypes.HWND),
            ("hwndFocus", wintypes.HWND),
            ("hwndCapture", wintypes.HWND),
            ("hwndMenuOwner", wintypes.HWND),
            ("hwndMoveSize", wintypes.HWND),
            ("hwndCaret", wintypes.HWND),
            ("rcCaret", wintypes.RECT),
        ]

    # `WinDLL` exists only on Windows, so typeshed does not declare it and a plain
    # attribute access fails the type check on the machine that runs the tests. It is
    # read out of the module instead, which is the same lookup without the claim that
    # every platform has it.
    windll = ctypes.__dict__["WinDLL"]
    user32 = windll("user32", use_last_error=True)
    user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUITHREADINFO)]
    user32.GetGUIThreadInfo.restype = wintypes.BOOL
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = ctypes.c_ssize_t

    info = GUITHREADINFO()
    info.cbSize = ctypes.sizeof(GUITHREADINFO)
    if not user32.GetGUIThreadInfo(0, ctypes.byref(info)) or not info.hwndFocus:
        return None, user32, ctypes
    return info, user32, ctypes


def _focused_control() -> int | None:  # pragma: no cover - needs a Windows desktop to answer
    info, _user32, _ctypes = _thread_info()
    if info is None:
        return None
    return int(info.hwndFocus or 0) or None


def _windows() -> Field | None:  # pragma: no cover - needs a Windows desktop to answer
    info, user32, ctypes = _thread_info()
    if info is None:
        return None
    focus = info.hwndFocus

    length = int(user32.SendMessageW(focus, WM_GETTEXTLENGTH, 0, 0))
    if length < 0:
        return None
    buffer = ctypes.create_unicode_buffer(length + 1)
    copied = int(user32.SendMessageW(focus, WM_GETTEXT, length + 1, ctypes.cast(buffer, ctypes.c_void_p).value or 0))
    if copied < 0:
        return None
    text = buffer.value

    selection = int(user32.SendMessageW(focus, EM_GETSEL, 0, 0)) & 0xFFFFFFFF
    start, end = selection & 0xFFFF, (selection >> 16) & 0xFFFF
    # A selection is not a caret: a backspace over one deletes the selection.
    caret = start if start == end else None
    return Field(text=text, caret=caret)
