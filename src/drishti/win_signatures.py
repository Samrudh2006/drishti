"""One table of the Win32 functions we call, and the signatures they need.

ctypes assumes `int` for a return value and `int` for an argument when nothing is
declared. A Windows HANDLE, HWND, HDC or HMODULE is pointer-sized, so an undeclared
call truncates it to 32 bits on every 64-bit machine: the value that comes back is
not the handle that went out, and the one that goes back in is not the handle that
came out. It works today by luck, because kernel handles are small integers on
Windows, and it stopped working the first time a call of ours was handed a handle
that was not - which is what took out the private-folder check on 25 December 2026.

So the declarations live here, once, and every caller imports them. A call site that
declares its own argtypes for a function in this table is a test failure
(tests/test_win32_signatures.py), because two descriptions of one function is how
the tenth variant gets written.

The null rule matters as much as the width. A `c_void_p` return is None for a null
handle, not 0, so `if handle:` is the test everywhere, and a null handle must read as
absent rather than as a valid one. `is_null` is here so a caller that has to compare
says what it means.
"""

from __future__ import annotations

import ctypes
from typing import Any

# name -> (argtypes, restype). Only what this tree calls.
#
# HWND/HANDLE/HDC/HBITMAP/HMODULE/HHOOK are all `c_void_p`: pointer-sized, and None
# when the call returns NULL. LPCWSTR is `c_wchar_p`. A DWORD is `wintypes.DWORD`.
SIGNATURES: dict[str, tuple[list[Any], Any]] = {}


def _declare() -> None:
    from ctypes import wintypes

    handle = ctypes.c_void_p
    void = None
    dword = wintypes.DWORD
    int_ = ctypes.c_int
    uint = wintypes.UINT
    bool_ = wintypes.BOOL
    wstr = ctypes.c_wchar_p
    lparam = wintypes.LPARAM
    wparam = wintypes.WPARAM

    SIGNATURES.update(
        {
            # -- user32, handles out
            "GetForegroundWindow": ([], handle),
            "GetDesktopWindow": ([], handle),
            "GetParent": ([handle], handle),
            "GetWindow": ([handle, uint], handle),
            "GetAncestor": ([handle, uint], handle),
            "WindowFromPoint": ([wintypes.POINT], handle),
            "FindWindowW": ([wstr, wstr], handle),
            "CreateWindowExW": (
                [dword, wstr, wstr, dword, int_, int_, int_, int_, handle, handle, handle, handle],
                handle,
            ),
            "GetDC": ([handle], handle),
            "GetWindowDC": ([handle], handle),
            # SetWindowsHookExW is not here: its second argument is the hook procedure,
            # and that type belongs to whoever owns the procedure. It stays declared in
            # act/interrupt_win.py and client/hotkey.py, next to the proc it passes.
            # -- user32, values out
            "PostMessageW": ([handle, uint, wparam, lparam], bool_),
            "GetWindowThreadProcessId": ([handle, ctypes.POINTER(dword)], dword),
            "IsWindow": ([handle], bool_),
            "ShowWindow": ([handle, int_], bool_),
            "SetForegroundWindow": ([handle], bool_),
            "MoveWindow": ([handle, int_, int_, int_, int_, bool_], bool_),
            # -- kernel32, handles out
            "OpenProcess": ([dword, bool_, dword], handle),
            "GetCurrentProcess": ([], handle),
            "GetModuleHandleW": ([wstr], handle),
            "LoadLibraryW": ([wstr], handle),
            "CreateEventW": ([handle, bool_, bool_, wstr], handle),
            "CreateMutexW": ([handle, bool_, wstr], handle),
            "CreateFileW": ([wstr, dword, dword, handle, dword, dword, handle], handle),
            # -- kernel32, values out
            "CloseHandle": ([handle], bool_),
            "ReadProcessMemory": ([handle, handle, handle, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)], bool_),
            "QueryFullProcessImageNameW": ([handle, dword, wstr, ctypes.POINTER(dword)], bool_),
            "TerminateProcess": ([handle, uint], bool_),
            # -- gdi32, handles out
            "CreateCompatibleDC": ([handle], handle),
            "CreateCompatibleBitmap": ([handle, int_, int_], handle),
            "SelectObject": ([handle, handle], handle),
            "CreateDIBSection": ([handle, handle, uint, ctypes.POINTER(handle), handle, dword], handle),
            # -- user32, clipboard and window text
            "OpenClipboard": ([handle], bool_),
            "CloseClipboard": ([], bool_),
            "EmptyClipboard": ([], bool_),
            "GetClipboardData": ([uint], handle),
            "SetClipboardData": ([uint, handle], handle),
            "IsWindowVisible": ([handle], bool_),
            "BringWindowToTop": ([handle], bool_),
            "GetWindowTextLengthW": ([handle], int_),
            "GetWindowTextW": ([handle, wstr, int_], int_),
            "GetClassNameW": ([handle, wstr, int_], int_),
            "SetWindowDisplayAffinity": ([handle, dword], bool_),
            "GetAsyncKeyState": ([int_], ctypes.c_short),
            "GetCursorPos": ([ctypes.POINTER(wintypes.POINT)], bool_),
            # A LONG_PTR is pointer-sized too: `int` truncates it on a 64-bit build.
            "GetWindowLongW": ([handle, int_], ctypes.c_ssize_t),
            "SetWindowLongW": ([handle, int_, ctypes.c_ssize_t], ctypes.c_ssize_t),
            # -- kernel32, heap
            "GlobalAlloc": ([uint, ctypes.c_size_t], handle),
            "GlobalLock": ([handle], handle),
            "GlobalUnlock": ([handle], bool_),
            "GetCurrentThreadId": ([], dword),
            # -- gdi32, pens and stock objects
            "CreatePen": ([int_, int_, dword], handle),
            "GetStockObject": ([int_], handle),
            "DeleteObject": ([handle], bool_),
            "DeleteDC": ([handle], bool_),
            # -- shcore
            "SetProcessDpiAwareness": ([int_], int_),
            # -- advapi32, tokens
            "OpenProcessToken": ([handle, dword, ctypes.POINTER(handle)], bool_),
            # `void` restype: this one is called for its effect and returns nothing.
            "SetProcessDpiAwarenessContext": ([handle], bool_),
        }
    )
    del void


_declare()

# The functions whose return value is a handle, and so must not be truncated.
HANDLE_RETURNING = frozenset(name for name, (_args, restype) in SIGNATURES.items() if restype is ctypes.c_void_p)

# The same defect in other clothes: a LONG_PTR return is pointer-sized as well.
# Named one by one, not derived from the restype: on this platform wintypes.BOOL is
# c_long, so a `restype is c_ssize_t` test would sweep up every boolean in the table.
LONG_PTR_RETURNING = frozenset({"GetWindowLongW", "SetWindowLongW"})

# Everything that must never be declared as `int`.
POINTER_WIDE = HANDLE_RETURNING | LONG_PTR_RETURNING

# Which DLL each function lives in, so `declare` can apply the right half of the table.
_KERNEL32 = frozenset(
    {
        "OpenProcess",
        "GetCurrentProcess",
        "GetModuleHandleW",
        "LoadLibraryW",
        "CreateEventW",
        "CreateMutexW",
        "CreateFileW",
        "CloseHandle",
        "ReadProcessMemory",
        "QueryFullProcessImageNameW",
        "TerminateProcess",
        "GlobalAlloc",
        "GlobalLock",
        "GlobalUnlock",
        "GetCurrentThreadId",
    }
)
_GDI32 = frozenset(
    {"CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject", "CreateDIBSection", "CreatePen", "GetStockObject", "DeleteObject", "DeleteDC"}
)
_ADVAPI32 = frozenset({"OpenProcessToken"})
_SHCORE = frozenset({"SetProcessDpiAwareness"})

IN: dict[str, str] = {}
for _name in SIGNATURES:
    if _name in _KERNEL32:
        IN[_name] = "kernel32"
    elif _name in _GDI32:
        IN[_name] = "gdi32"
    elif _name in _ADVAPI32:
        IN[_name] = "advapi32"
    elif _name in _SHCORE:
        IN[_name] = "shcore"
    else:
        IN[_name] = "user32"


def declare(dll: Any, name: str) -> None:
    """Give one DLL the signatures this table holds for it. Safe to call twice."""
    for function, (_args, restype) in SIGNATURES.items():
        if IN[function] != name:
            continue
        called = getattr(dll, function, None)
        # A test double answers with a plain method, which cannot carry a signature;
        # a real WinDLL answers with a function pointer, which can. Skipping the
        # first is what keeps a fake a fake - it never claims a declaration it does
        # not have - and the Windows tests are the ones that check the real thing.
        if called is None or not hasattr(called, "argtypes"):
            continue
        called.argtypes = list(_args)
        called.restype = restype


def is_null(handle: Any) -> bool:
    """A handle that did not come back. c_void_p gives None for NULL, not 0."""
    return handle is None or handle == 0
