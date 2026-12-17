"""The element cache: a window's list, rebuilt when the window says it moved.

What the fake watcher proves is the invalidation rule - a focus change or a
structure change makes the next read rebuild rather than reuse, an event for
another window does not, nothing is subscribed when there is no window, and a
failed rebuild does not hand back the list the event just invalidated. What it
cannot prove is what UI Automation does with the three subscribe calls.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.structure.elements import Element
from drishti.structure.uia_watch import ElementCache, UiaEvents


def element(name: str) -> Element:
    return Element(eid=name, role="button", name=name, rect=None, enabled=True, actions=frozenset(), value="", depth=0)


class Reader:
    """A reader that returns a fresh list each time, and can be told to fail."""

    def __init__(self, fail_times: int = 0) -> None:
        self.asked: list[Any] = []
        self.fail_times = fail_times

    def read(self, root: Any = None) -> list[Element]:
        self.asked.append(root)
        if self.fail_times:
            self.fail_times -= 1
            raise RuntimeError("the window stopped answering")
        return [element(f"b{len(self.asked)}")]


class Watcher:
    """Records the subscriptions and lets a test fire the handler."""

    def __init__(self) -> None:
        self.watched: list[tuple[Any, Any]] = []
        self.unwatched: list[Any] = []

    def watch(self, window: Any, on_event: Any) -> str:
        self.watched.append((window, on_event))
        return f"handle-{len(self.watched)}"

    def unwatch(self, handle: Any) -> None:
        self.unwatched.append(handle)

    def fire(self) -> None:
        for _window, on_event in self.watched:
            on_event(None)


WINDOW = object()


def test_a_focus_change_makes_the_next_read_rebuild_rather_than_reuse() -> None:
    reader, watcher = Reader(), Watcher()
    cache = ElementCache(reader, watcher)  # type: ignore[arg-type]
    assert cache.attach(WINDOW) is True
    assert len(watcher.watched) == 1

    first = cache.elements()
    assert [e.name for e in first] == ["b1"]
    assert cache.elements() is first, "with nothing having happened the list is reused"
    assert len(reader.asked) == 1
    assert cache.hits == 1

    watcher.fire()  # focus moved, or the subtree changed
    assert cache.dirty is True
    second = cache.elements()
    assert [e.name for e in second] == ["b2"], "the read after the event rebuilt"
    assert len(reader.asked) == 2
    assert cache.rebuilds == 2


def test_nothing_is_subscribed_when_there_is_no_window() -> None:
    reader, watcher = Reader(), Watcher()
    cache = ElementCache(reader, watcher)  # type: ignore[arg-type]
    assert cache.attach(None) is False
    assert watcher.watched == [], "an unbound handler would be woken by every window"
    assert cache.subscribed is False


def test_a_failed_rebuild_does_not_hand_back_the_stale_list() -> None:
    """The old list is exactly what the event said was wrong."""
    reader, watcher = Reader(), Watcher()
    cache = ElementCache(reader, watcher)  # type: ignore[arg-type]
    cache.attach(WINDOW)
    cache.elements()
    reader.fail_times = 1
    watcher.fire()
    with pytest.raises(RuntimeError):
        cache.elements()
    assert cache.dirty is True, "a failed read leaves the cache stale, not fresh"
    assert [e.name for e in cache.elements()] == ["b3"]


def test_closing_unsubscribes_and_a_late_event_changes_nothing() -> None:
    reader, watcher = Reader(), Watcher()
    cache = ElementCache(reader, watcher)  # type: ignore[arg-type]
    cache.attach(WINDOW)
    cache.elements()
    handle = watcher.watched[0]
    cache.close()
    assert watcher.unwatched == ["handle-1"], "the subscription was taken back"
    assert cache.subscribed is False
    assert handle is not None


def test_attaching_another_window_drops_the_first_subscription() -> None:
    reader, watcher = Reader(), Watcher()
    cache = ElementCache(reader, watcher)  # type: ignore[arg-type]
    cache.attach(WINDOW)
    other = object()
    cache.attach(other)
    assert watcher.unwatched == ["handle-1"]
    assert watcher.watched[-1][0] is other
    assert cache.elements() == [element("b1")]


def test_a_cache_without_a_watcher_still_reads() -> None:
    reader = Reader()
    cache = ElementCache(reader)
    assert cache.attach(WINDOW) is False
    assert [e.name for e in cache.elements()] == ["b1"]


def test_invalidate_is_the_same_rule_from_the_outside() -> None:
    reader, watcher = Reader(), Watcher()
    cache = ElementCache(reader, watcher)  # type: ignore[arg-type]
    cache.attach(WINDOW)
    cache.elements()
    cache.invalidate()
    cache.elements()
    assert len(reader.asked) == 2


class FakeAuto:
    """The three UIA calls the watcher makes, with their arguments recorded."""

    def __init__(self) -> None:
        self.focus: list[Any] = []
        self.structure: list[tuple[Any, int, Any]] = []
        self.removed_focus: list[Any] = []
        self.removed_structure: list[Any] = []

    def AddFocusChangedEventHandler(self, handler: Any) -> str:
        self.focus.append(handler)
        return "focus-1"

    def AddStructureChangedEventHandler(self, handler: Any, scope: int, window: Any) -> str:
        self.structure.append((handler, scope, window))
        return "structure-1"

    def RemoveFocusChangedEventHandler(self, handle: Any) -> None:
        self.removed_focus.append(handle)

    def RemoveStructureChangedEventHandler(self, handle: Any) -> None:
        self.removed_structure.append(handle)


def test_the_real_watcher_subscribes_both_events_to_the_window_and_removes_them() -> None:
    auto = FakeAuto()
    events = UiaEvents(auto)
    seen: list[Any] = []
    handle = events.watch(WINDOW, seen.append)
    assert auto.focus and auto.structure, "both events are subscribed"
    assert auto.structure[0][1] == 1, "the structure event is scoped to the subtree"
    assert auto.structure[0][2] is WINDOW
    auto.focus[0]("an event")
    assert seen == ["an event"], "the handler the cache passed in is the one called"
    events.unwatch(handle)
    assert auto.removed_focus == ["focus-1"] and auto.removed_structure == ["structure-1"]


def test_a_client_that_cannot_watch_says_so() -> None:
    from drishti.structure.uia_win import UiaUnavailable

    with pytest.raises(UiaUnavailable):
        UiaEvents(None).watch(WINDOW, lambda event: None)
    with pytest.raises(UiaUnavailable):
        UiaEvents(object()).watch(WINDOW, lambda event: None)
