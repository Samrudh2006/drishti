"""A click on a named control is judged by the control, not by the client's ok.

The control's own state before and after is the one effect a press can be held to
without a picture: a dialog that closed, a button that greyed out, a field that took
focus. This is the difference between "it clicked" and "the click did something".
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.clock import SessionClock
from drishti.engine import adapter as adapter_module
from drishti.engine.adapter import OurBrain
from drishti.engine.decide import parse
from drishti.engine.loop import Outcome
from drishti.engine.safety import SafetyGate
from drishti.engine.tasks import TaskStore
from drishti.killswitch import KillSwitch

from tests.test_engine_vendored_parity import BrainConfig, Provider, Ring, Sink


class Control:
    def __init__(self, **fields: Any) -> None:
        self.id = fields.pop("id", 7)
        self.name = fields.pop("name", "Send")
        self.role = fields.pop("role", "button")
        self.value = fields.pop("value", "")
        self.enabled = fields.pop("enabled", True)
        self.rect = fields.pop("rect", "10,10,80,30")
        self.actions = fields.pop("actions", ("press",))


class Store:
    """A table that hands back a fresh read each time, like a live session's store."""

    def __init__(self, readings: list[dict[Any, Any] | None]) -> None:
        self.readings = readings
        self.index = 0

    @property
    def latest(self) -> dict[Any, Any] | None:
        value = self.readings[min(self.index, len(self.readings) - 1)]
        self.index += 1
        return value


def engine_with(store: Any) -> OurBrain:
    engine = OurBrain(
        provider=Provider([[]]),
        decider=None,
        ring=Ring(),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=4, early_done_threshold=None),
        printer=lambda message: None,
    )
    engine.elements = store
    return engine


def press(engine: OurBrain) -> Outcome:
    decision = parse("press #7")
    assert decision is not None
    before = engine._element_state(7)
    assert before is not None, "the control was not in the table to begin with"
    return engine._after_press(decision, Outcome(True, sent=True, detail="sent el_press #7"), before)


# -- the three answers --------------------------------------------------------


def test_a_control_that_changes_after_the_press_counts(monkeypatch: Any) -> None:
    monkeypatch.setattr(adapter_module, "PRESS_AFTER_WAIT_S", 0.5)
    engine = engine_with(Store([{7: Control()}, {7: Control(name="Sent")}]))
    outcome = press(engine)
    assert outcome.ok and outcome.verified, outcome
    assert outcome.counts, "the click changed the control and the step did not count"
    assert "changed afterwards" in outcome.detail, outcome.detail


def test_a_control_that_goes_away_is_an_effect(monkeypatch: Any) -> None:
    """A dialog that closed is a click that worked, and its control is not there to ask."""
    monkeypatch.setattr(adapter_module, "PRESS_AFTER_WAIT_S", 0.5)
    engine = engine_with(Store([{7: Control()}, {}]))
    outcome = press(engine)
    assert outcome.verified, outcome


def test_a_control_that_looks_the_same_is_not_called_a_success(monkeypatch: Any) -> None:
    monkeypatch.setattr(adapter_module, "PRESS_AFTER_WAIT_S", 0.15)
    engine = engine_with(Store([{7: Control()}]))
    outcome = press(engine)
    assert outcome.ok, "a click that changed nothing is not a failure"
    assert not outcome.verified, "an unchanged control was reported as an observed effect"
    assert not outcome.counts, outcome
    assert "looks the same" in outcome.detail, outcome.detail


def test_no_table_at_all_is_silence_and_the_line_stays_sent(monkeypatch: Any) -> None:
    monkeypatch.setattr(adapter_module, "PRESS_AFTER_WAIT_S", 0.15)
    engine = engine_with(None)
    decision = parse("press #7")
    assert decision is not None
    outcome = engine._after_press(decision, Outcome(True, sent=True, detail="sent el_press #7"), None)
    assert outcome.ok and not outcome.verified, outcome


# -- the wiring ---------------------------------------------------------------


def test_the_element_press_goes_through_the_control_check(monkeypatch: Any) -> None:
    """The lane calls it, rather than the check being a function nobody uses."""
    called: list[Any] = []
    engine = engine_with(Store([{7: Control()}]))
    monkeypatch.setattr(engine, "_after_press", lambda decision, outcome, before: called.append(before) or outcome)

    async def execute(cmd: Any, frame: Any = None) -> Any:
        from drishti.act.executor import ExecResult

        return ExecResult(command=cmd)

    engine.executor = SimpleNamespace(execute=execute)
    decision = parse("click #7")
    assert decision is not None
    engine._execute_on_element(decision)
    assert called and called[0] is not None, "the press was sent without looking at the control first"


def test_an_unread_table_does_not_prove_the_control_went_away(monkeypatch: Any) -> None:
    monkeypatch.setattr(adapter_module, "PRESS_AFTER_WAIT_S", 0)
    engine = engine_with(Store([{7: Control()}, None]))
    outcome = press(engine)
    assert outcome.sent and not outcome.verified
    assert "could not be read" in outcome.detail
