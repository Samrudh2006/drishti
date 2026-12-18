"""A screen whose pixels have stopped can still be filling its controls in.

The settle wait watched frames alone, so a window that holds its pixels still while its
tree arrives - a list filling, a dialog building itself, a page hydrating - passed for a
settled screen and the model was shown half of it. The wait now takes a second reader
and calls the screen settled only when both agree.
"""

from __future__ import annotations

from drishti.engine.gate import Frame
from drishti.engine.loop import EngineLoop, Outcome
from drishti.engine.settle import CAP, STABLE, settle, settled_after


class Clock:
    """A clock that only moves when someone sleeps."""

    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


def frame(rect: list[int] | None = None) -> Frame:
    return Frame(width=1000, height=800, meta={"windows": 3, "changed_rect": rect if rect is not None else []})


# -- the wait ------------------------------------------------------------------


def test_a_tree_that_is_still_arriving_is_not_a_settled_screen() -> None:
    clock = Clock()
    trees = iter(["one", "one two", "one two", "one two"])
    settled = settle(
        lambda: frame(),
        also=lambda: next(trees, "one two"),
        floor_ms=0,
        cap_ms=500,
        interval_ms=25,
        sleep=clock.sleep,
        now=clock.now,
    )
    assert settled.stable, "the wait gave up while the tree was still arriving"
    assert settled.also_reads >= 2, settled
    assert settled.reads > 2, "the wait stopped on the first pair of frames that agreed"


def test_a_tree_that_never_settles_ends_at_the_cap_and_says_which_one() -> None:
    clock = Clock()
    counter = iter(range(1000))
    settled = settle(
        lambda: frame(),
        also=lambda: f"tree {next(counter)}",
        floor_ms=0,
        cap_ms=200,
        interval_ms=25,
        sleep=clock.sleep,
        now=clock.now,
    )
    assert not settled.stable, settled
    assert settled.reason == CAP, settled.reason
    assert not settled.also_stable
    sentence = settled_after(settled)
    assert "controls were still filling in" in sentence, sentence


def test_no_second_reader_is_the_behaviour_it_had() -> None:
    clock = Clock()
    settled = settle(lambda: frame(), floor_ms=0, cap_ms=200, interval_ms=25, sleep=clock.sleep, now=clock.now)
    assert settled.stable and settled.reason == STABLE
    assert settled.also_reads == 0


def test_a_second_reader_that_says_nothing_does_not_block_the_wait() -> None:
    """A client with no element table has nothing to wait for, and silence is not disagreement."""
    clock = Clock()
    settled = settle(
        lambda: frame(),
        also=lambda: None,
        floor_ms=0,
        cap_ms=200,
        interval_ms=25,
        sleep=clock.sleep,
        now=clock.now,
    )
    assert settled.stable, "a tree nobody could read held the wait open"


# -- the loop ------------------------------------------------------------------


class Frames:
    def __init__(self, frames: list[Frame]) -> None:
        self.frames = frames
        self.index = 0

    def newest(self) -> Frame | None:
        if not self.frames:
            return None
        value = self.frames[min(self.index, len(self.frames) - 1)]
        self.index += 1
        return value


def test_the_loop_waits_for_the_tree_before_it_hands_a_screen_over() -> None:
    """The defect in one test: identical frames, a tree still arriving, and the run stops
    calling the screen settled until the tree agrees."""
    clock = Clock()
    counter = iter(range(1000))
    engine = EngineLoop(
        capture=Frames([frame()] * 40),
        decide=lambda *args, **kwargs: [],
        execute=lambda item: Outcome(True, verified=True),
        still_wait=0.2,
        tree=lambda: f"tree {next(counter)}",
    )
    # The same private wait the loop uses between a line and the next look.
    assert engine._wait_for_change(frame(), frame()) is None, "a half-arrived tree was handed over as settled"
    assert engine.last_settle is None, engine.last_settle
    del clock


def test_the_loop_hands_the_screen_over_when_the_tree_has_stopped_too() -> None:
    counter = iter(["a", "a", "a", "a", "a"])
    engine = EngineLoop(
        capture=Frames([frame([0, 0, 900, 700])] * 40),
        decide=lambda *args, **kwargs: [],
        execute=lambda item: Outcome(True, verified=True),
        still_wait=0.2,
        tree=lambda: next(counter, "a"),
    )
    assert engine._wait_for_change(frame(), frame([0, 0, 5, 5])) is not None
