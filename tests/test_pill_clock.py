"""A stopped pill clock is waited for before anything is done to its window.

The clock paints the layered pill window from its own thread. Setting its stop flag says
"stop after this frame"; it does not say the thread has stopped. Closing the window in that
gap is a `show()` on a destroyed HWND - a Win32 assertion in a thread that is entering or
leaving, with no Python error to read. These tests hold the join and the decision that
follows it, on a real thread and a stand-in window, because the window itself needs Windows.
"""

from __future__ import annotations

import threading
import time

from drishti.indicator import PillIndicator


class _Window:
    def __init__(self) -> None:
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


class _Survivor:
    """A clock that will not end, so the join has to time out and be noticed."""

    def join(self, timeout: float | None = None) -> None:
        time.sleep(0.01)

    def is_alive(self) -> bool:
        return True


def test_a_stopped_clock_is_waited_for_before_its_reference_is_dropped() -> None:
    pill = PillIndicator()
    running = threading.Event()

    def paint() -> None:
        running.set()
        time.sleep(0.5)

    clock = threading.Thread(target=paint, name="pill-clock", daemon=True)
    pill._clock = clock
    clock.start()
    assert running.wait(2.0)

    ended = pill._stop_clock()

    assert ended is True, "the clock was still painting when its reference was dropped"
    assert not clock.is_alive(), "the clock was dropped while it was still painting"
    assert pill._clock is None


def test_a_clock_that_outlives_its_join_keeps_its_window_open(capsys: object) -> None:
    """Closing the window under a live paint is the crash, so the window is left alone."""
    pill = PillIndicator()
    window = _Window()
    pill._window = window
    pill._clock = _Survivor()

    pill.close()

    assert window.closed == 0, "the window was closed while its clock was still painting"
    assert pill._clock is None


def test_a_closed_pill_closes_its_window_once_the_clock_has_ended() -> None:
    pill = PillIndicator()
    window = _Window()
    pill._window = window
    pill._clock = threading.Thread(target=lambda: None, name="pill-clock", daemon=True)
    pill._clock.start()

    pill.close()

    assert window.closed == 1
    assert pill._window is None
