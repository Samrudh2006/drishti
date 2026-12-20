"""The border that says the agent is driving, and the beat before it acts.

What these hold down: the border is up before the first input line and down after
the last one, the wait happens before the input rather than after it, a line that
posts nothing never shows the border, and a timer left over from an earlier
action cannot switch off a later one's border.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Callable

import pytest

from drishti import driving
from drishti.client.dispatch import Dispatcher


class Recorder:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        self.log.append(f"acted:{cmd['line']}")
        return {"via": "recorder", "did": f"ran {cmd['line']}"}


class FakeTimer:
    """A scheduler a test drives by hand: nothing fires until it is told to."""

    def __init__(self) -> None:
        self.pending: list[tuple[float, Callable[[], None]]] = []

    def __call__(self, seconds: float, done: Callable[[], None]) -> None:
        self.pending.append((seconds, done))

    def fire(self, index: int = -1) -> None:
        _seconds, done = self.pending[index]
        done()


def lamp(hold_s: float = 1.5) -> tuple[driving.DrivingLamp, list[str], FakeTimer]:
    log: list[str] = []
    timer = FakeTimer()
    made = driving.DrivingLamp(
        lambda words: log.append(f"show:{words}"), lambda: log.append("hide"), hold_s=hold_s, schedule=timer
    )
    return made, log, timer


def test_the_border_comes_up_on_the_first_action_and_goes_after_the_hold():
    made, log, timer = lamp()
    assert made.on is False
    made.act("Drishti is driving: about to click")
    assert made.on is True
    assert log == ["show:Drishti is driving: about to click"]
    assert timer.pending[0][0] == 1.5, "the border has to stay long enough to be seen leaving"

    timer.fire()
    assert made.on is False
    assert log[-1] == "hide"


def test_a_second_action_keeps_the_border_up_and_resets_the_hold():
    made, log, timer = lamp()
    made.act("first")
    made.act("second")
    assert made.on is True and made.shown == 1, "the border is shown once, not once per action"
    assert log == ["show:first", "show:second"], "the words follow the action"

    timer.fire(0)  # the first action's timer
    assert made.on is True, "an earlier action's timer must not switch off a later action's border"
    timer.fire(1)
    assert made.on is False


def test_a_line_that_posts_nothing_has_no_beat():
    assert driving.beat_for("say", "silent") is None
    assert driving.beat_for("inspect", "draw") is None
    assert driving.beat_for("wait", "wait") is None
    beat = driving.beat_for("click", "input")
    assert beat is not None and beat.seconds == pytest.approx(0.35)
    assert "click" in beat.words and driving.DRIVING_WORDS in beat.words
    assert driving.beat_for("click", "input", ms=0) is None, "a box that asks for no beat gets none"


def test_the_frame_is_four_edges_and_the_middle_is_left_alone():
    rects = driving.border_rects(1920, 1080, 10)
    assert len(rects) == 4
    for x1, y1, x2, y2 in rects:
        assert 0 <= x1 < x2 <= 1920 and 0 <= y1 < y2 <= 1080
    middle = (1920 // 2, 1080 // 2)
    assert not any(x1 <= middle[0] <= x2 and y1 <= middle[1] <= y2 for x1, y1, x2, y2 in rects)
    assert driving.border_rects(1920, 1080, 0) == []
    assert driving.border_rects(8, 8, 10) == [(0, 0, 8, 8)], "a screen thinner than two borders is one band"


def test_the_wait_happens_before_the_input_not_after_it():
    log: list[str] = []
    made, lamp_log, _timer = lamp()
    # The beat is 300 ms and the threshold is 250, not 92% of the beat. A Windows
    # runner's timer granularity is about 15.6 ms, so a 60 ms beat can finish at 47 ms
    # and a threshold close to the beat measures the clock rather than the product. The
    # margin here is more than three ticks, and the ordering assertions are what this
    # test is actually about.
    dispatcher = Dispatcher(actor=Recorder(log), mode="drive", driving=made, beat_ms=300)
    started = time.monotonic()
    outcome = asyncio.run(dispatcher.run({"cmd_id": "1", "line": "click 10 20", "mode": "drive"}))
    elapsed = time.monotonic() - started

    assert outcome.ok
    assert lamp_log and lamp_log[0].startswith("show:"), "the border is up for the whole wait"
    assert log == ["acted:click 10 20"]
    assert elapsed >= 0.25, f"the input waited for the beat ({elapsed:.3f}s of 0.300s)"


def test_a_silent_line_never_shows_the_border():
    log: list[str] = []
    made, lamp_log, _timer = lamp()
    dispatcher = Dispatcher(actor=Recorder(log), mode="drive", driving=made, beat_ms=60)
    asyncio.run(dispatcher.run({"cmd_id": "1", "line": 'say "hello"', "mode": "drive"}))
    assert lamp_log == []
    assert made.on is False


def test_no_beat_is_posted_when_the_box_asks_for_none():
    log: list[str] = []
    made, lamp_log, _timer = lamp()
    dispatcher = Dispatcher(actor=Recorder(log), mode="drive", driving=made, beat_ms=0)
    started = time.monotonic()
    asyncio.run(dispatcher.run({"cmd_id": "1", "line": "click 10 20", "mode": "drive"}))
    assert time.monotonic() - started < 0.2
    assert lamp_log == [], "no beat means no border either: there is nothing to look at"


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_the_border_is_not_offered_without_a_display(monkeypatch, platform):
    import sys
    from types import SimpleNamespace

    from drishti.pill import win

    monkeypatch.setattr(driving, "sys", SimpleNamespace(platform=platform))
    # Make the toolkit available so the test proves the display check, not an
    # unrelated missing dependency. Windows does not use Unix DISPLAY variables.
    monkeypatch.setitem(sys.modules, "tkinter", SimpleNamespace())
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(win, "has_input_desktop", lambda: False)
    assert driving.DriveBorder().available() is False
    assert driving.open_border() is None


def test_a_client_with_no_actor_never_opens_a_border(monkeypatch):
    """The border says an agent is about to post input. A client with no actor is not.

    The constructor opened the border before it looked at whether it had anything to
    drive with, and then reached for `.driving` on whatever dispatcher it was handed.
    On a box with a display that is a window nobody asked for; on a box without one it
    only looked harmless because open_border() returned None.
    """
    from drishti import driving as drive_module
    from drishti.client.app import Client

    opened: list[str] = []

    class Border:
        def show(self, words: str) -> None:
            pass

        def hide(self) -> None:
            pass

        def close(self) -> None:
            pass

    def make() -> Border:
        opened.append("border")
        return Border()

    monkeypatch.setattr(drive_module, "open_border", make)
    client = Client("ws://127.0.0.1:9/v1/session", dispatcher=object(), platform="linux")  # type: ignore[arg-type]

    assert opened == [], "no actor, nothing to drive: no border"
    assert client.lamp is None


def test_the_shipped_client_gives_its_border_to_the_dispatcher_it_was_handed(monkeypatch):
    """Every real entry point passes its own dispatcher, so attaching only to a
    built one would mean the border never appears in the shipped client."""
    from drishti import driving as drive_module
    from drishti.client.app import Client

    class Border:
        def __init__(self) -> None:
            self.shown: list[str] = []

        def show(self, words: str) -> None:
            self.shown.append(words)

        def hide(self) -> None:
            pass

        def close(self) -> None:
            pass

    border = Border()
    monkeypatch.setattr(drive_module, "open_border", lambda: border)
    dispatcher = Dispatcher(actor=Recorder([]), mode="drive", beat_ms=20)
    client = Client("ws://127.0.0.1:9/v1/session", dispatcher=dispatcher, platform="linux")

    assert client.lamp is not None, "the lamp was built"
    assert dispatcher.driving is client.lamp, "the dispatcher the client was handed drives the border"
    asyncio.run(dispatcher.run({"cmd_id": "1", "line": "click 10 20", "mode": "drive"}))
    assert border.shown and border.shown[0].startswith(driving.DRIVING_WORDS)


def test_real_hold_replaces_its_timer_and_hides_on_the_dispatchers_loop():
    log: list[str] = []

    async def run() -> None:
        made = driving.DrivingLamp(log.append, lambda: log.append("hide"), hold_s=0)
        made.act("first")
        first = made._pending
        assert first is not None and not first.cancelled()
        made.act("second")
        second = made._pending
        assert second is not None and first is not second and first.cancelled()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert not made.on and made._pending is None
        assert log == ["first", "second", "hide"]
        made.act("third")
        last = made._pending
        made.off()
        assert last is not None and last.cancelled()
        assert log[-2:] == ["third", "hide"]

    asyncio.run(run())


def test_a_border_that_cannot_be_clicked_through_is_not_opened(monkeypatch):
    """A border nobody can punch out eats the clicks the task is made of.

    Measured on Linux in a real driving session: the pointer reached the Save button
    at (375,367), the press landed on the border's own window (named "tk" in the X
    tree), and the application never received it - so every element press and every
    coordinate click reported "sent" while nothing on screen was touched. Windows
    punches the window out in client/overlay.py; nothing does that here, so the
    border is not offered at all.
    """
    assert driving.border_can_be_click_through("win32") is True
    assert driving.border_can_be_click_through("linux") is False
    assert driving.border_can_be_click_through("darwin") is False

    monkeypatch.setattr(driving.DriveBorder, "available", lambda self: True)
    monkeypatch.setattr(driving.sys, "platform", "linux")
    # The guard runs before tkinter is imported, so this needs no display: on a
    # platform that cannot punch the window out the border is refused outright.
    assert driving.DriveBorder().open() is False, "a border that would swallow the clicks was opened"
    assert driving.open_border() is None
