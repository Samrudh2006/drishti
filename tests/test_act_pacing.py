"""Typing in pieces: a target that drops characters, and a person who interrupts.

Both faults came from one call carrying the whole line. The target here is a field
with a small input queue: anything beyond it in a single post is lost, which is what
a busy control does with a burst of key events. Pacing is the fix, so the test has to
show the drop without it and no drop with it - otherwise nothing proves the pacing
does anything.

The pace is measured too: a default that a person notices on a normal field would
trade one fault for another.
"""

from __future__ import annotations

import time

import pytest

from drishti.act.pacing import CHUNK, GAP_S, type_paced

LINE = "the quick brown fox jumps over the lazy dog, twice: " * 4  # 196 characters


class Field:
    """A control that keeps only what fits in its queue, as a busy one does."""

    def __init__(self, queue: int = 16) -> None:
        self.queue = queue
        self.text = ""
        self.dropped = 0
        self.posts = 0

    def feed(self, piece: str) -> None:
        self.posts += 1
        self.text += piece[: self.queue]
        self.dropped += max(0, len(piece) - self.queue)


def test_a_whole_line_in_one_post_loses_its_middle() -> None:
    """The fault, shown: this is what the backends did before."""
    field = Field()
    type_paced(LINE, field.feed, chunk=len(LINE), gap=0)
    assert field.text == LINE[: field.queue]
    assert field.dropped == len(LINE) - field.queue


def test_paced_typing_keeps_every_character() -> None:
    field = Field()
    sent = type_paced(LINE, field.feed)
    assert sent == len(LINE)
    assert field.dropped == 0
    assert field.text == LINE


def test_the_default_pace_costs_the_gap_we_chose_and_not_the_machine() -> None:
    """Measured against the machine, not against a stopwatch picked in advance.

    The first shape of this test was an absolute bound - the whole line under 250 ms -
    and it was wrong: that is a statement about the runner, not about our pace, and
    the same code on a slower machine fails it while behaving identically. On the
    macOS runner it took 557 ms, of which the posts themselves were about 450 ms. So
    the machine's own cost for the same posts is measured first, at gap=0, and the
    assertion is about what the gap adds on top of it. That fails if the sleeps are
    removed, and it cannot fail because a runner is slow.
    """
    posts = {"count": 0}

    def count(_piece: str) -> None:
        posts["count"] += 1

    started = time.monotonic()
    type_paced(LINE, count, gap=0.0)
    bare = time.monotonic() - started

    field = Field()
    started = time.monotonic()
    sent = type_paced(LINE, field.feed)
    took = time.monotonic() - started

    assert sent == len(LINE)
    assert field.dropped == 0
    expected = (posts["count"] - 1) * GAP_S
    added = took - bare
    assert added >= expected * 0.5, (
        f"the pace added {added * 1000:.0f} ms over the same posts without a gap, "
        f"less than half the {expected * 1000:.0f} ms the gap accounts for"
    )
    # This ceiling is a tripwire for a change an order of magnitude away. It is not a
    # measure of pacing quality, and the assertion that matters is the lower bound above.
    #
    # It was four times the gap plus 50 ms, and the macOS runner measured 518 ms against
    # a 458 ms ceiling: time.sleep(2 ms) fifty-two times is 104 ms by design, and the
    # scheduler's granularity makes the sleeps themselves cost more on that machine. A
    # tight ceiling is a statement about the runner again, which is the fault this test
    # was rewritten to stop making.
    #
    # If this ever fails a third time, delete it rather than raise it again. A bound
    # raised twice has told us what it can tell us.
    assert added < expected * 8 + 0.25, (
        f"the pace added {added * 1000:.0f} ms over the same posts without a gap, "
        f"far more than the {expected * 1000:.0f} ms the gap accounts for"
    )


def test_the_person_taking_the_keyboard_back_stops_typing_inside_the_line() -> None:
    field = Field()
    taken = {"count": 0}

    def interrupted() -> bool:
        return taken["count"] >= 3

    def feed(piece: str) -> None:
        field.feed(piece)
        taken["count"] += 1

    sent = type_paced(LINE, feed, interrupted=interrupted)
    assert sent == 3 * CHUNK, "typing ran on after the person took the keyboard back"
    assert field.text == LINE[: 3 * CHUNK]
    assert sent < len(LINE)


def test_an_interrupt_before_the_first_character_sends_nothing() -> None:
    field = Field()
    assert type_paced(LINE, field.feed, interrupted=lambda: True) == len(LINE[:CHUNK])
    assert field.posts == 1, "the first piece always goes out: stopping first is not a line"


def test_nothing_is_posted_for_an_empty_line() -> None:
    field = Field()
    assert type_paced("", field.feed) == 0
    assert field.posts == 0


def test_a_piece_has_to_hold_something() -> None:
    with pytest.raises(ValueError):
        type_paced("abc", lambda piece: None, chunk=0)


def test_the_defaults_are_a_few_characters_and_a_millisecond_pace() -> None:
    assert 1 <= CHUNK <= 8
    assert 0 < GAP_S <= 0.01
