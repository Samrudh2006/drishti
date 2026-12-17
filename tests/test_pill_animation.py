"""The mark moves while the agent works, and is still when it does not.

Two rules, and both are tested here rather than intended: motion follows the
state (the frame clock stops the moment the model says the mark does not animate),
and an action is visible as an action (the catchlight lifts and settles once per
action, and two actions inside one frame give two pulses rather than one).
"""

from __future__ import annotations

import random
import threading
import time
from typing import Any

from drishti.pill.mark import MarkState, pulse_lift, pulse_progress
from drishti.pill.model import PillModel
from drishti.pill.theme import PillTheme


def test_idle_does_not_animate() -> None:
    model = PillModel()
    model.hold()
    assert model.mark().animates() is False
    assert pulse_progress(model.mark(), PillTheme()) is None


def test_the_thinking_state_is_a_still_picture_of_his_own_mark() -> None:
    """The panel draws his seven drawings, so a working run is a still picture.

    The model still knows which phase it is in, and mark.py still describes the
    motion that phase used to have; the panel no longer draws that motion, because
    the mark in the panel is his artwork. Two frames a third of a second apart are
    the same pixels, and that is the truth the clock has to follow.
    """
    from drishti.pill.draw import render

    model = PillModel()
    model.heard("open Notepad")
    now = time.monotonic()
    first = render(model, PillTheme(), at=now)
    later = render(model, PillTheme(), at=now + 0.4)
    assert model.mark(now).animates() is True
    assert first.tobytes() == later.tobytes(), "his marks are still pictures"


def test_two_actions_inside_one_frame_both_pulse() -> None:
    """The second action is not swallowed by the first."""
    theme = PillTheme()
    model = PillModel()
    model.plan(["open Notepad"])
    model.pulse(at=100.0)
    model.pulse(at=100.01)
    first = pulse_progress(model.mark(t=100.05), theme)
    second = pulse_progress(model.mark(t=100.30), theme)
    assert first is not None and 0.0 < first < 0.3, first
    assert second is not None and 0.3 < second < 0.5, second


def test_a_burst_is_bounded_to_four_pulses() -> None:
    model = PillModel()
    model.plan(["a", "b", "c"])
    for index in range(20):
        model.pulse(at=200.0 + index * 0.01)
    assert len(model.pulses) == 4


def test_the_pulse_is_a_press_and_not_a_glow() -> None:
    """Quick up, slower settle: the lift peaks early and comes down over longer."""
    theme = PillTheme()
    assert pulse_lift(None, theme) == 0.0
    peak = pulse_lift(theme.pulse_rise, theme)
    assert peak > 0.99
    early = pulse_lift(theme.pulse_rise / 2, theme)
    late = pulse_lift(theme.pulse_rise + (1 - theme.pulse_rise) / 2, theme)
    assert early > late, (early, late)
    assert pulse_lift(0.999, theme) < 0.05


def test_the_catchlight_changes_size_with_the_pulse() -> None:
    from drishti.pill.mark import eye

    theme = PillTheme()
    box = (0.0, 0.0, 96.0, 96.0)
    calm = eye(box, MarkState(phase="acting"), theme)
    lit = eye(box, MarkState(phase="acting", pulses=(100.0,), now=100.0 + theme.pulse_rise * theme.pulse_seconds), theme)
    assert lit.glint[2] > calm.glint[2], (calm.glint, lit.glint)


class Recorder:
    """A window that counts paints instead of painting."""

    def __init__(self) -> None:
        self.paints = 0
        self.lock = threading.Lock()

    def show(self, image: Any) -> None:
        with self.lock:
            self.paints += 1

    def count(self) -> int:
        with self.lock:
            return self.paints


def _count(recorder: object) -> int:
    return recorder.count()  # type: ignore[attr-defined]


def _wait_for_paints(recorder: object, more_than: int, timeout: float = 4.0) -> int:
    """Wait until the clock has painted past `more_than`, without assuming a fast host.

    The clock runs on its own thread, so how many frames a fixed sleep holds
    depends on how busy the machine is: under four parallel workers this assertion
    failed while the clock was working perfectly. Waiting for the paint keeps the
    test honest on a slow host, and a clock that never paints still fails, at the
    deadline rather than at a stopwatch.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        count = recorder.count()  # type: ignore[attr-defined]
        if count > more_than:
            return count
        time.sleep(0.01)
    return recorder.count()  # type: ignore[attr-defined]


def _settled(recorder: object, quiet: float = 0.25, timeout: float = 3.0) -> int:
    """The paint count once nothing has painted for `quiet` seconds."""
    deadline = time.monotonic() + timeout
    last = recorder.count()  # type: ignore[attr-defined]
    since = time.monotonic()
    while time.monotonic() < deadline:
        time.sleep(0.02)
        now = recorder.count()  # type: ignore[attr-defined]
        if now != last:
            last, since = now, time.monotonic()
        elif time.monotonic() - since >= quiet:
            return last
    return last


def test_the_clock_paints_only_while_a_tasks_own_clock_is_running() -> None:
    """His marks are still pictures, so the only thing that repaints is a task's timer.

    A working state with no task draws the same picture forever; painting it again
    would be motion where there is none. A task's elapsed time and the countdown to
    the next step change once a second, and those are what the clock is for.
    """
    from drishti.indicator import IndicatorState, PillIndicator

    pill = PillIndicator()
    pill._window = Recorder()
    pill._theme = PillTheme()
    pill.FRAME_SECONDS = 0.02

    pill.show(IndicatorState(state="thinking", detail="open Notepad"))
    painted = pill._window.count()
    assert painted == 1, f"the state was painted {painted} times, not once"
    still = _settled(pill._window)
    time.sleep(0.25)
    print(f"a still picture: {still} paints, then {pill._window.count()} after a quarter second")
    assert pill._window.count() == still, "the clock painted a still picture"

    plan = PillModel().heard("open Notepad").plan(["open Notepad", "type the notes"])
    pill._model = plan
    pill._start_clock()
    before = pill._window.count()
    running = _wait_for_paints(pill._window, before + 2)
    print(f"a running task: {before} paints, {running} once its timer moved")
    assert running > before + 2, "the clock did not paint a running task's timer"

    pill._model = PillModel()
    stopped = _settled(pill._window)
    time.sleep(0.25)
    print(f"after the task ended: {stopped} paints, then {pill._window.count()} after a quarter second")
    assert pill._window.count() == stopped, "the clock kept painting after the task ended"
    pill._stop_clock()


def test_an_action_starts_a_pulse_on_the_indicator() -> None:
    from drishti.indicator import IndicatorState, PillIndicator

    pill = PillIndicator()
    pill._window = Recorder()
    pill._theme = PillTheme()
    pill.show(IndicatorState(state="acting", detail="click #3"))
    assert len(pill._pulses) == 1
    pill.show(IndicatorState(state="acting", detail="click #3"))
    assert len(pill._pulses) == 2, "a second action was deduplicated away"
    pill.show(IndicatorState(state="idle"))
    assert pill._model.mark().animates() is False
    pill._stop_clock()


def test_the_premultiplied_buffer_is_premultiplied_and_matches_the_loop() -> None:
    """The C path replaced a Python loop; it has to agree with it."""
    from PIL import Image

    from drishti.pill.win import to_premultiplied_bgra

    def reference(image: Any) -> bytes:
        rgba = image.convert("RGBA")
        source = rgba.tobytes()
        out = bytearray(len(source))
        for i in range(0, len(source), 4):
            r, g, b, a = source[i], source[i + 1], source[i + 2], source[i + 3]
            factor = a / 255.0
            out[i] = int(b * factor)
            out[i + 1] = int(g * factor)
            out[i + 2] = int(r * factor)
            out[i + 3] = a
        return bytes(out)

    random.seed(7)
    image = Image.new("RGBA", (32, 32))
    image.putdata(
        [
            (random.randrange(256), random.randrange(256), random.randrange(256), random.randrange(256))
            for _ in range(32 * 32)
        ]
    )
    got = to_premultiplied_bgra(image)
    want = reference(image)
    worst = max(abs(got[i] - want[i]) for i in range(len(want)) if i % 4 != 3)
    assert worst <= 1, worst
    for i in range(0, len(got), 4):
        b, g, r, a = got[i], got[i + 1], got[i + 2], got[i + 3]
        assert max(b, g, r) <= a, (b, g, r, a)


def test_every_frame_of_a_pulse_is_a_different_picture() -> None:
    """A hard-edged disc rounded to whole pixels, so three of five frames matched.

    A person watching that sees a light turning on rather than lifting. The
    catchlight is drawn with per-pixel coverage now, so every frame of the pulse is
    a different picture even where the radius rounds to the same whole number.
    """
    from drishti.pill.draw import render_mark

    theme = PillTheme()
    model = PillModel()
    model.plan(["click 640 360"])
    now = time.monotonic()
    model.pulse(at=now)
    frames = [render_mark(model.mark(now + index * 0.03), theme, size=160) for index in range(7)]
    distinct = {frame.tobytes() for frame in frames}
    assert len(distinct) == len(frames), f"{len(distinct)} distinct frames of {len(frames)}"


def test_the_resting_mark_is_a_crisp_shape() -> None:
    """Only the catchlight is soft; the lens and its rim stay hard-edged."""
    from drishti.pill.draw import render_mark

    theme = PillTheme()
    image = render_mark(MarkState(phase="idle"), theme, size=160)
    pixels = image.load()
    edge = 0
    for y in range(image.size[1]):
        for x in range(image.size[0]):
            alpha = pixels[x, y][3]
            if 8 < alpha < 247:
                edge += 1
    assert edge < image.size[0] * image.size[1] * 0.03, edge


def test_the_download_is_a_state_and_its_mark_moves() -> None:
    """A person who is not listening still sees that the wait is a download."""
    from drishti.indicator import Indicator, IndicatorState, PillIndicator
    from drishti.pill.draw import render

    model = PillModel().downloading("Telugu")
    assert model.phase == "fetch"
    assert "Downloading Telugu" in model.transcript
    # The headline is what a person reads: a fetch state that falls through to the
    # error text says "Something went wrong" while it is working.
    assert model.headline() == "Downloading Telugu, 186 MB", model.headline()
    assert model.mark().animates() is True, "the fetch state must move: something is working"

    frame = render(model, PillTheme(), at=time.monotonic())
    assert frame.getbbox() is not None, "the download state drew nothing"

    # The engine event reaches the state, and the pill paints it.
    seen: list[IndicatorState] = []
    indicator = Indicator(on_change=seen.append)
    indicator.feed("model.downloading", text="Telugu")
    assert seen and seen[-1].state == "downloading"
    assert "Telugu" in seen[-1].label

    pill = PillIndicator()
    pill._window = Recorder()
    pill._theme = PillTheme()
    pill.show(IndicatorState(state="downloading", detail="Telugu"))
    assert pill._model.phase == "fetch"
    pill._stop_clock()
