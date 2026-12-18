"""The element list is kept for three seconds, and never handed back past that.

tiptour re-reads a window's elements after three seconds (`NativeElementDetector`,
`MAX_AGE_S` there and here); we walked the whole tree again on every turn, which is a
walk per turn paid for a window that had usually not moved. This is the cache and its
bound: a repeat read inside the bound reuses the list, a read past it walks the window
again, and an event still beats the clock in both directions.

The second half is the part that matters more than the speed. `ElementStore` is what a
line is checked against before it goes out, and a table older than the bound is not a
table to check anything against: `fresh_for_frame` returns nothing, so the session
reads the window again instead of reusing it.
"""

from __future__ import annotations

import time
from typing import Any

from drishti.elements import STALE_AFTER_S, ElementStore, parse_table
from drishti.structure.elements import Element
from drishti.structure.uia_watch import MAX_AGE_S, ElementCache


def element(name: str) -> Element:
    return Element(eid=name, role="button", name=name, rect=None, enabled=True, actions=frozenset(), value="", depth=0)


class Clock:
    """A clock a test moves, so three seconds cost nothing."""

    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class Reader:
    """A window that hands back a new list per read, and counts the walks."""

    def __init__(self) -> None:
        self.asked: list[Any] = []

    def read(self, root: Any = None) -> list[Element]:
        self.asked.append(root)
        return [element(f"b{len(self.asked)}")]


WINDOW = object()


def test_a_repeat_read_inside_the_bound_reuses_the_list() -> None:
    reader, clock = Reader(), Clock()
    cache = ElementCache(reader, clock=clock)
    cache.attach(WINDOW)
    first = cache.elements()
    clock.now += MAX_AGE_S - 0.1
    assert cache.elements() is first
    assert len(reader.asked) == 1, "a second walk inside the bound is the latency this exists to save"
    assert cache.hits == 1 and cache.last_was_reuse is True


def test_a_read_past_the_bound_walks_the_window_again() -> None:
    """The event that never arrives is the case the age covers: nothing fired here."""
    reader, clock = Reader(), Clock()
    cache = ElementCache(reader, clock=clock)
    cache.attach(WINDOW)
    assert [e.name for e in cache.elements()] == ["b1"]
    clock.now += MAX_AGE_S + 0.01
    assert cache.dirty is False, "no event arrived; the age is the only thing that changed"
    assert [e.name for e in cache.elements()] == ["b2"], "a list older than the bound was handed back"
    assert len(reader.asked) == 2
    assert cache.rebuilds == 2 and cache.last_was_reuse is False


def test_the_bound_is_three_seconds() -> None:
    assert MAX_AGE_S == 3.0
    assert STALE_AFTER_S == MAX_AGE_S, "the reader's cache and the check before a click are the same bound"


def test_an_event_inside_the_bound_still_rebuilds() -> None:
    reader, clock = Reader(), Clock()
    cache = ElementCache(reader, clock=clock)
    cache.attach(WINDOW)
    cache.elements()
    cache.invalidate()  # what a focus or structure event does
    assert [e.name for e in cache.elements()] == ["b2"]


def test_a_fresh_read_ignores_the_cache_and_the_bound() -> None:
    reader, clock = Reader(), Clock()
    cache = ElementCache(reader, clock=clock)
    cache.attach(WINDOW)
    cache.elements()
    assert [e.name for e in cache.elements_fresh()] == ["b2"], "a caller that needs a read now got the list it had"
    assert len(reader.asked) == 2


def test_a_new_window_is_read_even_when_the_last_list_is_young() -> None:
    reader, clock = Reader(), Clock()
    cache = ElementCache(reader, clock=clock)
    cache.attach(WINDOW)
    cache.elements()
    cache.attach(object())
    assert [e.name for e in cache.elements()] == ["b2"], "a list about another window was reused"


def test_a_failed_fresh_read_leaves_nothing_to_act_on() -> None:
    class Failing(Reader):
        def read(self, root: Any = None) -> list[Element]:
            self.asked.append(root)
            raise RuntimeError("the window stopped answering")

    cache = ElementCache(Failing(), clock=Clock())
    cache.attach(WINDOW)
    try:
        cache.elements_fresh()
    except RuntimeError:
        pass
    else:  # pragma: no cover - the read is meant to fail
        raise AssertionError("a failed read was reported as a read")
    assert cache.age() is None, "a read that failed did not produce a list to time"


# ------------------------------------------------ what a line is checked against


def screen(name: str = "t1", x: int = 40) -> Any:
    return parse_table(
        {
            "table": name,
            "frame_seq": 7,
            "frame": [1000, 800],
            "elements": [{"n": 1, "role": "AXButton", "title": "Send", "x": x, "y": 60, "w": 80, "h": 30}],
        }
    )


def test_the_store_hands_back_a_table_inside_the_bound() -> None:
    store = ElementStore()
    table = screen()
    store.put(table)
    assert store.fresh_for_frame(1000, 800) is table


def test_the_store_refuses_a_table_older_than_the_bound() -> None:
    store = ElementStore()
    table = screen()
    store.put(table)
    assert store.for_frame(1000, 800) is table, "the table is still there"
    table.t -= STALE_AFTER_S + 0.01
    assert store.fresh_for_frame(1000, 800) is None, "a table past the bound was offered as one to act on"


def test_a_table_for_another_frame_is_never_fresh() -> None:
    store = ElementStore()
    store.put(screen())
    assert store.fresh_for_frame(1280, 720) is None


def test_the_age_is_measured_from_the_read() -> None:
    store = ElementStore()
    store.put(screen())
    now = time.monotonic()
    assert store.fresh_for_frame(1000, 800, now=now + STALE_AFTER_S - 0.5) is not None
    assert store.fresh_for_frame(1000, 800, now=now + STALE_AFTER_S + 0.5) is None
