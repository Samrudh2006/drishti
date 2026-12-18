"""Holding Ctrl+Alt+Space to talk, on Linux.

The decision half is `client/hotkey.py`'s `HotkeyState`, which is pure and already
tested without a keyboard. This is the half that has to reach the X server, and it
does it with a passive key grab rather than a hook, because X11 has no hook.

A grab is a different trade from the Windows hook, and the difference is worth
stating where it happens: Windows only observes the chord, so the person's Ctrl, Alt
and Space still reach whatever has focus. A passive grab delivers the chord to us and
to nobody else, so those three keys stop reaching the focused window while the agent
runs. That is the price of a global hotkey on X11 without a compositor extension, and
it is why the grab is only taken while the pill is listening.

Injected keys are not distinguished here. The Windows hook ignores events other
programs inject, because the chord opens the microphone and who can complete it is a
trust boundary. X11 marks nothing as injected, so that boundary cannot be drawn the
same way; what is left is that the chord is a grab, so a program that wanted to open
the microphone would have to grab it first and would then be the one holding it.
"""

from __future__ import annotations

import ctypes
import select
import time
from typing import Callable

from drishti._x11 import X11, open_display

XK_SPACE = 0x20
CONTROL_MASK = 1 << 2
MOD1_MASK = 1 << 3  # Alt
KEY_PRESS = 2
KEY_RELEASE = 3

VK_CONTROL = 0x11
VK_MENU = 0x12
VK_SPACE = 0x20


class HotkeyUnavailable(RuntimeError):
    """No display, or the key could not be grabbed."""


def _grab(display: X11, grab: bool) -> None:
    lib = display.lib
    lib.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    lib.XKeysymToKeycode.restype = ctypes.c_ubyte
    keycode = lib.XKeysymToKeycode(display.display, XK_SPACE)
    if not keycode:
        raise HotkeyUnavailable("this display has no keycode for Space")
    lib.XGrabKey.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong,
        ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ]
    root = display.root
    if grab:
        lib.XGrabKey(display.display, keycode, CONTROL_MASK | MOD1_MASK, root, 0, 1, 1)
    else:
        lib.XUngrabKey(display.display, keycode, CONTROL_MASK | MOD1_MASK, root)
    display.sync()


class LinuxHotkey:
    """A grabbed chord that reports its own press and release."""

    def __init__(self, on_start: Callable[[], None], on_end: Callable[[], None]) -> None:
        self.on_start = on_start
        self.on_end = on_end
        self.display: X11 | None = None
        self.holding = False

    def start(self) -> None:
        self.display = open_display()
        _grab(self.display, True)

    def stop(self) -> None:
        if self.display is None:
            return
        if self.holding:
            self.holding = False
            self.on_end()
        _grab(self.display, False)
        self.display.close()
        self.display = None

    def poll_once(self, timeout: float = 0.5) -> str | None:
        """Wait up to `timeout` for one chord event: "press", "release", or None.

        Other events on this connection are skipped rather than returned as nothing:
        the first thing an X connection delivers after a keycode lookup is often a
        MappingNotify, and a caller that treated that as "no press" would miss the
        press behind it.
        """
        if self.display is None:
            raise HotkeyUnavailable("the grab is not open")
        deadline = time.monotonic() + timeout
        while True:
            if not self.display.pending():
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                fd = self.display.connection_fd()
                ready, _, _ = select.select([fd], [], [], left)
                if not ready:
                    return None
            raw = self.display.next_event()
            kind = raw[0] if raw else 0
            if kind == KEY_PRESS:
                if self.holding:
                    continue
                self.holding = True
                self.on_start()
                return "press"
            if kind == KEY_RELEASE:
                if not self.holding:
                    continue
                self.holding = False
                self.on_end()
                return "release"
