"""The X11 client libraries, loaded through ctypes.

libX11, libXrandr and libXtst are what every X session already has, so reaching
them through ctypes needs no wheel, no compiler and no new dependency. The three
of them cover the three things a Linux desktop needs from the OS: the display
list (XRandR), the pointer's position (XQueryPointer) and injected input (XTest).

XTest is the reason this is possible at all without a helper binary: the X server
generates the events itself, exactly as it would for a real device, so a toolkit
sees a real click rather than a forged client message. The one thing X11 has no
field for is Windows' `dwExtraInfo`, so our own events are not tagged here; the
tag is what the input hook reads back, and X11 has no such hook for a client to
read (see engine/inputtag.py).

Everything is lazy: nothing here is imported or loaded on another platform, and a
host with no X server raises X11Error with the sentence that says so.
"""

from __future__ import annotations

import ctypes
import ctypes.util
from typing import Any


class X11Error(RuntimeError):
    """No X server, or a library the session needs is missing."""


def _load(name: str, soname: str) -> Any:
    path = ctypes.util.find_library(name) or soname
    try:
        return ctypes.CDLL(path)
    except OSError as exc:  # pragma: no cover - depends on the host's packages
        raise X11Error(f"{soname} is not installed ({exc})") from exc


class XRRMonitorInfo(ctypes.Structure):
    """One monitor as XRandR reports it. Field order is the Xlib header's."""

    _fields_ = [
        ("name", ctypes.c_ulong),
        ("primary", ctypes.c_int),
        ("automatic", ctypes.c_int),
        ("noutput", ctypes.c_int),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("mwidth", ctypes.c_int),
        ("mheight", ctypes.c_int),
        ("outputs", ctypes.POINTER(ctypes.c_ulong)),
    ]


class X11:
    """One open display, with the calls this product makes on it."""

    def __init__(self) -> None:
        self.lib = _load("X11", "libX11.so.6")
        self.randr = _load("Xrandr", "libXrandr.so.2")
        self.xtst = _load("Xtst", "libXtst.so.6")
        self._declare()
        display = self.lib.XOpenDisplay(None)
        if not display:
            raise X11Error("no X display: DISPLAY is unset, or the server is not running")
        self.display: Any = display
        self.root: int = int(self.lib.XDefaultRootWindow(self.display))

    def _declare(self) -> None:
        lib, randr, xtst = self.lib, self.randr, self.xtst
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        lib.XDefaultRootWindow.restype = ctypes.c_ulong
        lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        lib.XCloseDisplay.restype = ctypes.c_int
        lib.XFlush.argtypes = [ctypes.c_void_p]
        lib.XFlush.restype = ctypes.c_int
        lib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.XSync.restype = ctypes.c_int
        lib.XStringToKeysym.argtypes = [ctypes.c_char_p]
        lib.XStringToKeysym.restype = ctypes.c_ulong
        lib.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        lib.XKeysymToKeycode.restype = ctypes.c_ubyte
        lib.XDisplayKeycodes.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
        lib.XDisplayKeycodes.restype = ctypes.c_int
        lib.XGetKeyboardMapping.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ubyte,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int),
        ]
        lib.XGetKeyboardMapping.restype = ctypes.POINTER(ctypes.c_ulong)
        lib.XChangeKeyboardMapping.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.c_int,
        ]
        lib.XChangeKeyboardMapping.restype = ctypes.c_int
        lib.XQueryPointer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
        ]
        lib.XQueryPointer.restype = ctypes.c_int
        randr.XRRGetMonitors.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int),
        ]
        randr.XRRGetMonitors.restype = ctypes.POINTER(XRRMonitorInfo)
        randr.XRRFreeMonitors.argtypes = [ctypes.POINTER(XRRMonitorInfo)]
        randr.XRRFreeMonitors.restype = None
        xtst.XTestQueryExtension.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
        ]
        xtst.XTestQueryExtension.restype = ctypes.c_int
        xtst.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        xtst.XTestFakeMotionEvent.restype = ctypes.c_int
        xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        xtst.XTestFakeButtonEvent.restype = ctypes.c_int
        xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        xtst.XTestFakeKeyEvent.restype = ctypes.c_int

    # -- the calls ----------------------------------------------------------

    def flush(self) -> None:
        self.lib.XFlush(self.display)

    def sync(self) -> None:
        self.lib.XSync(self.display, 0)

    def have_xtest(self) -> bool:
        a = ctypes.c_int()
        b = ctypes.c_int()
        c = ctypes.c_int()
        d = ctypes.c_int()
        return bool(self.xtst.XTestQueryExtension(self.display, ctypes.byref(a), ctypes.byref(b),
                                                  ctypes.byref(c), ctypes.byref(d)))

    def keysym(self, name: str) -> int:
        """The keysym for a keysym name, or 0 when X11 does not know it."""
        return int(self.lib.XStringToKeysym(name.encode("utf-8")))

    def keycode(self, keysym: int) -> int:
        return int(self.lib.XKeysymToKeycode(self.display, keysym))

    def keycode_range(self) -> tuple[int, int]:
        lo = ctypes.c_int()
        hi = ctypes.c_int()
        self.lib.XDisplayKeycodes(self.display, ctypes.byref(lo), ctypes.byref(hi))
        return int(lo.value), int(hi.value)

    def keymap(self, first: int, count: int) -> tuple[list[int], int]:
        """The keysyms bound to `count` keycodes from `first`, and the per-keycode width."""
        per = ctypes.c_int()
        table = self.lib.XGetKeyboardMapping(self.display, first, count, ctypes.byref(per))
        width = int(per.value) or 1
        if not table:
            return [], width
        return [int(table[i]) for i in range(count * width)], width

    def set_keymap(self, first: int, width: int, keysyms: list[int]) -> None:
        table = (ctypes.c_ulong * len(keysyms))(*keysyms)
        self.lib.XChangeKeyboardMapping(self.display, first, width, table, len(keysyms) // width)
        self.sync()

    def pointer(self) -> tuple[float, float]:
        root_ret = ctypes.c_ulong()
        child_ret = ctypes.c_ulong()
        rx = ctypes.c_int()
        ry = ctypes.c_int()
        wx = ctypes.c_int()
        wy = ctypes.c_int()
        mask = ctypes.c_uint()
        ok = self.lib.XQueryPointer(
            self.display,
            self.root,
            ctypes.byref(root_ret),
            ctypes.byref(child_ret),
            ctypes.byref(rx),
            ctypes.byref(ry),
            ctypes.byref(wx),
            ctypes.byref(wy),
            ctypes.byref(mask),
        )
        if not ok:
            raise X11Error("XQueryPointer found no pointer on this display")
        return float(rx.value), float(ry.value)

    def monitors(self) -> list[XRRMonitorInfo]:
        """Every active monitor, in XRandR's order. Caller frees through free_monitors."""
        n = ctypes.c_int()
        ptr = self.randr.XRRGetMonitors(self.display, self.root, 1, ctypes.byref(n))
        if not ptr:
            return []
        try:
            return [ptr[i] for i in range(int(n.value))]
        finally:
            self.randr.XRRFreeMonitors(ptr)

    def move_pointer(self, x: float, y: float) -> None:
        # Screen -1 means "the whole screen": the coordinate is virtual-screen space,
        # the same space XRandR reports a monitor's origin in.
        self.xtst.XTestFakeMotionEvent(self.display, -1, int(round(x)), int(round(y)), 0)

    def button(self, number: int, press: bool) -> None:
        self.xtst.XTestFakeButtonEvent(self.display, number, 1 if press else 0, 0)

    def key(self, keycode: int, press: bool) -> None:
        self.xtst.XTestFakeKeyEvent(self.display, keycode, 1 if press else 0, 0)

    def close(self) -> None:
        if getattr(self, "display", None):
            self.lib.XCloseDisplay(self.display)
            self.display = None


def open_display() -> X11:
    """One display for the caller to close, or X11Error saying what is missing."""
    return X11()
