"""The pill on X11: a floating window that shows the buffer it is given.

Two things are worth proving and nothing else: the window is override-redirect, so no
window manager decorates it or moves it, and the pill's own BGRA buffer lands in it.
The pixels are read back out of the window rather than out of the root, because a
root read on a bare X server shows whatever is beneath a 32-bit window - that would
test the absence of a compositor, not the blit.
"""

from __future__ import annotations

import ctypes
import os
import shutil

import pytest

pytestmark = [
    pytest.mark.linux,
    pytest.mark.skipif(
        not os.environ.get("DISPLAY") or shutil.which("Xvfb") is None,
        reason="no X display to float a pill on",
    ),
]


def test_the_pill_is_undecorated_and_shows_its_buffer() -> None:
    from drishti._x11 import X11Error, open_display
    from drishti.pill import win_linux

    try:
        display = open_display()
    except X11Error as missing:
        pytest.skip(f"no display: {missing}")
    width, height = 40, 20
    pill = win_linux.LinuxPillWindow(width, height)
    try:
        pill.open()
        pill.place(100, 60)
        # Premultiplied BGRA: fully opaque red.
        pill.show(bytes([0, 0, 255, 255]) * (width * height))

        lib = display.lib
        lib.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
        lib.XGetImage.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
            ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int,
        ]
        lib.XGetImage.restype = ctypes.c_void_p
        lib.XGetPixel.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        lib.XGetPixel.restype = ctypes.c_ulong

        from drishti._x11 import XWindowAttributes

        attrs = XWindowAttributes()
        lib.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XWindowAttributes)]
        assert lib.XGetWindowAttributes(display.display, pill.window, ctypes.byref(attrs))
        assert attrs.override_redirect == 1, "the pill would be decorated and moved by a window manager"
        assert (attrs.width, attrs.height) == (width, height)

        image = lib.XGetImage(display.display, pill.window, 5, 5, 1, 1, 0xFFFFFFFF, 2)  # ZPixmap
        assert image, "the pill window could not be read back"
        pixel = lib.XGetPixel(ctypes.c_void_p(image), 0, 0)
        assert pixel == 0xFFFF0000, f"the buffer did not land: pixel is {pixel:#x}"
    finally:
        pill.close()
        display.close()
