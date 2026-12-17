"""Our own input is marked, so a takeover is the person and not us.

Every input event this product posts carries a signature, and the detector counts only
the events that do not. The two cases the tests hold are the two that matter: our own
batch never reads as a takeover, and a person typing during our batch still does.

The last test is the one that would have caught the bug: a batch of ours with one
person's keystroke inside it is a takeover, not a run that carried on.
"""

from __future__ import annotations

import pytest

from drishti.act.events import OSEvent, plan_events
from drishti.engine import inputtag
from drishti.engine.commands import Command


def cmd(verb: str, **args: object) -> Command:
    return Command(verb=verb, args=dict(args), raw=verb)


def ours(*kinds: str) -> list[OSEvent]:
    return [OSEvent(kind, extra=inputtag.SIGNATURE) for kind in kinds]


def person(*kinds: str) -> list[OSEvent]:
    return [OSEvent(kind) for kind in kinds]


def test_the_signature_is_a_constant_of_the_build() -> None:
    assert inputtag.SIGNATURE == 0x44525348
    assert inputtag.marked(OSEvent("key_down", extra=inputtag.SIGNATURE))


def test_every_event_we_plan_is_marked() -> None:
    held = type("Held", (), {"flags": 0, "button": None})()
    events = plan_events(cmd("type", text="hello", x=10, y=10), None, held)
    assert events, "the plan produced nothing to check"
    assert all(event.extra == inputtag.SIGNATURE for event in events)


def test_a_sleep_is_not_marked_because_it_posts_nothing() -> None:
    held = type("Held", (), {"flags": 0, "button": None})()
    events = plan_events(cmd("wait", ms=120), None, held)
    assert events and events[0].kind == "sleep" and events[0].extra == 0


def test_our_own_batch_is_not_a_takeover() -> None:
    got = inputtag.read(ours("mouse_move", "mouse_down", "mouse_up", "unicode"))
    assert got.our_events == 4
    assert not got.taken


def test_the_persons_own_typing_is_a_takeover() -> None:
    got = inputtag.read(person("key_down", "key_up"))
    assert got.person_events == 2
    assert got.taken
    assert "took over" in got.sentence()


def test_a_person_typing_during_our_batch_is_still_a_takeover() -> None:
    """The case the whole tag exists for: the mark is on our events, not on a window
    of time in which everything is ignored."""
    got = inputtag.read(ours("mouse_move", "mouse_down", "mouse_up") + person("key_down", "key_up") + ours("unicode"))
    assert got.taken
    assert got.person_events == 2
    assert got.our_events == 4


def test_an_event_we_cannot_attribute_does_not_stop_the_run() -> None:
    got = inputtag.read(ours("mouse_move") + [OSEvent("key_down", extra=0x1234)])
    assert got.unknown_events == 1
    assert not got.taken


@pytest.mark.parametrize("value", [None, 0, "", "text", 1.5])
def test_a_value_that_is_not_ours_is_not_ours(value: object) -> None:
    event = OSEvent("key_down")
    event.extra = value  # type: ignore[assignment]
    assert not inputtag.marked(event)
