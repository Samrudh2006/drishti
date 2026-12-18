"""The floating pill, on X11.

Windows builds the pill as a layered Win32 window. X11 has no layers: the window is
a depth-32 override-redirect window, which the window manager never decorates or
moves, and the pill's own buffer is blitted into it as premultiplied BGRA. Override
redirect is what makes it float over other windows without asking anyone, and it is
also why the pill must keep itself raised: nothing else will.

Only what the pill needs is here - create, place, blit, destroy - because the drawing
already exists in pill/draw.py and produces the same buffer Windows consumes.
"""

from __future__ import annotations

import ctypes

from drishti._x11 import X11, open_display

CW_BACK_PIXEL = 1 << 1
CW_BORDER_PIXEL = 1 << 3
CW_OVERRIDE_REDIRECT = 1 << 9
CW_COLORMAP = 1 << 13
INPUT_OUTPUT = 1
Z_PIXMAP = 2


class PillUnavailable(RuntimeError):
    """No display, or no 32-bit visual to build the pill on."""


class XSetWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("background_pixmap", ctypes.c_ulong),
        ("background_pixel", ctypes.c_ulong),
        ("border_pixmap", ctypes.c_ulong),
        ("border_pixel", ctypes.c_ulong),
        ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int),
        ("event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int),
        ("colormap", ctypes.c_ulong),
        ("cursor", ctypes.c_ulong),
    ]


class XVisualInfo(ctypes.Structure):
    _fields_ = [
        ("visual", ctypes.c_void_p),
        ("visualid", ctypes.c_ulong),
        ("screen", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("class_", ctypes.c_int),
        ("red_mask", ctypes.c_ulong),
        ("green_mask", ctypes.c_ulong),
        ("blue_mask", ctypes.c_ulong),
        ("colormap_size", ctypes.c_int),
        ("bits_per_rgb", ctypes.c_int),
    ]


def _argb_visual(display: X11) -> XVisualInfo:
    lib = display.lib
    lib.XGetVisualInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.c_long,
        ctypes.POINTER(XVisualInfo),
        ctypes.POINTER(ctypes.c_int),
    ]
    lib.XGetVisualInfo.restype = ctypes.POINTER(XVisualInfo)
    template = XVisualInfo()
    count = ctypes.c_int()
    info = lib.XGetVisualInfo(display.display, 0, ctypes.byref(template), ctypes.byref(count))
    if not info:
        raise PillUnavailable("this display reports no visuals")
    for index in range(count.value):
        candidate = info[index]
        if candidate.depth == 32 and candidate.class_ == 4:  # TrueColor
            return candidate  # type: ignore[no-any-return]
    raise PillUnavailable("this display has no 32-bit TrueColor visual to draw the pill on")


class LinuxPillWindow:
    """A floating, undecorated window the pill's buffer is blitted into."""

    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.display: X11 | None = None
        self.window = 0
        self.gc = 0
        self.visual: XVisualInfo | None = None

    def open(self) -> None:
        display = open_display()
        lib = display.lib
        visual = _argb_visual(display)
        self.visual = visual
        lib.XCreateColormap.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_int]
        lib.XCreateColormap.restype = ctypes.c_ulong
        colormap = lib.XCreateColormap(display.display, display.root, visual.visual, 0)  # AllocNone

        attrs = XSetWindowAttributes()
        attrs.override_redirect = 1
        attrs.colormap = colormap
        attrs.background_pixel = 0
        # A window whose depth differs from its parent's must set its border pixel:
        # X refuses the create with BadMatch otherwise, and the message says nothing
        # about which attribute is missing. This is the depth-32 pill on a depth-24
        # root, so it applies always.
        attrs.border_pixel = 0
        lib.XCreateWindow.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(XSetWindowAttributes),
        ]
        lib.XCreateWindow.restype = ctypes.c_ulong
        self.window = lib.XCreateWindow(
            display.display,
            display.root,
            0,
            0,
            self.width,
            self.height,
            0,
            32,
            INPUT_OUTPUT,
            visual.visual,
            CW_OVERRIDE_REDIRECT | CW_COLORMAP | CW_BACK_PIXEL | CW_BORDER_PIXEL,
            ctypes.byref(attrs),
        )
        lib.XCreateGC.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
        lib.XCreateGC.restype = ctypes.c_void_p
        self.gc = int(lib.XCreateGC(display.display, self.window, 0, None) or 0)
        self.display = display

    def place(self, x: int, y: int) -> None:
        if self.display is None:
            raise PillUnavailable("the window is not open")
        lib = self.display.lib
        lib.XMoveResizeWindow.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
        ]
        lib.XMoveResizeWindow(self.display.display, self.window, x, y, self.width, self.height)
        self.display.sync()

    def show(self, buffer: bytes) -> None:
        """Blit a BGRA buffer of width*height*4 bytes into the window and raise it."""
        if self.display is None:
            raise PillUnavailable("the window is not open")
        if len(buffer) != self.width * self.height * 4:
            raise ValueError(f"the pill buffer is {len(buffer)} bytes, expected {self.width * self.height * 4}")
        lib = self.display.lib
        lib.XCreateImage.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_int,
        ]
        lib.XCreateImage.restype = ctypes.c_void_p
        data = ctypes.create_string_buffer(buffer, len(buffer))
        image = lib.XCreateImage(
            self.display.display,
            self.visual.visual if self.visual else None,
            32,
            Z_PIXMAP,
            0,
            data,
            self.width,
            self.height,
            32,
            0,
        )
        if not image:
            raise PillUnavailable("this display would not make an image for the pill")
        lib.XPutImage.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
        ]
        # Map before the blit: mapping a window clears it to its background pixel, so
        # a buffer written first is wiped by the map that shows it.
        lib.XMapRaised.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        lib.XMapRaised(self.display.display, self.window)
        self.display.sync()
        lib.XPutImage(
            self.display.display,
            self.window,
            ctypes.c_void_p(self.gc),
            ctypes.c_void_p(image),
            0,
            0,
            0,
            0,
            self.width,
            self.height,
        )
        self.display.sync()

    def close(self) -> None:
        if self.display is None:
            return
        self.display.lib.XDestroyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.display.lib.XDestroyWindow(self.display.display, self.window)
        self.display.sync()
        self.display.close()
        self.display = None
