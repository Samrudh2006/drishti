"""The three stated rails, each shown to fail when its enforcement is taken away.

A test that only proves a rail holds today passes just as well when the rail is
deleted and the behaviour arrives from somewhere else - which is how a safety feature
quietly becomes a coincidence. So each test here does two things: it runs the rail's
own scenario, and it then removes the one piece of code the rail is, and shows the
same scenario going through. The second half is the proof that the first half is
about the rail and not about the weather.

The behaviours themselves are held by the tests `rails.RAILS` names - a send asking
with confirmations off, a password field refused, two Escapes stopping a run. They
were not written twice. What is new here is the binding, and the index itself.
"""

from __future__ import annotations

import asyncio
import importlib
from typing import Any

import pytest

from drishti import rails
from drishti.act.executor import Executor
from drishti.clock import SessionClock
from drishti.engine.commands import Command
from drishti.engine.safety import SafetyGate
from drishti.killswitch import KillSwitch

# The gate module by object, not by `from drishti.engine import safety`: the package
# exports a function of that name, and the rail is the module that calls it.
safety_module = importlib.import_module("drishti.engine.safety")


def gate(**kwargs: Any) -> SafetyGate:
    return SafetyGate(None, mode="mutating", live=True, **kwargs)


def assess(built: SafetyGate, cmd: Command, **kwargs: Any) -> Any:
    return asyncio.run(built.assess(cmd, **kwargs))


# -- the index -------------------------------------------------------------


def test_every_rail_names_code_that_exists_and_a_test_that_does() -> None:
    """A promise a reader follows has to land on something. A dead link is a lie."""
    assert rails.problems() == []


def test_the_promises_are_stated() -> None:
    assert [rail.key for rail in rails.RAILS] == [
        "confirm-before-it-leaves",
        "never-a-password-field",
        "nothing-state-changing-leaves-unasked",
        "stop-always-works",
        "only-his-voice-starts-a-turn",
    ]
    assert all(rail.rule for rail in rails.RAILS)
    assert rails.by_key("never-a-password-field").rule.startswith("a field the platform flags")


# -- rail 1: nothing that leaves runs without a yes ------------------------


def test_removing_the_tier_layer_lets_an_unclassified_line_through(monkeypatch: pytest.MonkeyPatch) -> None:
    """A line this build does not recognise asks, and the tier layer is the only thing that asks.

    The destructive and outbound lines a person names - a Send, a Buy, a Delete, the
    delete chord - are held by the gate's own rules as well, and those are the tests
    `rails.RAILS` points at. What this proves is the floor underneath them: a line
    nothing else classifies is `irreversible` because it is unknown, and with the tier
    layer gone nothing in the gate asks about it at all.
    """
    unknown = Command(verb="teleport", args={}, raw="teleport")
    built = gate(confirmations=False)  # the run a person configured to stop asking
    held = assess(built, unknown)
    assert held.action == "confirm", "an unclassified line must ask even with confirmations off"

    monkeypatch.setattr(SafetyGate, "tier_verdict", lambda self, *a, **k: None)
    removed = assess(built, unknown)
    assert removed.action == "allow", "the tier layer is what made it ask; with it gone nothing does"


# -- rail 2: a password field is never typed into --------------------------


def test_removing_the_refusal_lets_a_password_field_be_typed_into(monkeypatch: pytest.MonkeyPatch) -> None:
    """The refusal is what stops it, not the score and not a confirmation.

    A password field is a deny: it is never put to the person as a question, because a
    person who says yes to "type into this password box" has been asked the wrong
    question. With the refusal gone the same line is merely assessed, which is exactly
    the state the rail exists to prevent.
    """
    password = {"role": "edit", "title": "Password", "is_password": True, "x": 10, "y": 10, "w": 100, "h": 20}
    typed = Command(verb="type", args={"text": "correct horse"}, raw='type "correct horse"')
    built = gate()

    refused = assess(built, typed, targets=[password])
    assert refused.action == "deny", "a password field must be refused outright"
    assert "password" in refused.reason.lower()

    monkeypatch.setattr(safety_module, "command_refusal", lambda *a, **k: "")
    after = assess(built, typed, targets=[password])
    assert after.action != "deny", "the refusal is what refused it; with it gone the line is only assessed"


# -- rail 3: the stop works while a line is already running ----------------


class Recorder:
    """An input backend that writes down what it was asked to post, and nothing else."""

    def __init__(self, after_first: Any = None) -> None:
        self.posted: list[Any] = []
        self.after_first = after_first

    def post(self, event: Any) -> None:
        self.posted.append(event)
        if len(self.posted) == 1 and self.after_first is not None:
            self.after_first()


def two_escapes(stops: KillSwitch) -> Any:
    """The gesture itself: two Escape presses, through the object the hook calls."""
    return lambda: (stops.press(), stops.press())


def test_removing_the_stop_check_lets_a_running_line_finish(monkeypatch: pytest.MonkeyPatch) -> None:
    """Esc twice lands between two events of one line, and the rest is not posted.

    The stop is checked between the events of a single command, not only between two
    commands: a chord is a key down, a key down, and two key ups, and a stop that waits
    for the end of the line is a stop that presses the second key after the person said
    stop.
    """
    stops = KillSwitch()
    backend = Recorder(after_first=two_escapes(stops))
    executor = Executor(backend, SessionClock(), stops, live=False)
    chord = Command(verb="press", args={"keys": ["control", "c"]}, raw="press control+c")

    stopped = asyncio.run(executor.execute(chord, None))
    assert "stopped" in (stopped.error or ""), "two Escapes must stop the line that is running"
    assert len(stopped.events) == 1, "the events after the stop must not be posted"

    monkeypatch.setattr(KillSwitch, "stopped", property(lambda self: False))
    stops_again = KillSwitch()
    backend_again = Recorder(after_first=two_escapes(stops_again))
    executor_again = Executor(backend_again, SessionClock(), stops_again, live=False)
    finished = asyncio.run(executor_again.execute(chord, None))
    assert finished.error is None, "the check is what stopped it; with the check gone the line runs on"
    assert len(finished.events) == 4
