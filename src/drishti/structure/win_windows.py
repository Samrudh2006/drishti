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
    api = loader(name, use_last_error=True)
    _pin(api)
    return api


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
    titles: bool = True,
) -> list[Window]:
    """Every window a person could be looking at, in the order Windows lists them.

    `titles=False` is for a caller that does not need the title and can get a better one
    elsewhere. Reading a title means asking a window that may already be gone:
    `SendMessageTimeoutW` on a dead handle faults in this process, which is an access
    violation and not an exception, so no guard in front of it can help - the Windows lane
    aborted inside `_title` twice for exactly that. A caller that matches windows by the
    name UI Automation publishes (`uia_win.window`) has no reason to take that risk.
    """
    if not _on_windows() and user32 is None:
        return []
    api = user32 if user32 is not None else _load("user32")
    _pin(api)
    cloaked = cloak if cloak is not None else (lambda hwnd: is_cloaked(hwnd, dwm))
    box = rect_of if rect_of is not None else (lambda hwnd: window_rect(hwnd, dwm))
    foreground = int(api.GetForegroundWindow() or 0)
    handles: list[int] = []

    def collect(hwnd: int, _extra: Any) -> bool:
        """Nothing but the handle.

        This runs inside `EnumWindows`, in a native loop that is calling back into Python.
        Anything that can fault in here unwinds through that loop, and the process dies with
        no Python traceback: that is how the Windows lane aborted inside `_title`'s
        `SendMessageTimeoutW`, on a handle that had gone between the enumeration listing it
        and the read. A window that has gone must cost us a name, not the run - so the
        callback collects and nothing else, and every question is asked afterwards.
        """
        handles.append(int(hwnd))
        return True

    api.EnumWindows(_EnumProc(collect), 0)

    found: list[Window] = []
    for handle in handles:
        try:
            if not api.IsWindow(ctypes.c_void_p(handle)):
                continue
            if not api.IsWindowVisible(ctypes.c_void_p(handle)):
                continue
            if api.IsIconic(ctypes.c_void_p(handle)):
                continue
            if not api.IsWindow(ctypes.c_void_p(handle)):
                continue
            klass = _class_name(api, handle)
            if klass in SHELL_CLASSES:
                continue
            if cloaked(handle):
                continue
            title = _title(api, handle) if titles else ""
            if not title:
                # An untitled helper window is furniture, not something to report - unless
                # it is the window in front, where a blank would be the whole answer.
                if handle != foreground and titles:
                    continue
                title = _label_for(klass)
            found.append(Window(handle, title, box(handle), handle == foreground))
        except Exception:
            # One window that will not answer must not end the list.
            continue
    return found


# The largest title Windows will give: the shell's own limit, so one call always fits.
_TITLE_MAX = 1024

# How the title is asked for. WM_GETTEXT with SMTO_ABORTIFHUNG, bounded at 100 ms.
_WM_GETTEXT = 0x000D
_SMTO_BLOCK = 0x0001
_SMTO_ABORTIFHUNG = 0x0002
_TITLE_WAIT_MS = 100


def _title(api: Any, hwnd: int) -> str:
    """The window's title, asked for in a way a dead handle cannot fault.

    Three versions of this have now crashed the Windows lane. The first asked for the length
    and then the text - two touches on a handle that could die between them. The second made
    a single `GetWindowTextW` call behind two `IsWindow` guards. The third, this one until
    run `50533154200`, argued that `SendMessageTimeoutW` could not fault because an invalid
    handle is refused by the kernel with 0 - **and it faulted anyway, an access violation in
    this function, on a handle that had gone.** The reasoning was wrong, and the reason is
    worth more than the fix: an `IsWindow` guard is a check, not a lock, and a handle can die
    in the microseconds after it. A guard that cannot run is worse than no guard, because it
    reads as one.

    So the enumeration no longer asks anything while it is inside a native callback
    (`list_windows` collects handles and reads titles afterwards), and the read itself is the
    least touching form available: `SendMessageTimeoutW` asks the window's message queue for
    `WM_GETTEXT` rather than dereferencing the handle in this process, and `SMTO_ABORTIFHUNG`
    with a 100 ms bound means a hung app cannot hold the read either. That is a narrower
    window, not a closed one - nothing in Python closes it - which is why the call site
    matters as much as the call.
    """
    buffer = ctypes.create_unicode_buffer(_TITLE_MAX)
    answered = ctypes.c_size_t(0)
    _pin(api)
    try:
        ok = api.SendMessageTimeoutW(
            ctypes.c_void_p(hwnd),
            _WM_GETTEXT,
            _TITLE_MAX,
            buffer,
            _SMTO_BLOCK | _SMTO_ABORTIFHUNG,
            _TITLE_WAIT_MS,
            ctypes.byref(answered),
        )
    except Exception:
        # A backend that refuses the read is a window with no title, not a dead run.
        return ""
    if not ok:
        # Dead handle, or a window that would not answer inside the bound. Either way it
        # has no title; it is not a reason to end the list.
        return ""
    return str(buffer.value or "")


# Every Win32 call this file makes, with its real signature. A ctypes call without a
# pinned prototype is a call whose ABI is a guess: ctypes passes a Python int as a C
# `int`, so a WPARAM or a timeout goes in 32 bits wide, and it leaves the return type to
# the platform. On 039d20a's successor the title call, written without these, faulted
# with 0xc000001d (illegal instruction) where the call before it had faulted with
# 0xc0000005 (access violation) - a different fault at the same call, which is what a
# malformed call looks like rather than a dying window.
#
# The ones that have not crashed yet are the same bug with better luck, so they are all
# here rather than only the one that did. Pinned once per loaded library, keyed by the
# object, so an injected backend is pinned too and a second call site cannot forget.
_HWND = ctypes.c_void_p
_BOOL = ctypes.c_int
_SIGNATURES: dict[str, tuple[list[Any], Any]] = {
    "GetForegroundWindow": ([], _HWND),
    "IsWindow": ([_HWND], _BOOL),
    "IsWindowVisible": ([_HWND], _BOOL),
    "IsIconic": ([_HWND], _BOOL),
    "GetClassNameW": ([_HWND, ctypes.c_void_p, ctypes.c_int], ctypes.c_int),
    "EnumWindows": ([ctypes.c_void_p, ctypes.c_void_p], _BOOL),
    "SendMessageTimeoutW": (
        [
            _HWND,  # HWND
            ctypes.c_uint,  # UINT message
            ctypes.c_size_t,  # WPARAM
            ctypes.c_void_p,  # LPARAM, the buffer
            ctypes.c_uint,  # UINT flags
            ctypes.c_uint,  # UINT timeout
            ctypes.POINTER(ctypes.c_size_t),  # PDWORD_PTR, the answer
        ],
        ctypes.c_ssize_t,  # LRESULT
    ),
    "DwmGetWindowAttribute": (
        [_HWND, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint],
        ctypes.c_long,  # HRESULT
    ),
}

# The libraries this has already been done to. Held by reference rather than by id(),
# because an id is only unique among objects that are alive: the test that pins a fake
# library and drops it let the next fake reuse the same address, so `_pin` skipped it and
# its argtypes stayed unset. That failed on Python 3.12 and passed on 3.11, which is
# exactly the kind of luck a memo keyed on identity should not depend on.
_PINNED: list[Any] = []


def _pin(api: Any) -> None:
    """Give every call in this file its real signature, once per library object.

    A backend that is not a DLL (the fakes in the tests) has no signatures to set; that is
    not an error, it is a backend whose arguments are already Python objects.
    """
    if any(pinned is api for pinned in _PINNED):
        return
    _PINNED.append(api)
    for name, (arguments, result) in _SIGNATURES.items():
        try:
            function = getattr(api, name)
        except (AttributeError, TypeError):
            continue
        try:
            function.argtypes = arguments
            function.restype = result
        except (AttributeError, TypeError):
            continue


_KNOWN_CLASSES = {
    "CabinetWClass": "File Explorer",
    "ExploreWClass": "File Explorer",
    "Notepad": "Notepad",
}


def _label_for(klass: str) -> str:
    """What to call a window whose title could not be read.

    A blank is not a name. Known Windows shell/app classes keep their human name so
    lookups like "File Explorer" still match when WM_GETTEXT comes back empty.
    """
    known = _KNOWN_CLASSES.get(klass)
    if known:
        return f"{known} ({klass})"
    return f"a window ({klass})" if klass else "a window"


def _class_name(api: Any, hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    api.GetClassNameW(ctypes.c_void_p(hwnd), buffer, 256)
    return str(buffer.value or "")


def _enum_proc_type() -> Any:
    return getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


_EnumProc = _enum_proc_type()
