"""Text that landed in the wrong control is removed, or the run stops and says so.

The engine's typing path, judged by the same observation the rest of the lane uses: what
the client says has focus. A line that named one control and typed into another did the
wrong thing, and the wrong thing is undone before anything else happens - or, when the
engine cannot tell where the text went, nothing is removed and the run stops with a
sentence, because an undo aimed at the wrong field is a second mistake.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.act.executor import ExecResult
from drishti.clock import SessionClock
from drishti.engine.adapter import OurBrain
from drishti.engine.decide import parse
from drishti.engine.safety import SafetyGate
from drishti.engine.tasks import TaskStore
from drishti.killswitch import KillSwitch

from tests.test_engine_vendored_parity import BrainConfig, Provider, Ring


class Field:
    def __init__(self, **fields: Any) -> None:
        self.id = fields.pop("id", 7)
        self.name = fields.pop("name", "Search")
        self.role = fields.pop("role", "edit")
        self.value = fields.pop("value", "")
        self.enabled = fields.pop("enabled", True)
        self.rect = fields.pop("rect", "10,10,200,30")
        self.actions = fields.pop("actions", ("type",))


class Recorder:
    """An executor that records what it was asked to post, in order."""

    def __init__(self, state: dict[str, Any] | None) -> None:
        self.s = SimpleNamespace(state=state if state is not None else {})
        self.seen: list[str] = []

    async def execute(self, cmd: Any, frame: Any = None) -> Any:
        keys = cmd.args.get("keys")
        self.seen.append(f"{cmd.verb} {'+'.join(keys) if keys else cmd.args.get('text', '')}")
        return ExecResult(command=cmd)


def engine_with(recorder: Recorder, focus: Any = None) -> OurBrain:
    engine = OurBrain(
        provider=Provider([[]]),
        decider=None,
        ring=Ring(),
        executor=recorder,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=4, early_done_threshold=None),
        printer=lambda message: None,
    )
    engine.elements = {7: Field()}
    if focus is not None:
        engine.client_focus = lambda: focus  # type: ignore[method-assign]
    return engine


def type_line() -> Any:
    decision = parse('type #7 "4471"')
    assert decision is not None, "the line the tests use no longer parses"
    return decision


# -- the two answers ----------------------------------------------------------


def test_text_that_landed_in_the_wrong_control_is_removed() -> None:
    """It typed into the address bar instead of the search box, so it takes it back."""
    recorder = Recorder({"ax_focus": {"role": "edit", "title": "Address bar"}})
    engine = engine_with(recorder, focus={"role": "edit", "title": "Address bar"})
    outcome = engine._execute_traced(type_line())
    assert not outcome.ok, "a line that typed into the wrong control was reported as a success"
    assert "instead of" in outcome.detail, outcome.detail
    assert "press ctrl+a" in recorder.seen, recorder.seen
    assert "press backspace" in recorder.seen, recorder.seen
    assert not outcome.counts, outcome


def test_without_a_readable_focus_report_it_stops_and_removes_nothing() -> None:
    """The client reports focus but not what has it: nothing is removed."""
    recorder = Recorder({"ax_focus": {}})
    engine = engine_with(recorder)
    outcome = engine._execute_traced(type_line())
    assert not outcome.ok, outcome
    assert "cannot tell which control received the text" in outcome.detail, outcome.detail
    assert not any("press" in line for line in recorder.seen), recorder.seen


def test_a_client_that_never_reports_focus_is_not_judged() -> None:
    """No report at all is a client without the capability, not a wrong window."""
    recorder = Recorder({})
    engine = engine_with(recorder)
    outcome = engine._execute_traced(type_line())
    assert not any("press ctrl+a" in line for line in recorder.seen), recorder.seen
    assert "cannot tell which control" not in outcome.detail, outcome.detail


def test_text_that_landed_where_it_was_asked_to_is_left_alone() -> None:
    recorder = Recorder({"ax_focus": {"role": "edit", "title": "Search"}})
    engine = engine_with(recorder, focus={"role": "edit", "title": "Search"})
    outcome = engine._execute_traced(type_line())
    assert not any("press ctrl+a" in line for line in recorder.seen), recorder.seen
    assert outcome.ok, outcome


def test_text_that_landed_in_a_control_that_is_not_a_text_field_is_not_removed() -> None:
    """ctrl+a then backspace in a list selects everything: it is not sent there."""
    recorder = Recorder({"ax_focus": {"role": "list", "title": "Results"}})
    engine = engine_with(recorder, focus={"role": "list", "title": "Results"})
    outcome = engine._execute_traced(type_line())
    assert not outcome.ok, outcome
    assert "not a text field" in outcome.detail, outcome.detail
    assert not any("press" in line for line in recorder.seen), recorder.seen
