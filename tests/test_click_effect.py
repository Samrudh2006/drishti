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
    """Posted and unconfirmed is not ok: it is the sentence that lets a run carry on."""
    monkeypatch.setattr(adapter_module, "PRESS_AFTER_WAIT_S", 0.15)
    engine = engine_with(Store([{7: Control()}]))
    outcome = press(engine)
    assert not outcome.ok, "an unconfirmed press reported itself as ok"
    assert outcome.sent, "the line did go out, and the outcome must not read as unsent"
    assert not outcome.verified, "an unchanged control was reported as an observed effect"
    assert not outcome.counts, outcome
    assert "looks the same" in outcome.detail, outcome.detail
    assert "nothing here says the application received it" in outcome.detail, outcome.detail
    assert outcome.replan and "do not press it again" in outcome.note, outcome.note


def test_nothing_read_at_all_is_posted_and_unverified(monkeypatch: Any) -> None:
    """No reading before the press is the same answer, not a free pass."""
    monkeypatch.setattr(adapter_module, "PRESS_AFTER_WAIT_S", 0.15)
    engine = engine_with(None)
    decision = parse("press #7")
    assert decision is not None
    outcome = engine._after_press(decision, Outcome(True, sent=True, detail="sent el_press #7"), None)
    assert not outcome.ok and outcome.sent and not outcome.verified, outcome
    assert "posted and unverified" in outcome.detail, outcome.detail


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


def test_a_press_line_reaches_the_control_check(monkeypatch: Any) -> None:
    """`press #N` is an element line whose verb is "press": it must reach the same check.

    The gate was keyed on the pixel verbs, so this exact line - the one the prompt
    tells the model to write - skipped the control-state read and reported ok with
    nothing behind it. Removing "press" from ELEMENT_PRESS_VERBS kills this test.
    """
    called: list[Any] = []
    engine = engine_with(Store([{7: Control()}]))
    monkeypatch.setattr(engine, "_after_press", lambda decision, outcome, before: called.append(before) or outcome)

    async def execute(cmd: Any, frame: Any = None) -> Any:
        from drishti.act.executor import ExecResult

        return ExecResult(command=cmd)

    engine.executor = SimpleNamespace(execute=execute)
    decision = parse("press #7")
    assert decision is not None and decision.verb == "press", decision
    engine._execute_on_element(decision)
    assert called and called[0] is not None, "press #N was sent without reading the control first"


def test_a_click_on_a_point_the_table_does_not_name_says_where(monkeypatch: Any) -> None:
    """The pixel lane's false success: a click on empty screen read as work."""
    engine = engine_with(Store([{7: Control()}]))
    decision = parse("click 2 375")
    assert decision is not None
    outcome = engine._execute(decision)
    assert outcome.detail.startswith("sent click at (2,375)"), outcome.detail
    assert "nothing in the table is there to name" in outcome.detail, outcome.detail


def test_an_unread_table_does_not_prove_the_control_went_away(monkeypatch: Any) -> None:
    monkeypatch.setattr(adapter_module, "PRESS_AFTER_WAIT_S", 0)
    engine = engine_with(Store([{7: Control()}, None]))
    outcome = press(engine)
    assert outcome.sent and not outcome.verified
    assert "could not be read" in outcome.detail


# -- what the decoder is allowed to offer ------------------------------------


def test_a_table_with_a_named_control_drops_coordinates() -> None:
    engine = engine_with(Store([{7: Control(name="Save", role="button")}]))
    assert engine._elements_only() is True


def test_a_table_of_unnamed_panes_keeps_coordinates() -> None:
    """An Electron window publishes exactly this, and a coordinate click is all there is.

    Forbidding coordinates here would leave the model able to write only a press for a
    control that is not in the table, which is the fallback this rule exists to avoid.
    """
    engine = engine_with(Store([{1: Control(name="", role="pane"), 2: Control(name="", role="document")}]))
    assert engine._elements_only() is False


def test_a_named_label_is_not_a_control() -> None:
    engine = engine_with(Store([{7: Control(name="Desktop benchmark fixture", role="text")}]))
    assert engine._elements_only() is False


def test_no_table_keeps_coordinates() -> None:
    engine = engine_with(None)
    assert engine._elements_only() is False


def test_the_engine_tells_the_provider_what_the_table_can_answer(monkeypatch: Any) -> None:
    """The rule above is worthless unless the call that reads it is told.

    Removing the assignment in `_planner_call` leaves every other test green, which is
    how a per-turn flag becomes a constant nobody notices.
    """
    engine = engine_with(Store([{7: Control(name="Save", role="button")}]))

    class Provider:
        elements_only = None

    engine.provider = Provider()
    seen: list[Any] = []
    engine._output_budget = SimpleNamespace(stream=lambda p, m, **kw: seen.append(p.elements_only) or [])
    monkeypatch.setattr(adapter_module, "images_for", lambda provider, frame: [])
    engine._planner_call([])
    assert seen == [True], "the provider was asked for a grammar without being told the table"
