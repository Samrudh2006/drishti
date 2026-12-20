"""An unmistakable "an agent is driving" state, and the beat before it acts.

The pill says what the agent is doing in words, in a corner, in a small font. A
person who is looking at their own work does not read it, and a person who
looked away for ten seconds has no way to know whether the mouse is about to
move. So this is the same fact said in a way that cannot be missed: a border
around every screen, in the marigold the mark takes while it works, with the
words on it. It comes up before the first action and goes away a moment after
the last one.

The other half is the beat. Before each input line the client waits, with the
border already up and the click mark already placed, so a person sees what is
about to happen while there is still time to stop it. Short enough not to read
as a stutter, long enough to read.

Neither half posts input, and neither half is a control: the stop key is the
stop key. This only makes sure that a person who is watching knows.
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass
from typing import Any, Callable

DRIVING_WORDS = "Drishti is driving"
# Long enough to read three words, short enough that a run of clicks still feels
# like a run. The mark is placed before the wait starts, so the eye has something
# to land on for the whole of it.
BEAT_MS = 350
# After the last action the border stays for a moment: a border that vanishes with
# the click would read as a glitch rather than as "it stopped".
HOLD_S = 1.5
BORDER_PX = 10
MARIGOLD = "#b7791f"

# The lanes that post input. Everything else - say, done, note, task, inspect,
# point, wait, draw - happens without touching the person's keyboard or mouse,
# so there is nothing to see and nothing to wait for.
INPUT_LANES = ("input", "element")


@dataclass(frozen=True)
class Beat:
    """One deliberate pause before one line: how long, and what it says."""

    seconds: float
    words: str


def beat_for(verb: str, lane: str, *, ms: int = BEAT_MS) -> Beat | None:
    """The wait before this line, or None for a line that posts nothing."""
    if lane not in INPUT_LANES:
        return None
    if ms <= 0:
        return None
    return Beat(ms / 1000.0, f"{DRIVING_WORDS}: about to {verb}")


def border_rects(width: int, height: int, thickness: int = BORDER_PX) -> list[tuple[int, int, int, int]]:
    """The four edges of the frame, as (x1, y1, x2, y2).

    Pure, so the shape can be checked without a screen. A screen thinner than two
    borders gets a single filled band rather than rectangles that overlap into
    negative sizes.
    """
    width, height = max(0, int(width)), max(0, int(height))
    thick = max(0, int(thickness))
    if width <= 0 or height <= 0 or thick <= 0:
        return []
    if thick * 2 >= min(width, height):
        return [(0, 0, width, height)]
    return [
        (0, 0, width, thick),
        (0, height - thick, width, height),
        (0, thick, thick, height - thick),
        (width - thick, thick, width, height - thick),
    ]


class DrivingLamp:
    """On while the agent is driving, off `hold_s` after the last action.

    `show` and `hide` are the window - a real border in the product, a recorder in
    a test - and `schedule` is the timer, so a test can drive the clock instead of
    waiting on it. The generation counter is what keeps an earlier action's timer
    from switching off a later action's border.
    """

    def __init__(
        self,
        show: Callable[[str], None],
        hide: Callable[[], None],
        *,
        hold_s: float = HOLD_S,
        schedule: Callable[[float, Callable[[], None]], Any] | None = None,
    ) -> None:
        self._show = show
        self._hide = hide
        self.hold_s = float(hold_s)
        self._schedule = schedule or self._timer
        self._pending: asyncio.TimerHandle | None = None
        self._generation = 0
        self.on = False
        self.words = DRIVING_WORDS
        self.shown = 0
        self.hidden = 0

    def _timer(self, seconds: float, done: Callable[[], None]) -> asyncio.TimerHandle:
        # The dispatcher already has a loop. Keep the hide on the same loop as show,
        # and move its deadline instead of starting a thread for every input line.
        return asyncio.get_running_loop().call_later(seconds, done)

    def _cancel_pending(self) -> None:
        pending, self._pending = self._pending, None
        if pending is not None:
            pending.cancel()

    def act(self, words: str = DRIVING_WORDS) -> None:
        """An action is about to happen: show the border, and keep it up for a moment after."""
        self._generation += 1
        self._cancel_pending()
        self.words = words
        if not self.on:
            self.on = True
            self.shown += 1
        self._show(words)
        self._pending = self._schedule(self.hold_s, self._quiet(self._generation))

    def _quiet(self, generation: int) -> Callable[[], None]:
        def done() -> None:
            if generation == self._generation:
                self.off()

        return done

    def off(self) -> None:
        """The agent has stopped driving: take the border away now."""
        self._cancel_pending()
        if self.on:
            self.on = False
            self.hidden += 1
            self._hide()


class DriveBorder:
    """The border itself: one click-through window over every screen.

    A tkinter window on purpose. It is the one window toolkit that is already a
    dependency of the indicator, it needs no build step, and the client only ever
    opens, shows and hides it - a mainloop would fight the session's own loop.
    """

    def __init__(self, thickness: int = BORDER_PX, colour: str = MARIGOLD) -> None:
        self.thickness = thickness
        self.colour = colour
        self._root: Any = None
        self._canvas: Any = None
        self._label: Any = None

    def available(self) -> bool:
        try:
            import tkinter  # noqa: F401
        except Exception:
            return False
        if sys.platform == "win32":
            from .pill.win import has_input_desktop

            return has_input_desktop()
        if sys.platform.startswith("linux") and not __import__("os").environ.get("DISPLAY"):
            return False
        return True

    def open(self) -> bool:  # pragma: no cover - needs a display
        if not self.available():
            return False
        if not border_can_be_click_through(sys.platform):
            # A border nobody can punch out sits over every screen and takes the
            # clicks meant for the app under it, which is the whole task. Measured on
            # Linux: the pointer reached the Save button at (375,367), the press
            # landed on this window (named "tk" in the X tree), and the application
            # never received it - every element press and every coordinate click in a
            # driving session went nowhere while the acknowledgements said "sent".
            return False
        import tkinter as tk

        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        try:
            root.attributes("-alpha", 0.95)
        except Exception:
            pass
        width, height = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{width}x{height}+0+0")
        canvas = tk.Canvas(root, highlightthickness=0, bd=0, bg="#010203")
        canvas.pack(fill="both", expand=True)
        # Everything but the border and the words is punched out, so the person
        # sees their own screen with a frame around it, not a dark sheet.
        try:
            root.attributes("-transparentcolor", "#010203")
        except Exception:
            pass
        for x1, y1, x2, y2 in border_rects(width, height, self.thickness):
            canvas.create_rectangle(x1, y1, x2, y2, fill=self.colour, outline="")
        pad = self.thickness + 14
        canvas.create_rectangle(
            width // 2 - 150, pad - 4, width // 2 + 150, pad + 26, fill=self.colour, outline=""
        )
        label = canvas.create_text(
            width // 2, pad + 11, text=DRIVING_WORDS, fill="#1b1206", font=("Segoe UI", 12, "bold")
        )
        self._root, self._canvas, self._label = root, canvas, label
        root.withdraw()
        # Windows: click-through, never focus, and out of every capture path, so
        # the model never sees the border in the frame it is deciding on.
        try:
            from .client.overlay import failure_note, prepare_tk_window

            applied = prepare_tk_window(root)
            self.overlay = applied
            note = failure_note(applied, "driving border")
            if note and sys.platform == "win32":
                print(f"[drishti] {note}", file=sys.stderr, flush=True)
        except Exception as exc:
            print(f"[drishti] driving border: the overlay could not be applied ({exc})", file=sys.stderr, flush=True)
        return True

    def show(self, words: str = DRIVING_WORDS) -> None:  # pragma: no cover - needs a display
        if self._root is None:
            return
        try:
            self._canvas.itemconfig(self._label, text=words)
            self._root.deiconify()
            self._root.lift()
            self._root.update_idletasks()
        except Exception:
            pass

    def hide(self) -> None:  # pragma: no cover - needs a display
        if self._root is None:
            return
        try:
            self._root.withdraw()
            self._root.update_idletasks()
        except Exception:
            pass

    def close(self) -> None:  # pragma: no cover - needs a display
        root, self._root = self._root, None
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass


def border_can_be_click_through(platform: str) -> bool:
    """Whether a border drawn on this platform can be made click-through.

    One window over every screen is the only way to draw a border around every
    screen, and a window that takes input is a window that eats the clicks the task
    is made of. Windows has the call that punches it out (`client/overlay.py` sets
    the layered, transparent-input style); nothing here does that on Linux or macOS,
    so those platforms get no border rather than a border that swallows the work.

    This is a decision about a platform, not about a window: it is asked before the
    window exists, so the answer cannot depend on how the window came out.
    """
    return platform == "win32"


def open_border() -> DriveBorder | None:
    """The border if this box can draw one. None is a client that still drives, quietly."""
    border = DriveBorder()
    try:
        if border.open():
            return border
    except Exception:
        return None
    return None


def lamp_for(border: DriveBorder | None, *, hold_s: float = HOLD_S) -> DrivingLamp | None:
    """A lamp on a real border, or None when there is nothing to draw on."""
    if border is None:
        return None
    return DrivingLamp(border.show, border.hide, hold_s=hold_s)
