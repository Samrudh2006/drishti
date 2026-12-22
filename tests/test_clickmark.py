"""The mark on screen: where it goes, and how it leaves.

The picture and the coordinates are tested in their own files. What is pinned here
is the join: a mark placed at the click's own point, nothing drawn when the point
cannot be found, and a fade that ends by taking the window down.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.clickmark import ClickMarker
from drishti.engine.types import DisplayGeometry
from drishti.pill import point as mark_module

PRIMARY = DisplayGeometry(1, 0.0, 0.0, 1920.0, 1080.0, 1.0)
LEFT = DisplayGeometry(2, -1280.0, 0.0, 1280.0, 720.0, 1.0)


class Recorder:
    def __init__(self) -> None:
        self.shown: list[tuple[tuple[int, int], tuple[int, int]]] = []
        self.hidden = 0

    def show(self, image: Any, x: int, y: int) -> None:
        self.shown.append((image.size, (x, y)))

    def hide(self) -> None:
        self.hidden += 1


def marker(recorder: Recorder, clock: Any, displays: Any = (PRIMARY,)) -> ClickMarker:
    return ClickMarker(show=recorder.show, hide=recorder.hide, displays=lambda: displays, clock=clock)


def test_the_mark_is_placed_so_its_tip_sits_on_the_click_point() -> None:
    """The window's corner is the aim point minus the tip, which is the whole join."""
    rec = Recorder()
    now = [0.0]
    m = marker(rec, lambda: now[0])
    aim = {"x": 300, "y": 200, "display": 1}
    assert m.flash(aim) is True
    size, (x, y) = rec.shown[0]
    tip = mark_module.click_mark(1.0).tip
    assert (x + tip[0], y + tip[1]) == (300, 200)


def test_a_monitor_to_the_left_places_the_mark_in_negative_screen_space() -> None:
    rec = Recorder()
    m = marker(rec, lambda: 0.0, displays=(PRIMARY, LEFT))
    assert m.flash({"x": 10, "y": 10, "display": 2}) is True
    size, (x, y) = rec.shown[0]
    tip = mark_module.click_mark(1.0).tip
    assert (x + tip[0], y + tip[1]) == (-1270, 10)


def test_the_scale_comes_from_the_monitor_the_point_is_on() -> None:
    rec = Recorder()
    m = ClickMarker(
        show=rec.show, hide=rec.hide, displays=lambda: (PRIMARY,), scale_for=lambda display: 2.0
    )
    m.flash({"x": 100, "y": 100, "display": 1})
    size, _ = rec.shown[0]
    assert size == mark_module.click_mark(2.0).image.size


def test_nothing_is_drawn_when_the_point_cannot_be_placed() -> None:
    """A mark in the wrong place is worse than no mark: it would lie about the click."""
    rec = Recorder()
    m = marker(rec, lambda: 0.0, displays=(PRIMARY, LEFT))
    assert m.flash(None) is False
    assert m.flash({"x": 5000, "y": 10, "display": 1}) is False
    # An unknown monitor among several is not guessed: it could be either one.
    assert m.flash({"x": 10, "y": 10, "display": 9}) is False
    assert rec.shown == []
    assert m.drew == 0


def test_one_monitor_answers_whatever_the_number_says() -> None:
    """With a single screen the number cannot mean anything else, so the mark shows."""
    rec = Recorder()
    m = marker(rec, lambda: 0.0)
    assert m.flash({"x": 10, "y": 10, "display": 9}) is True


def test_the_fade_repaints_and_then_takes_the_window_down() -> None:
    rec = Recorder()
    now = [0.0]
    m = marker(rec, lambda: now[0])
    m.flash({"x": 300, "y": 200, "display": 1})
    assert len(rec.shown) == 1
    now[0] = 0.1  # still inside the hold: no repaint, still up
    m.tick()
    assert len(rec.shown) == 1 and rec.hidden == 0
    now[0] = (mark_module.CLICK_HOLD_MS + mark_module.CLICK_FADE_MS / 2) / 1000.0
    m.tick()
    assert len(rec.shown) == 2 and rec.hidden == 0  # one repaint at half opacity
    now[0] = (mark_module.CLICK_HOLD_MS + mark_module.CLICK_FADE_MS + 50) / 1000.0
    m.tick()
    assert rec.hidden == 1
    assert m.visible is False


def test_a_tick_with_nothing_shown_does_nothing() -> None:
    rec = Recorder()
    m = marker(rec, lambda: 0.0)
    m.tick()
    assert rec.shown == [] and rec.hidden == 0


@pytest.mark.parametrize("verb", ["click", "double", "drag"])
def test_the_sink_shows_the_mark_before_a_pointer_command(verb: str) -> None:
    """The mark is drawn from the same aim dict the click is posted with."""
    import asyncio

    from tests.test_sink_ours import FakeSession, cmd, frame
    from drishti.engine.sink import ClientSink

    class Watcher:
        def __init__(self) -> None:
            self.aims: list[Any] = []

        def flash(self, aim: Any) -> bool:
            self.aims.append(aim)
            return True

    watcher = Watcher()
    sink = ClientSink(FakeSession(), marker=watcher)
    asyncio.run(sink.execute(cmd(verb, f"{verb} 100 60", x=100, y=60), frame()))
    assert watcher.aims == [{"x": 100, "y": 60, "display": 0}]


def test_a_say_draws_no_mark() -> None:
    import asyncio

    from tests.test_sink_ours import FakeSession, cmd, frame
    from drishti.engine.sink import ClientSink

    class Watcher:
        def __init__(self) -> None:
            self.aims: list[Any] = []

        def flash(self, aim: Any) -> bool:
            self.aims.append(aim)
            return True

    watcher = Watcher()
    sink = ClientSink(FakeSession(), marker=watcher)
    asyncio.run(sink.execute(cmd("say", "say hello", text="hello"), frame()))
    assert watcher.aims == []


def test_the_product_marker_is_none_off_windows_rather_than_broken() -> None:
    """A machine with no layered windows has no mark, and that is not an error."""
    import sys

    from drishti.clickmark import mark_window

    if sys.platform != "win32":
        assert mark_window() is None



def test_a_mark_window_registers_its_own_class_with_its_own_procedure() -> None:
    """The class has to carry this window's procedure, and go when the window goes.

    Two defects lived here. The class was built from a throwaway PillWindow whose
    `_wndproc` is None, so it was registered with a null window procedure; and the name was
    the fixed string "DrishtiClickMark", so a second mark inherited the first mark's
    registration after the first one's procedure had been freed with it.
    """
    from drishti.clickmark import MarkWindow
    from drishti.pill import win as pill_win
    from tests.test_pill import FakeGdi32, FakeUser32, fake_loader

    user32, gdi32 = FakeUser32(), FakeGdi32()
    first = MarkWindow(fake_loader(user32, gdi32))
    assert first.open(32, 32) is True

    registered = user32.registered_classes[-1]
    assert registered.lpfnWndProc, "the class was registered with a null window procedure"
    assert registered.lpszClassName == first._class
    assert first._class in pill_win._LIVE_PROCS

    first.close()

    assert user32.unregistered_classes == [first._class]
    assert first._class not in pill_win._LIVE_PROCS

    second = MarkWindow(fake_loader(user32, gdi32))
    assert second.open(32, 32) is True
    assert second._class != first._class, "a second mark reused the first mark's class"
