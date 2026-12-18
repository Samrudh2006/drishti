"""Live input injection on macOS through Quartz CGEvents.

Windows posts SendInput and Linux asks the X server to synthesize the event through
XTest. The macOS equivalent is a CGEvent posted to the HID event tap, which is the
same queue the keyboard and trackpad feed, so an application cannot tell our click
from a person's.

Three facts about that decide the shape of this file:

* **The permission is a grant, and a missing one is silent.** A process without
  Accessibility may create and post a CGEvent, and macOS drops it without an error.
  So `available()` asks `CGPreflightPostEventAccess()`, and the refusal names the pane
  a person has to switch on instead of posting nothing and reporting success.
* **The key table already exists.** `engine/keys.py` holds the macOS virtual key codes
  and the CGEventFlags bits, and `act/events.py` puts both on the `OSEvent` it builds
  (`keycode`, `flags`). This file posts the code the plan already means; it does not
  translate key names, and there is no second table to drift.
* **Text outside the layout needs no remapping.** Telugu, emoji, CJK: a key event with
  no keycode, `CGEventKeyboardSetUnicodeString`, posted in chunks of `TYPE_CHUNK`
  UTF-16 units. That is what every macOS tool does, and it is why this backend has no
  clipboard path where the Linux one does.

Every event carries `SIGNATURE` in `kCGEventSourceUserData`, the same value Windows
puts in `dwExtraInfo` and the Linux note in `act/linux.py` says X11 has no room for.
That is what lets a detector tell our input from the person's on this platform.
"""

from __future__ import annotations

import time
from typing import Any

from drishti.engine.inputtag import SIGNATURE

from .events import TYPE_CHUNK, OSEvent

# Quartz event types. Named here rather than read off the module at import time: the
# module does not exist on any machine that is not a Mac, and this file still imports
# there so the refusal can be a sentence instead of an ImportError.
MOUSE_MOVED = 5
LEFT_DOWN, LEFT_UP = 1, 2
RIGHT_DOWN, RIGHT_UP = 3, 4
OTHER_DOWN, OTHER_UP = 25, 26
SCROLL_WHEEL = 22
KEY_DOWN, KEY_UP = 10, 11
HID_EVENT_TAP = 0
SCROLL_UNIT_LINE = 1
# kCGMouseEventClickState: 2 for the second click of a double-click, which is what
# tells an application this is one gesture and not two clicks in a row.
CLICK_STATE_FIELD = 1

BUTTONS: dict[str, tuple[int, int, int]] = {
    "left": (LEFT_DOWN, LEFT_UP, 0),
    "right": (RIGHT_DOWN, RIGHT_UP, 1),
    "middle": (OTHER_DOWN, OTHER_UP, 2),
}

REFUSAL = (
    "live input on macOS needs the Accessibility grant: open System Settings > Privacy & "
    "Security > Accessibility and switch on the app that runs Drishti. macOS accepts a "
    "posted event without it and silently drops it, so nothing is posted until it is on."
)


def _quartz() -> Any:
    import Quartz  # noqa: F401  (the import is the check)

    return Quartz


def trusted() -> bool:
    """Whether macOS will let this process post an event that reaches the screen."""
    try:
        import Quartz as Q
    except Exception:
        return False
    try:
        return bool(Q.CGPreflightPostEventAccess())
    except Exception:
        return False


def available() -> bool:
    """Whether a posted event would arrive here: Quartz, and the post-events grant."""
    try:
        _quartz()
    except Exception:
        return False
    return trusted()


def _chunks(text: str, limit: int) -> list[str]:
    """Split text into pieces of at most `limit` UTF-16 units.

    Counting code points instead would overflow the limit on any astral character -
    an emoji is two UTF-16 units - and the whole point of the limit is that
    `CGEventKeyboardSetUnicodeString` is called with the number of units it will read.
    """
    out: list[str] = []
    current: list[str] = []
    units = 0
    for ch in text:
        width = len(ch.encode("utf-16-le")) // 2
        if units + width > limit and current:
            out.append("".join(current))
            current, units = [], 0
        current.append(ch)
        units += width
    if current:
        out.append("".join(current))
    return out


class QuartzBackend:
    """Posts events to the HID event tap through Quartz."""

    name = "cgevent"

    def __init__(self, quartz: Any = None) -> None:
        self._q: Any = quartz if quartz is not None else _quartz()
        self.posted = 0

    # -- the pieces ---------------------------------------------------------

    def _post(self, event: Any) -> None:
        q = self._q
        # The signature is what a detector reads to know the input was ours. Set on the
        # event rather than the source: the source is shared by everything this process
        # posts, and one field per event is what the Windows tag already is.
        q.CGEventSetIntegerValueField(event, q.kCGEventSourceUserData, SIGNATURE)
        q.CGEventPost(HID_EVENT_TAP, event)
        self.posted += 1

    def _mouse(self, kind: int, x: float, y: float, button: int = 0, click_state: int = 1) -> None:
        q = self._q
        event = q.CGEventCreateMouseEvent(None, kind, (x, y), button)
        if event is None:
            raise RuntimeError(f"Quartz would not create a mouse event at ({x:.0f}, {y:.0f})")
        if click_state > 1:
            q.CGEventSetIntegerValueField(event, CLICK_STATE_FIELD, click_state)
        self._post(event)

    def _scroll(self, e: OSEvent) -> None:
        """OSEvent deltas are CGEvent line units: vertical negative = down."""
        q = self._q
        vertical, horizontal = int(e.dy), int(e.dx)
        if not vertical and not horizontal:
            return
        event = q.CGEventCreateScrollWheelEvent(None, SCROLL_UNIT_LINE, 2, vertical, horizontal)
        if event is None:
            raise RuntimeError("Quartz would not create a scroll event")
        self._post(event)

    def _key(self, e: OSEvent, down: bool) -> None:
        q = self._q
        if e.keycode is None:
            raise ValueError(f"no macOS keycode for {e.key!r}")
        event = q.CGEventCreateKeyboardEvent(None, int(e.keycode), down)
        if event is None:
            raise RuntimeError(f"Quartz would not create a key event for {e.key!r}")
        if e.flags:
            q.CGEventSetFlags(event, int(e.flags))
        self._post(event)

    def _type(self, text: str) -> None:
        q = self._q
        for chunk in _chunks(text, TYPE_CHUNK):
            units = len(chunk.encode("utf-16-le")) // 2
            for down in (True, False):
                event = q.CGEventCreateKeyboardEvent(None, 0, down)
                if event is None:
                    raise RuntimeError("Quartz would not create a key event for text")
                q.CGEventKeyboardSetUnicodeString(event, units, chunk)
                self._post(event)
            # The application reads the chunk on its own run loop; the next one posted
            # in the same tick can arrive before it has taken the first.
            time.sleep(0.002)

    # -- the API the dispatcher uses ---------------------------------------

    def post(self, e: OSEvent) -> None:
        if e.kind == "sleep":
            time.sleep(e.ms / 1000.0)
            return
        if e.kind in {"mouse_move", "mouse_drag"}:
            x, y = self._point(e)
            self._mouse(MOUSE_MOVED, x, y)
            return
        if e.kind in {"mouse_down", "mouse_up"}:
            if e.button not in BUTTONS:
                raise ValueError(f"unknown mouse button {e.button!r}")
            down_kind, up_kind, button = BUTTONS[e.button]
            x, y = self._point(e)
            self._mouse(down_kind if e.kind == "mouse_down" else up_kind, x, y, button, e.click_state)
            return
        if e.kind == "scroll":
            if e.x is not None and e.y is not None:
                self._mouse(MOUSE_MOVED, e.x, e.y)
            self._scroll(e)
            return
        if e.kind in {"key_down", "key_up"}:
            self._key(e, e.kind == "key_down")
            return
        if e.kind == "unicode":
            self._type(e.text or "")
            return
        raise ValueError(f"unknown event kind {e.kind}")

    def _point(self, e: OSEvent) -> tuple[float, float]:
        """Where the event happens: its own point, or the pointer's when it carries none.

        `mouse_down` with no coordinates means "click where the pointer is", which is
        how the executor builds a click after a move; Quartz has no event that acts at
        the cursor without being told where it is, so the current position is read.
        """
        if e.x is not None and e.y is not None:
            return float(e.x), float(e.y)
        q = self._q
        current = q.CGEventGetLocation(q.CGEventCreate(None))
        return float(current.x), float(current.y)
