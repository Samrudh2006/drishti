"""The stop key's own rules.

The first six tests were written against the vendored module before it was
replaced, so they state behaviour that already held; the section at the end states
what our module does differently, one test per claim. The end-to-end path through
the input monitor is pinned separately, in tests/test_engine_act.py, and was not
touched.

Every test here drives the clock by hand, so none of them waits on wall time.
"""

from __future__ import annotations

import importlib
import threading
from typing import Any

import pytest


def killswitch(**kwargs: Any) -> Any:
    module = importlib.import_module("drishti.killswitch")
    return module.KillSwitch(**kwargs)


def press(ks: Any, t: float) -> bool:
    """One Escape key-down at time t. The name is the only thing that changes with
    the module; the rules below are the rules either way."""
    return ks.press_at(t)


def test_two_presses_inside_the_window_stop_and_say_why() -> None:
    ks = killswitch()
    assert press(ks, 10.0) is False, "one press is not a stop"
    assert press(ks, 10.5) is True
    assert ks.stopped is True
    assert ks.reason == "Esc pressed twice"


def test_two_presses_outside_the_window_do_not_stop() -> None:
    ks = killswitch()
    press(ks, 10.0)
    assert press(ks, 12.0) is False
    assert ks.stopped is False
    assert ks.reason is None


def test_a_press_that_goes_backwards_is_not_a_pair() -> None:
    """A clock that jumps back is not two presses; it must not stop anything."""
    ks = killswitch()
    press(ks, 10.0)
    assert press(ks, 9.0) is False
    assert ks.stopped is False


def test_the_window_is_a_constructor_argument_and_one_second_by_default() -> None:
    assert killswitch().window_s == 1.0
    wide = killswitch(window_s=3.0)
    press(wide, 10.0)
    assert press(wide, 12.9) is True, "inside the wider window"


def test_the_first_reason_wins() -> None:
    ks = killswitch()
    ks.trigger("the first thing that happened")
    ks.trigger("a later thing")
    assert ks.reason == "the first thing that happened"
    assert ks.stopped is True


def test_a_stop_is_visible_from_another_thread_at_once() -> None:
    """The brain checks this flag from its own thread; a stop must not wait."""
    ks = killswitch()
    seen: list[bool] = []
    ready = threading.Event()

    def watch() -> None:
        ready.set()
        for _ in range(1000):
            if ks.stopped:
                seen.append(True)
                return
            threading.Event().wait(0.001)
        seen.append(False)

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    assert ready.wait(1.0)
    ks.trigger("stopped by a test")
    thread.join(timeout=5.0)
    assert seen == [True]


# ------------------------------------------------- what our module does better


def test_a_press_after_a_stop_is_not_a_second_stop() -> None:
    """A stop fires once. The old module reported every later pair as a stop too."""
    ks = killswitch()
    press(ks, 10.0)
    assert press(ks, 10.5) is True
    assert press(ks, 20.0) is False, "the first press after a stop starts a new pair"
    assert press(ks, 20.5) is False, "and a pair after a stop is not a second stop"
    assert ks.reason == "Esc pressed twice"


def test_press_times_itself_so_no_caller_can_supply_a_clock() -> None:
    """The clock is the module's. A caller can pass a reading only through press_at."""
    ks = killswitch()
    with pytest.raises(TypeError):
        ks.press(100.0)  # type: ignore[call-arg]


def test_press_reads_the_monotonic_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    ticks = iter([100.0, 100.4, 200.0, 200.1])
    monkeypatch.setattr("drishti.killswitch.time.monotonic", lambda: next(ticks))
    ks = killswitch()
    assert ks.press() is False
    assert ks.press() is True, "two presses 0.4 s apart, timed by the module"

    later = killswitch()
    assert later.press() is False
    assert later.press() is True, "and the same rule holds a hundred seconds later"


def test_a_window_that_would_leave_the_stop_key_dead_is_refused() -> None:
    """Zero, a negative number and NaN all make the stop key impossible to trigger.

    The old module accepted all three silently, so a bad configuration turned the
    stop key off and nothing said so.
    """
    for bad in (0.0, -1.0, float("nan")):
        with pytest.raises(ValueError):
            killswitch(window_s=bad)


def test_the_stop_rule_cannot_be_changed_from_outside() -> None:
    """Reason and window are read-only, so a holder cannot widen the window or
    rewrite the reason a session reports."""
    ks = killswitch()
    ks.trigger("stopped by a person")
    with pytest.raises(AttributeError):
        ks.reason = "something else"  # type: ignore[misc]
    with pytest.raises(AttributeError):
        ks.window_s = 60.0  # type: ignore[misc]
    assert ks.reason == "stopped by a person"
    assert ks.window_s == 1.0
