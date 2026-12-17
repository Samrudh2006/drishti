"""The stop key: two Escape presses inside a second stop everything.

One object holds the stop. The input monitor presses it, and the executor and the
brain read it before every action, so a stop lands between two actions rather than
in the middle of one. A stop is never undone: the first reason given is the one the
session reports.

The clock belongs to this object. `press()` reads the monotonic clock itself, so no
caller can hand it a wall-clock reading, a zero, or a value that jumps backwards
between two presses. `press_at(t)` is for a caller that already holds a monotonic
reading - the input monitor has one for every event it sees - and for tests that
must not wait on real time.

A stop is one value rather than a flag beside a reason, so a reader can never see
the flag set without the reason that explains it.
"""

from __future__ import annotations

import threading
import time

DEFAULT_WINDOW_S = 1.0

ESC_TWICE = "Esc pressed twice"


class KillSwitch:
    """The stop flag, and the double-Escape rule that sets it."""

    def __init__(self, window_s: float = DEFAULT_WINDOW_S) -> None:
        if not window_s > 0:
            raise ValueError(
                f"the stop window has to be a positive number of seconds, not {window_s!r}: "
                "a window of zero or less would leave the stop key dead"
            )
        self._window_s = float(window_s)
        self._last: float | None = None
        self._stop: tuple[str, threading.Event] | None = None

    @property
    def window_s(self) -> float:
        """How close two presses have to be. Read-only: it is the stop rule."""
        return self._window_s

    def press(self) -> bool:
        """One Escape key-down, timed here. True if this press stopped everything."""
        return self.press_at(time.monotonic())

    def press_at(self, t: float) -> bool:
        """One Escape key-down at monotonic time `t`. True if it stopped everything.

        A second press after a stop is not a second stop, so this returns False and
        nothing fires twice.
        """
        if self.stopped:
            return False
        last, self._last = self._last, t
        if last is not None and 0.0 <= t - last <= self._window_s:
            self._last = None
            self.trigger(ESC_TWICE)
            return True
        return False

    def trigger(self, reason: str) -> None:
        """Stop everything. The first reason wins; later ones are ignored."""
        if self._stop is not None:
            return
        flag = threading.Event()
        flag.set()
        self._stop = (reason, flag)

    @property
    def stopped(self) -> bool:
        stop = self._stop
        return stop is not None and stop[1].is_set()

    @property
    def reason(self) -> str | None:
        stop = self._stop
        return None if stop is None else stop[0]
