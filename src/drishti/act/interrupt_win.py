"""Windows low-level input hooks: WH_KEYBOARD_LL + WH_MOUSE_LL (ctypes).

Listen-only: the hooks always call CallNextHookEx and never modify or block
events. Our own injected events carry OUR_TAG in dwExtraInfo and are ignored
by the shared UserInputMonitor.handle logic.

The two hook procedures do one thing: copy what they were handed into a queue and return.
Everything that follows from an event - counting it, remembering the time, turning two
Escapes into a stop - happens in the pump below, after Windows has the machine back. A
low-level hook runs on every keyboard and mouse event in the system, inside the input
path: a fault there takes the process down, and a slow callback stalls input for
everybody. So nothing in a hook procedure may call anything, and the only two calls it
makes are the ones the hook contract requires - the pass-through, and the wake that tells
this thread's pump there is something to drain.
"""

from __future__ import annotations

import ctypes
import sys
import threading
from collections import deque
from ctypes import wintypes
from typing import Any

from drishti._win32 import OUR_TAG
from drishti import win_signatures

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14

WM_QUIT = 0x0012

# A thread message of our own: the wake a hook procedure posts so the pump, which is
# parked in GetMessageW, comes back and drains what was collected. Nothing Windows
# interprets, and nothing that can fail: PostThreadMessageW answers FALSE for a thread
# that has gone, which is an answer rather than a fault.
WM_DRAIN = 0x8000

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
VK_ESCAPE = 0x1B

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_RBUTTONDOWN = 0x0204
WM_MBUTTONDOWN = 0x0207
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_MOUSEHWHEEL = 0x020E

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t

MOUSE_KINDS = {
    WM_MOUSEMOVE: "mouse_move",
    WM_LBUTTONDOWN: "mouse_down",
    WM_RBUTTONDOWN: "mouse_down",
    WM_MBUTTONDOWN: "mouse_down",
    WM_XBUTTONDOWN: "mouse_down",
    WM_MOUSEWHEEL: "scroll",
    WM_MOUSEHWHEEL: "scroll",
}


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


# The hook procedure type only exists on Windows. The parsers below are pure and
# are what the tests reach, so the module still imports where the hook cannot run.
HOOKPROC: Any = (
    ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)  # type: ignore[attr-defined]
    if sys.platform == "win32"
    else None
)


def key_event(wparam: int, info: KBDLLHOOKSTRUCT) -> tuple[str, int, bool] | None:
    """(kind, virtual-key code, tagged) for key-down events, else None."""
    if wparam not in (WM_KEYDOWN, WM_SYSKEYDOWN):
        return None
    return "key_down", int(info.vkCode), int(info.dwExtraInfo) == OUR_TAG


def mouse_event(wparam: int, info: MSLLHOOKSTRUCT) -> tuple[str, bool] | None:
    """(kind, tagged) for the mouse messages the tap cares about, else None."""
    kind = MOUSE_KINDS.get(wparam)
    if kind is None:
        return None
    return kind, int(info.dwExtraInfo) == OUR_TAG


def _api() -> tuple[Any, Any]:
    user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    # SetWindowsHookExW keeps its declaration here: its second argument is the hook
    # procedure below, and that type is this file's.
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HANDLE
    win_signatures.declare(user32, "user32")
    win_signatures.declare(kernel32, "kernel32")
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostThreadMessageW.restype = wintypes.BOOL
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    return user32, kernel32


def drain(monitor: Any, pending: "deque[tuple[str, int | None, bool]]") -> int:
    """Hand everything the hooks collected to the monitor, off the hook's stack.

    The events are in the order the hooks saw them, so two Escapes a moment apart are
    still two Escapes a moment apart. One event the monitor refuses does not stop the
    rest: an event that raises here is an event nobody can act on, not a reason to stop
    reading the person's keyboard.
    """
    delivered = 0
    while pending:
        kind, keycode, tagged = pending.popleft()
        delivered += 1
        try:
            monitor.handle(kind, keycode, tagged)
        except Exception:
            continue
    return delivered


def run_hook(monitor: Any, api: tuple[Any, Any] | None = None) -> None:
    """Install both hooks on the calling thread and pump messages until stopped."""
    user32, kernel32 = api if api is not None else _api()
    msg = wintypes.MSG()
    # Create this thread's message queue before another thread can post WM_QUIT.
    user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

    escape_down = False
    pending: deque[tuple[str, int | None, bool]] = deque()
    thread_id = int(kernel32.GetCurrentThreadId())

    def keyboard_proc(n_code: int, wparam: int, lparam: int) -> Any:
        nonlocal escape_down
        if n_code >= 0:
            try:
                info = KBDLLHOOKSTRUCT.from_address(int(lparam))
                parsed = key_event(int(wparam), info)
                repeated_escape = False
                if info.vkCode == VK_ESCAPE and info.dwExtraInfo != OUR_TAG and not (info.flags & 0x10):
                    if wparam in (WM_KEYUP, WM_SYSKEYUP):
                        escape_down = False
                    elif wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        repeated_escape, escape_down = escape_down, True
                if parsed and not repeated_escape:
                    kind, keycode, tagged = parsed
                    pending.append((kind, keycode, tagged))
                    user32.PostThreadMessageW(thread_id, WM_DRAIN, 0, 0)
            except Exception:
                pass
        return user32.CallNextHookEx(None, n_code, wparam, lparam)

    def mouse_proc(n_code: int, wparam: int, lparam: int) -> Any:
        if n_code >= 0:
            try:
                parsed = mouse_event(int(wparam), MSLLHOOKSTRUCT.from_address(int(lparam)))
                if parsed:
                    kind, tagged = parsed
                    pending.append((kind, None, tagged))
                    user32.PostThreadMessageW(thread_id, WM_DRAIN, 0, 0)
            except Exception:
                pass
        return user32.CallNextHookEx(None, n_code, wparam, lparam)

    kb_proc = HOOKPROC(keyboard_proc)
    mouse_proc_ref = HOOKPROC(mouse_proc)
    hmod = kernel32.GetModuleHandleW(None)
    h_keyboard = user32.SetWindowsHookExW(WH_KEYBOARD_LL, kb_proc, hmod, 0)
    if not h_keyboard:
        monitor.error = f"could not install keyboard hook (Windows error {ctypes.get_last_error()})"  # type: ignore[attr-defined]
        monitor._ready.set()
        return
    h_mouse = user32.SetWindowsHookExW(WH_MOUSE_LL, mouse_proc_ref, hmod, 0)
    if not h_mouse:
        err = ctypes.get_last_error()  # type: ignore[attr-defined]
        user32.UnhookWindowsHookEx(h_keyboard)
        monitor.error = f"could not install mouse hook (Windows error {err})"
        monitor._ready.set()
        return
    # Both callback objects stay in this stack frame until we unhook.
    monitor._hook_thread_id = int(kernel32.GetCurrentThreadId())
    monitor._ready.set()
    try:
        while not monitor.error:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret == -1:
                raise ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined]
            # Everything collected since the last turn of this loop, including the events
            # that came with the quit: the person who pressed Escape twice meant it.
            drain(monitor, pending)
            if ret == 0:
                break
    finally:
        user32.UnhookWindowsHookEx(h_keyboard)
        user32.UnhookWindowsHookEx(h_mouse)
        monitor._hook_thread_id = None


def stop_hook(monitor: Any) -> None:
    thread_id = getattr(monitor, "_hook_thread_id", None)
    if not thread_id:
        return
    user32, _kernel32 = _api()
    user32.PostThreadMessageW(int(thread_id), WM_QUIT, 0, 0)
    thread = getattr(monitor, "_thread", None)
    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=2.0)
    monitor._hook_thread_id = None
