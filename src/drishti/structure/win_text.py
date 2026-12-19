"""Bounded native edit reads: None is no value observed, not a blank field."""

from __future__ import annotations

import ctypes
from typing import Any

EDIT_CLASSES = ("Edit", "RichEditD2DPT", "RichEdit20W", "RICHEDIT50W")
_EDIT_CLASSES = frozenset(name.casefold() for name in EDIT_CLASSES)
_WM_GETTEXT = 0x000D
_WM_GETTEXTLENGTH = 0x000E
# SMTO_BLOCK | SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT
_FLAGS = 0x0001 | 0x0002 | 0x0020
_TIMEOUT_MS = 100


def pin(fn: Any, args: list[Any], result: Any) -> None:
    try:
        fn.argtypes = args
        fn.restype = result
    except AttributeError:
        pass  # a Python test double has no native ABI


def class_name(api: Any, hwnd: int) -> str:
    """A window's class, as Windows reports it, or "" when it cannot be read."""
    name = ctypes.create_unicode_buffer(64)
    try:
        get = api.GetClassNameW
        pin(get, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int], ctypes.c_int)
        return name.value if get(hwnd, name, len(name)) else ""
    except (AttributeError, OSError):
        return ""


def edit_class(api: Any, hwnd: int) -> bool:
    """A top-level caption or unknown class cannot stand in for a text field."""
    return class_name(api, hwnd).casefold() in _EDIT_CLASSES


def classic_edit(api: Any, hwnd: int) -> bool:
    """The plain `Edit` class, whose text a cross-process WM_GETTEXT answers truthfully.

    The rich-text classes hold their text in their own storage and do not answer a
    WM_GETTEXT from another process the way `Edit` does. A zero-length answer from one of
    them is not evidence that the field is empty - it is evidence that we could not see
    it - and the two were the same value in this code until a retype ran over a field
    that already held the line.
    """
    return class_name(api, hwnd).casefold() == "edit"


def message(api: Any, hwnd: int, msg: int, wparam: int = 0, data: Any = None) -> int | None:
    """Separate delivery/status from the window's result, which can itself be 0."""
    result = ctypes.c_size_t()
    try:
        send = api.SendMessageTimeoutW
        pin(
            send,
            [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p,
             ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_size_t)],
            ctypes.c_ssize_t,
        )
        ok = send(hwnd, msg, wparam, data, _FLAGS, _TIMEOUT_MS, ctypes.byref(result))
    except (AttributeError, OSError):
        return None
    return result.value if ok else None


def read_edit_text(api: Any, hwnd: int, *, capacity: int = 4096) -> str | None:
    """Read a known edit control, preserving a genuine empty string.

    The message must arrive, the result and buffer must agree, and a zero-length
    read must be backed up by a successful length query. A full buffer may be a
    prefix of a larger value, so it is not evidence of a mismatch either.
    """
    buf = ctypes.create_unicode_buffer(capacity)
    count = message(api, hwnd, _WM_GETTEXT, capacity, buf)
    if count is None or count >= capacity - 1:
        return None
    try:
        text = buf.value
    except ValueError:
        return None
    if count != len(text.encode("utf-16-le", errors="surrogatepass")) // 2:
        return None
    # A zero-filled buffer proves nothing on its own. Only a separate successful
    # WM_GETTEXTLENGTH whose result is zero confirms a readable empty edit control.
    if count == 0 and message(api, hwnd, _WM_GETTEXTLENGTH) != 0:
        return None
    return text
