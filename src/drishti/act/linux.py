"""Live input injection on Linux through XTest.

XTest asks the X server to synthesize the event itself, so a toolkit sees a real
click on a real control rather than a client message it can tell apart from one.
That is the whole reason this backend exists: the point of driving a Linux
desktop is that the click lands where a person's click would.

Two things X11 cannot do the way Windows does them, and both are said here
rather than hidden:

* There is no `dwExtraInfo` on an X event, so our own input is not tagged. The
  tag matters to a detector that watches the queue (engine/inputtag.py); X11 has
  no such hook for a client to read, so nothing is tagged and nothing claims to
  be. `XRecord` would see the events but not who sent them.
* A character that is not in the current keyboard layout has no keycode. Typing
  it means binding a spare keycode to its Unicode keysym, pressing it, and
  putting the keymap back - which is what every tool on X11 does, and what
  `_type_char` does below.

Wayland is not covered: XTest is an X server extension and a Wayland session has
no X server to extend. A Wayland desktop needs the RemoteDesktop portal, which
this backend does not speak, and `available()` says so instead of half-working.
"""

from __future__ import annotations

import os
import time
from typing import Any

from drishti._x11 import X11, X11Error, open_display

from .events import OSEvent

# X11 button numbers: the three real ones, then the wheel pairs.
BUTTONS = {"left": 1, "middle": 2, "right": 3}
WHEEL_UP, WHEEL_DOWN, WHEEL_LEFT, WHEEL_RIGHT = 4, 5, 6, 7

# How long to let the server and the other clients absorb a keymap change. A
# character that is not in the layout costs this twice, so typing Telugu is slower
# than typing ASCII; that is the price of a remap and it is stated, not hidden.
REMAP_SETTLE_S = 0.05

# Canonical key name (engine/keys.py) -> the X11 keysym name that presses it.
KEYSYMS = {
    "shift": "Shift_L",
    "rightshift": "Shift_R",
    "control": "Control_L",
    "rightcontrol": "Control_R",
    "option": "Alt_L",
    "rightoption": "Alt_R",
    "cmd": "Super_L",
    "rightcmd": "Super_R",
    "return": "Return",
    "escape": "Escape",
    # On X11, as on Windows, the key labelled Delete rubs out and the other one
    # deletes forward; engine/keys.py already names them that way.
    "delete": "BackSpace",
    "forwarddelete": "Delete",
    "tab": "Tab",
    "space": "space",
    "pageup": "Prior",
    "pagedown": "Next",
    "home": "Home",
    "end": "End",
    "left": "Left",
    "right": "Right",
    "up": "Up",
    "down": "Down",
    "menu": "Menu",
    "capslock": "Caps_Lock",
}

# The function keys are generated because X11 spells them in capitals ("F1") and
# XStringToKeysym is case-sensitive: the canonical lowercase name is not a keysym
# name at all, so a literal copy of the canonical names would resolve to nothing.
KEYSYMS.update({f"f{n}": f"F{n}" for n in range(1, 25)})

# Keys a person can hold while another key is pressed. `fn` is not one of them:
# X11 has no fn key, so a plan that asks for it is refused rather than silently
# pressing nothing.
MODIFIER_KEYSYMS = ("shift", "rightshift", "control", "rightcontrol", "option", "rightoption", "cmd", "rightcmd")


def available() -> bool:
    """Whether this session can inject input: an X server, with XTest in it."""
    if not os.environ.get("DISPLAY"):
        return False
    try:
        x = open_display()
    except X11Error:
        return False
    try:
        return x.have_xtest()
    finally:
        x.close()


def _keysym_for_char(ch: str) -> int:
    """The keysym that types one character.

    Latin-1 keysyms are the code point itself, which is why ASCII and accented
    letters need no remapping. Everything else (Telugu, emoji, CJK) uses X11's
    Unicode keysym range, 0x01000000 plus the code point.
    """
    code = ord(ch)
    return code if code < 0x100 else 0x01000000 | code


class LinuxBackend:
    """Posts events to the X server through XTest."""

    name = "xtest"

    def __init__(self, display: Any = None) -> None:
        self._x: X11 = display if display is not None else open_display()
        self._spare: int | None = None
        self._shift: int | None = None
        self._spare_saved: tuple[int, int, list[int]] | None = None
        self.posted = 0

    # -- the pieces ---------------------------------------------------------

    def _keycode(self, key: str) -> int:
        name = KEYSYMS.get(key, key)
        sym = self._x.keysym(name)
        if not sym:
            raise ValueError(f"X11 has no keysym for {key!r}")
        code = self._x.keycode(sym)
        if not code:
            raise ValueError(f"{key!r} is not on this keyboard layout")
        return code

    def _shift_keycode(self) -> int:
        """The left shift keycode, remembered: every shifted character needs it."""
        if self._shift is None:
            self._shift = self._keycode("shift")
        return self._shift

    def _spare_keycode(self) -> int:
        """A keycode with nothing bound to it, remembered for the session.

        XChangeKeyboardMapping is display-wide, so the fewer keycodes we touch the
        better: one spare is found once and reused, and the keysym bound to it is
        replaced for each character and never left behind.
        """
        if self._spare is not None:
            return self._spare
        lo, hi = self._x.keycode_range()
        for code in range(hi, lo - 1, -1):
            keysyms, width = self._x.keymap(code, 1)
            if keysyms and not any(keysyms):
                self._spare = code
                return code
        raise ValueError("this keyboard has no spare keycode to bind a character to")

    def _type_char(self, ch: str) -> None:
        sym = _keysym_for_char(ch)
        code = self._x.keycode(sym)
        if code:
            # In the layout already: press it, with shift when the character is the
            # shifted one on its key. A capital letter is the same keycode as its
            # lower-case twin, so pressing it bare types "x" for "X" - the window
            # shows something, which is why only a read-back catches it.
            keysyms, width = self._x.keymap(code, 1)
            shifted = bool(keysyms) and keysyms[0] != sym and width > 1 and len(keysyms) > 1 and keysyms[1] == sym
            shift = self._shift_keycode() if shifted else 0
            if shift:
                self._x.key(shift, True)
            self._x.key(code, True)
            self._x.key(code, False)
            if shift:
                self._x.key(shift, False)
            return
        spare = self._spare_keycode()
        keysyms, width = self._x.keymap(spare, 1)
        self._spare_saved = (spare, width, keysyms)
        try:
            self._x.set_keymap(spare, width, [sym] + [0] * (width - 1))
            # The other client learns the new map from a MappingNotify, not from the
            # key event that follows it. Without this pause the application reads the
            # old map and types nothing, which is what a real X server did here.
            time.sleep(REMAP_SETTLE_S)
            self._x.key(spare, True)
            self._x.key(spare, False)
            self._x.sync()
            time.sleep(REMAP_SETTLE_S / 2)
        finally:
            self._x.set_keymap(spare, width, keysyms)
            # And the same pause after putting the map back, so the next character
            # does not race the restore.
            time.sleep(REMAP_SETTLE_S / 2)

    # -- the API the dispatcher uses ---------------------------------------

    def post(self, e: OSEvent) -> None:
        if e.kind == "sleep":
            time.sleep(e.ms / 1000.0)
            return
        if e.kind in {"mouse_move", "mouse_drag", "mouse_down", "mouse_up", "scroll"}:
            if e.x is not None and e.y is not None:
                self._x.move_pointer(e.x, e.y)
            if e.kind == "mouse_down":
                self._x.button(self._button(e.button), True)
            elif e.kind == "mouse_up":
                self._x.button(self._button(e.button), False)
            elif e.kind == "scroll":
                self._scroll(e)
            self._x.flush()
            self.posted += 1
            return
        if e.kind in {"key_down", "key_up"}:
            self._x.key(self._keycode(e.key or ""), e.kind == "key_down")
            self._x.flush()
            self.posted += 1
            return
        if e.kind == "unicode":
            for ch in e.text or "":
                self._type_char(ch)
            self._x.flush()
            self.posted += 1
            # A remapped keycode takes a round trip to settle; without this the
            # next character can arrive before the server has the new map.
            time.sleep(0.004)
            return
        raise ValueError(f"unknown event kind {e.kind}")

    def _button(self, name: str) -> int:
        if name not in BUTTONS:
            raise ValueError(f"unknown mouse button {name!r}")
        return BUTTONS[name]

    def _scroll(self, e: OSEvent) -> None:
        """OSEvent deltas are line units, negative = down, as on the other backends."""
        # X11 counts a wheel notch as a press and a release of its own button.
        pairs = []
        if e.dy:
            pairs += [(WHEEL_DOWN if e.dy < 0 else WHEEL_UP, abs(int(e.dy)))]
        if e.dx:
            pairs += [(WHEEL_RIGHT if e.dx > 0 else WHEEL_LEFT, abs(int(e.dx)))]
        for number, times in pairs:
            for _ in range(max(1, times)):
                self._x.button(number, True)
                self._x.button(number, False)

    def close(self) -> None:
        if self._spare_saved is not None:
            spare, width, keysyms = self._spare_saved
            self._x.set_keymap(spare, width, keysyms)
            self._spare_saved = None
        self._x.close()
