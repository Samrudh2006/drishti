"""The unnamed-control floor: an action that may not come back, on a control with no name.

The rule is narrow on purpose, and the narrowness is what these tests hold:

* it fires when the action is irreversible **and** the control has no name of its own;
* it does not fire on every unnamed control - a reversible action on one gets no ask,
  because a person can see what happened and undo it;
* a control whose only name belongs to an ancestor is unnamed for this purpose, because
  `button in "Settings"` does not say which button and a person cannot check the answer;
* when it fires, the sentence says in words that the control had no name of its own, so
  the person being asked can see the reason for the question and not just the question.

Each test that says the floor fires is paired with the run where the one piece of code
the floor is has been taken away, because a sentence that arrives from somewhere else
would pass the first half just as well.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.engine.commands import Command
from drishti.engine.safety import SafetyGate


def gate(**kwargs: Any) -> SafetyGate:
    return SafetyGate(None, mode="mutating", live=True, **kwargs)


def assess(built: SafetyGate, cmd: Command, **kwargs: Any) -> Any:
    return asyncio.run(built.assess(cmd, **kwargs))


# A button that carries no name of its own and sits in a dialog whose text is risky: the
# irreversible tier comes from the dialog, and the name the gate can print belongs to the
# dialog, not to the button. This is the case the floor exists for.
UNNAMED_IN_A_RISKY_DIALOG = {"role": "AXButton", "dialog": "Delete this file?"}

# The same button, named by the app. The tier is the same and the question is the ordinary
# one, because a person can read which button it is.
NAMED_IN_A_RISKY_DIALOG = {"role": "AXButton", "title": "Delete", "dialog": "Delete this file?"}

# An ordinary unnamed control with nothing risky about it: a reversible change, and the
# rule says a reversible action gets no ask.
ORDINARY_UNNAMED = {"role": "AXButton", "ancestor": "Settings"}


def press(element: dict[str, Any]) -> Command:
    return Command(verb="el_press", args={"element": element}, raw="press it")


def test_an_irreversible_action_on_an_unnamed_control_asks_and_says_the_name_is_missing() -> None:
    verdict = assess(gate(), press(UNNAMED_IN_A_RISKY_DIALOG))
    assert verdict.action == "confirm", verdict
    said = verdict.reason
    assert "no name of its own" in said, said
    assert "asking first" in said, said


def test_the_floor_is_what_asks_not_the_weather(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take the floor's own test away and the same line asks in the ordinary words.

    The action still asks - an irreversible line is never allowed - so what this proves
    is narrower and is the point: the sentence that names the missing name comes from
    this rule and from nowhere else.
    """
    monkeypatch.setattr(SafetyGate, "unnamed_of_its_own", staticmethod(lambda element: False))
    verdict = assess(gate(), press(UNNAMED_IN_A_RISKY_DIALOG))
    assert verdict.action == "confirm", verdict
    assert "no name of its own" not in verdict.reason, verdict.reason


def test_a_named_control_is_asked_about_in_the_ordinary_words() -> None:
    verdict = assess(gate(), press(NAMED_IN_A_RISKY_DIALOG))
    assert verdict.action == "confirm", verdict
    assert "no name of its own" not in verdict.reason, verdict.reason
    assert "Delete" in verdict.reason, verdict.reason


def test_a_reversible_action_on_an_unnamed_control_gets_no_ask() -> None:
    """The floor is not a question about every unnamed control."""
    verdict = assess(gate(), Command(verb="el_focus", args={"element": ORDINARY_UNNAMED}, raw="focus it"))
    assert verdict.action == "allow", verdict


def test_an_ancestor_name_does_not_make_a_control_named() -> None:
    """A control whose only name belongs to an ancestor is unnamed for this purpose."""
    assert SafetyGate.unnamed_of_its_own({"role": "AXButton", "ancestor": "Settings"})
    assert not SafetyGate.unnamed_of_its_own({"role": "AXButton", "title": "Save"})
    assert not SafetyGate.unnamed_of_its_own(None)


PLACED = {"role": "AXButton", "dialog": "Delete this file?", "rect": {"x": 512, "y": 88, "width": 120, "height": 32}}


def test_the_yes_is_remembered_for_that_control_for_that_task() -> None:
    """One press asks; the same press again in the same task does not.

    A nameless toolbar that asks on every press teaches clicking through the one
    question that matters, so the yes is kept for this task and this control. What
    remembers it is the app, the role, the place on the screen and the nearest named
    ancestor: everything a nameless control has. A new task starts with none of them,
    because state that outlived its task would be a promise nobody made.
    """
    built = gate()
    first = assess(built, press(PLACED))
    assert first.action == "confirm", first
    assert "no name of its own" in first.reason, first.reason

    second = assess(built, press(PLACED))
    assert second.action == "allow", second
    assert "answered for this control" in second.reason, second.reason

    built.begin_task("another task")
    third = assess(built, press(PLACED))
    assert third.action == "confirm", third
    assert "no name of its own" in third.reason, third.reason


def test_a_control_that_moved_is_asked_about_again() -> None:
    """The remembered yes is for a control where it was, not for whatever lands there."""
    built = gate()
    assert assess(built, press(PLACED)).action == "confirm"
    moved = {**PLACED, "rect": {"x": 512, "y": 240, "width": 120, "height": 32}}
    again = assess(built, press(moved))
    assert again.action == "confirm", again
    assert "no name of its own" in again.reason, again.reason


def test_a_different_control_in_the_same_place_is_asked_about() -> None:
    built = gate()
    assert assess(built, press(PLACED)).action == "confirm"
    other = {**PLACED, "role": "AXCheckBox"}
    again = assess(built, press(other))
    assert again.action == "confirm", again
