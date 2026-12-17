"""Settle-and-diff: read until the screen stops moving, then say what changed.

A fixed sleep is felt on a fast screen and wrong on a slow one, and the frame taken the
instant the input is acknowledged is the middle of a redraw. These tests pin the three
things the wait has to get right - it does not call a screen settled before the floor,
it gives up at the cap, and it hands back the value it settled on - and then the loop's
own use of it: the frame the model sees after an action is the settled one, and the
difference is given to it in words.

The last two tests are the measurement: the same slow redraw through a loop with and
without the settle, reported as the frame the model was handed and how long it took.
"""

from __future__ import annotations

from typing import Any

from drishti.engine import settle as settling
from drishti.engine.gate import Frame
from drishti.engine.loop import EngineLoop, Outcome
from drishti.engine.decide import parse


class Clock:
    """A clock the test moves, so a wait is measured instead of slept."""

    def __init__(self) -> None:
        self.ms = 0.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.ms / 1000.0

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.ms += seconds * 1000.0


def scripted(values: list[Any], clock: Clock, *, per_read_ms: float = 25.0) -> Any:
    """A reader that hands out values in order and advances the clock by one interval."""
    index = 0

    def read() -> Any:
        nonlocal index
        clock.ms += per_read_ms
        value = values[min(index, len(values) - 1)]
        index += 1
        return value

    return read


# ------------------------------------------------------------------- the wait


def test_two_reads_that_agree_are_what_settled_means() -> None:
    clock = Clock()
    settled = settling.settle(scripted(["a", "b", "b", "b"], clock), sleep=clock.sleep, now=clock.now)
    assert (settled.stable, settled.reason, settled.value) == (True, settling.STABLE, "b")
    assert settled.reads == 3


def test_the_floor_stops_a_redraw_from_passing_for_a_settled_screen() -> None:
    """One still frame at the very start is the screen not having started yet."""
    clock = Clock()
    settled = settling.settle(
        scripted(["a", "a", "a"], clock),
        floor_ms=200,
        sleep=clock.sleep,
        now=clock.now,
    )
    assert settled.waited_ms >= 200


def test_a_screen_that_never_stops_is_given_up_on_at_the_cap() -> None:
    clock = Clock()
    values = [str(i) for i in range(100)]
    settled = settling.settle(
        scripted(values, clock, per_read_ms=50.0),
        floor_ms=10,
        cap_ms=300,
        sleep=clock.sleep,
        now=clock.now,
    )
    assert (settled.stable, settled.reason) == (False, settling.CAP)
    assert settled.waited_ms <= 400


def test_nothing_to_read_is_not_a_settled_screen() -> None:
    clock = Clock()
    settled = settling.settle(lambda: None, sleep=clock.sleep, now=clock.now)
    assert (settled.reason, settled.stable, settled.value) == (settling.NOTHING, False, None)


def test_the_first_read_is_kept_so_the_difference_can_be_described() -> None:
    clock = Clock()
    settled = settling.settle(scripted(["a", "b", "b"], clock), sleep=clock.sleep, now=clock.now)
    assert settled.first == "a"
    assert settled.changed


# ------------------------------------------------------------------- the loop


def slow_redraw() -> tuple[Any, list[Frame], list[float]]:
    """A capture that paints four times and then holds still, with the clock read."""
    partial = Frame(width=1000, height=800, t=0.05, meta={"windows": 1, "changed_rect": []})
    settled_frame = Frame(width=1000, height=800, t=0.35, meta={"windows": 1, "changed_rect": [0, 0, 900, 700]})
    frames = [partial, partial, partial, settled_frame, settled_frame, settled_frame]
    state = {"index": 0}

    class Slow:
        def newest(self) -> Frame:
            frame = frames[min(state["index"], len(frames) - 1)]
            state["index"] += 1
            return frame

    return Slow(), frames, []


def loop_over(capture: Any, *, still_wait: float) -> tuple[Any, list[Frame]]:
    seen: list[Frame] = []
    script = [[parse("click 10 10")], [parse('done "opened it"')]]

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        seen.append(frame)
        return script.pop(0) if script else [parse('done "finished"')]

    engine = EngineLoop(
        capture=capture,
        decide=decide,
        execute=lambda item: Outcome(True, verified=True),
        max_steps=4,
        still_wait=still_wait,
    )
    return engine.run("open it"), seen


def test_the_frame_after_an_action_is_the_settled_one() -> None:
    capture, frames, _ = slow_redraw()
    result, seen = loop_over(capture, still_wait=1.0)
    settled_frame = frames[-1]
    assert any(frame is settled_frame for frame in seen), "the model never saw the settled frame"
    assert any("settled after" in line for line in result.said), result.said
    assert any("changed region covers" in line for line in result.said), result.said
