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


class XWindowAttributes(ctypes.Structure):
    """XGetWindowAttributes' struct. Only the fields we read are named; the rest is
    padding of the right size, because the struct's layout is the Xlib header's."""

    _fields_ = [
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("border_width", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("visual", ctypes.c_void_p),
        ("root", ctypes.c_ulong),
        ("class_", ctypes.c_int),
        ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int),
        ("colormap", ctypes.c_ulong),
        ("map_installed", ctypes.c_int),
        ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long),
        ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


class XClassHint(ctypes.Structure):
    _fields_ = [("res_name", ctypes.c_char_p), ("res_class", ctypes.c_char_p)]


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
        lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        lib.XInternAtom.restype = ctypes.c_ulong
        lib.XGetWindowProperty.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_long,
            ctypes.c_long,
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)),
        ]
        lib.XGetWindowProperty.restype = ctypes.c_int
        lib.XFree.argtypes = [ctypes.c_void_p]
        lib.XFree.restype = ctypes.c_int
        lib.XQueryTree.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
            ctypes.POINTER(ctypes.c_uint),
        ]
        lib.XQueryTree.restype = ctypes.c_int
        lib.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XWindowAttributes)]
        lib.XGetWindowAttributes.restype = ctypes.c_int
        lib.XTranslateCoordinates.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong),
        ]
        lib.XTranslateCoordinates.restype = ctypes.c_int
        lib.XRaiseWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        lib.XRaiseWindow.restype = ctypes.c_int
        lib.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        lib.XSetInputFocus.restype = ctypes.c_int
        lib.XGetInputFocus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)]
        lib.XGetInputFocus.restype = ctypes.c_int
        lib.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_char_p)]
        lib.XFetchName.restype = ctypes.c_int
        lib.XGetClassHint.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XClassHint)]
        lib.XGetClassHint.restype = ctypes.c_int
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

    # -- windows ------------------------------------------------------------

    def atom(self, name: str) -> int:
        return int(self.lib.XInternAtom(self.display, name.encode("ascii"), 0))

    def prop(self, window: int, name: str) -> tuple[int, int, bytes]:
        """One property as (type, format, raw bytes); type 0 means it is not set.

        EWMH is the only way a client can see another application's window, and it
        is what every desktop sets: the window list, the pid, the name.
        """
        actual_type = ctypes.c_ulong()
        actual_format = ctypes.c_int()
        nitems = ctypes.c_ulong()
        after = ctypes.c_ulong()
        data = ctypes.POINTER(ctypes.c_ubyte)()
        status = self.lib.XGetWindowProperty(
            self.display,
            window,
            self.atom(name),
            0,
            65536,
            0,
            0,
            ctypes.byref(actual_type),
            ctypes.byref(actual_format),
            ctypes.byref(nitems),
            ctypes.byref(after),
            ctypes.byref(data),
        )
        if status != 0 or not data:
            return (0, 0, b"")
        try:
            size = int(nitems.value) * (int(actual_format.value) // 8 or 1)
            return (int(actual_type.value), int(actual_format.value), bytes(data[:size]))
        finally:
            self.lib.XFree(data)

    def prop_cardinals(self, window: int, name: str) -> list[int]:
        _, fmt, raw = self.prop(window, name)
        if fmt != 32:
            return []
        count = len(raw) // 4
        return [int.from_bytes(raw[i * 4 : i * 4 + 4], "little") for i in range(count)]

    def prop_text(self, window: int, name: str) -> str:
        _, _, raw = self.prop(window, name)
        return raw.decode("utf-8", "replace").rstrip("\x00")

    def children(self, window: int | None = None) -> list[int]:
        """The window's children in stacking order, bottom first."""
        root_ret = ctypes.c_ulong()
        parent_ret = ctypes.c_ulong()
        kids = ctypes.POINTER(ctypes.c_ulong)()
        n = ctypes.c_uint()
        ok = self.lib.XQueryTree(
            self.display, self.root if window is None else window,
            ctypes.byref(root_ret), ctypes.byref(parent_ret), ctypes.byref(kids), ctypes.byref(n),
        )
        if not ok or not kids:
            return []
        try:
            return [int(kids[i]) for i in range(int(n.value))]
        finally:
            self.lib.XFree(kids)

    def title(self, window: int) -> str:
        """_NET_WM_NAME (UTF-8), then WM_NAME, then nothing."""
        name = self.prop_text(window, "_NET_WM_NAME")
        if name:
            return name
        got = ctypes.c_char_p()
        if self.lib.XFetchName(self.display, window, ctypes.byref(got)) and got.value:
            try:
                return got.value.decode("utf-8", "replace")
            finally:
                self.lib.XFree(got)
        return ""

    def wm_class(self, window: int) -> tuple[str, str]:
        hint = XClassHint()
        if not self.lib.XGetClassHint(self.display, window, ctypes.byref(hint)):
            return ("", "")
        return (
            (hint.res_name or b"").decode("utf-8", "replace"),
            (hint.res_class or b"").decode("utf-8", "replace"),
        )

    def pid(self, window: int) -> int | None:
        found = self.prop_cardinals(window, "_NET_WM_PID")
        return found[0] if found else None

    def rect(self, window: int) -> tuple[int, int, int, int]:
        """The window's frame in root coordinates: left, top, width, height."""
        attrs = XWindowAttributes()
        if not self.lib.XGetWindowAttributes(self.display, window, ctypes.byref(attrs)):
            raise X11Error(f"window 0x{window:x} is gone")
        x = ctypes.c_int()
        y = ctypes.c_int()
        child = ctypes.c_ulong()
        self.lib.XTranslateCoordinates(
            self.display, window, self.root, 0, 0, ctypes.byref(x), ctypes.byref(y), ctypes.byref(child)
        )
        return (int(x.value), int(y.value), int(attrs.width), int(attrs.height))

    def is_mapped(self, window: int) -> bool:
        """Whether the window is on screen. IsViewable is 2; focus needs a mapped window."""
        attrs = XWindowAttributes()
        if not self.lib.XGetWindowAttributes(self.display, window, ctypes.byref(attrs)):
            return False
        return int(attrs.map_state) == 2

    def raise_and_focus(self, window: int) -> None:
        self.lib.XRaiseWindow(self.display, window)
        self.lib.XSetInputFocus(self.display, window, 1, 0)  # RevertToPointerRoot
        self.sync()

    def focused(self) -> int:
        win = ctypes.c_ulong()
        revert = ctypes.c_int()
        self.lib.XGetInputFocus(self.display, ctypes.byref(win), ctypes.byref(revert))
        return int(win.value)

    # -- the clipboard ------------------------------------------------------

    def create_window(self, width: int = 1, height: int = 1) -> int:
        """A window of ours: one pixel to own a selection, or bigger to be clicked."""
        self.lib.XCreateSimpleWindow.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
            ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_ulong,
        ]
        self.lib.XCreateSimpleWindow.restype = ctypes.c_ulong
        return int(self.lib.XCreateSimpleWindow(self.display, self.root, 0, 0, width, height, 0, 0, 0))

    def select_input(self, window: int, mask: int) -> None:
        """Ask the server to deliver these events to this client for that window."""
        self.lib.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
        self.lib.XSelectInput.restype = ctypes.c_int
        self.lib.XSelectInput(self.display, window, mask)

    def map_window(self, window: int) -> None:
        self.lib.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.lib.XMapWindow.restype = ctypes.c_int
        self.lib.XMapWindow(self.display, window)
        self.sync()

    def destroy_window(self, window: int) -> None:
        self.lib.XDestroyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.lib.XDestroyWindow.restype = ctypes.c_int
        self.lib.XDestroyWindow(self.display, window)

    def selection_owner(self, selection: str = "CLIPBOARD") -> int:
        self.lib.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.lib.XGetSelectionOwner.restype = ctypes.c_ulong
        return int(self.lib.XGetSelectionOwner(self.display, self.atom(selection)))

    def own_selection(self, window: int, selection: str = "CLIPBOARD") -> None:
        self.lib.XSetSelectionOwner.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
        ]
        self.lib.XSetSelectionOwner.restype = ctypes.c_int
        self.lib.XSetSelectionOwner(self.display, self.atom(selection), window, 0)  # CurrentTime
        self.sync()

    def set_prop(self, window: int, prop: int, type_atom: int, fmt: int, data: bytes) -> None:
        """Write a property by atom, so the clipboard can answer with text or with atoms."""
        self.lib.XChangeProperty.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
            ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int,
        ]
        self.lib.XChangeProperty.restype = ctypes.c_int
        buf = ctypes.create_string_buffer(data, max(1, len(data)))
        self.lib.XChangeProperty(self.display, window, prop, type_atom, fmt, 0, buf, len(data))

    def pending(self) -> bool:
        self.lib.XPending.argtypes = [ctypes.c_void_p]
        self.lib.XPending.restype = ctypes.c_int
        return bool(self.lib.XPending(self.display))

    def next_event(self) -> bytes:
        """The next event as its raw bytes; the caller reads the fields it needs."""
        self.lib.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.lib.XNextEvent.restype = ctypes.c_int
        buf = ctypes.create_string_buffer(192)
        self.lib.XNextEvent(self.display, buf)
        return bytes(buf.raw)

    def connection_fd(self) -> int:
        self.lib.XConnectionNumber.argtypes = [ctypes.c_void_p]
        self.lib.XConnectionNumber.restype = ctypes.c_int
        return int(self.lib.XConnectionNumber(self.display))

    def send_selection_notify(self, requestor: int, selection: int, target: int, prop: int, event_bytes: bytes) -> None:
        """Deliver one SelectionNotify. The bytes are built by the caller."""
        self.lib.XSendEvent.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p,
        ]
        self.lib.XSendEvent.restype = ctypes.c_int
        buf = ctypes.create_string_buffer(event_bytes, len(event_bytes))
        self.lib.XSendEvent(self.display, requestor, 0, 0, buf)
        self.sync()

    def close(self) -> None:
        if getattr(self, "display", None):
            self.lib.XCloseDisplay(self.display)
            self.display = None


def open_display() -> X11:
    """One display for the caller to close, or X11Error saying what is missing."""
    return X11()
