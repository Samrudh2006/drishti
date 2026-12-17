"""What the input monitor counts, and what it refuses to count.

The monitor is the only thing standing between a person and a run that will not
stop, so the two rules that matter are asserted here: our own injected events are
not the user, and the stop is two Escapes inside the window and never twice.
"""

from __future__ import annotations

from drishti.act.interrupt import ESC_KEYCODE, UserInputMonitor
from drishti.killswitch import KillSwitch


def monitor():
    kill = KillSwitch(window_s=1.0)
    seen: list[str] = []
    mon = UserInputMonitor(kill, on_user_input=lambda kind, key: seen.append(kind), on_kill=lambda: seen.append("kill"))
    return mon, kill, seen


def test_our_own_injected_events_are_not_the_user() -> None:
    mon, kill, seen = monitor()
    mon.handle("key_down", ESC_KEYCODE, tagged=True, now=100.0)
    assert mon.user_events == 0
    assert mon.last_user_input is None
    assert not kill.stopped
    assert seen == []


def test_one_key_from_the_user_is_counted_and_reaches_the_callback() -> None:
    mon, kill, seen = monitor()
    mon.handle("key_down", 65, tagged=False, now=100.0)
    assert (mon.user_events, mon.last_user_input) == (1, 100.0)
    assert seen == ["key_down"]
    assert not kill.stopped


def test_two_escapes_inside_the_window_stop_the_run_once() -> None:
    mon, kill, seen = monitor()
    mon.handle("key_down", ESC_KEYCODE, tagged=False, now=100.0)
    mon.handle("key_down", ESC_KEYCODE, tagged=False, now=100.4)
    assert kill.stopped
    assert seen.count("kill") == 1
    mon.handle("key_down", ESC_KEYCODE, tagged=False, now=100.6)
    assert seen.count("kill") == 1


def test_two_escapes_apart_are_two_ordinary_keys() -> None:
    mon, kill, seen = monitor()
    mon.handle("key_down", ESC_KEYCODE, tagged=False, now=100.0)
    mon.handle("key_down", ESC_KEYCODE, tagged=False, now=105.0)
    assert not kill.stopped
    assert "kill" not in seen
    assert mon.user_events == 2


def test_idle_time_is_unknown_until_something_is_seen() -> None:
    mon, _kill, _seen = monitor()
    assert mon.idle_for() == float("inf")
    mon.handle("move", None, tagged=False)
    assert mon.idle_for() < 5.0
