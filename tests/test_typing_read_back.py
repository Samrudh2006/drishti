"""A typed field is the one action lane that can see its own effect.

The client reads the field back after a `type` line and reports the value in
`observed.text`. The sink threw that away, so the loop saw only the ack: a typed line
could never be more than "sent", and the literal the person asked for was compared
against the model's own claim about what it typed, never against the field.

This file holds the lane on both ends - the sink keeping the value, the adapter
judging the line by it, and the done check refusing a claim the field contradicts.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
import pytest

from drishti.act.executor import ExecResult
from drishti.clock import SessionClock
from drishti.engine.adapter import OurBrain
from drishti.engine.commands import parse_line
from drishti.engine.decide import parse
from drishti.engine.loop import Step, unverified_typing
from drishti.engine.safety import SafetyGate
from drishti.engine.sink import ClientSink
from drishti.engine.tasks import TaskStore
from drishti.killswitch import KillSwitch

from tests.test_engine_vendored_parity import BrainConfig, Provider, Ring, Sink

ASKED = 'type "the code 4471"'


class ShowingSink(Sink):
    """A client that carries the line out and reads the field back."""

    def __init__(self, shown: str | None) -> None:
        super().__init__()
        self.shown = shown

    async def execute(self, cmd: Any, frame: Any = None) -> Any:
        self.seen.append(cmd.summary())
        return ExecResult(command=cmd, shown=self.shown)


def brain(script: Any, sink: Any, *, check_off: bool = False) -> OurBrain:
    return OurBrain(
        provider=script,
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(
            dry_run=False,
            verify_done=False,
            done_needs_change=not check_off,
            max_turns=4,
            early_done_threshold=None,
        ),
        printer=lambda message: None,
    )


def fake_session(reply: dict[str, Any]) -> SimpleNamespace:
    """A session whose client answers with exactly this result."""

    async def emit(*args: Any, **kwargs: Any) -> None:
        return None

    async def request(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return reply

    return SimpleNamespace(
        mode="drive",
        local=False,
        pending_plan=None,
        scripted_ok=lambda mode: True,
        clock=SessionClock(),
        ring=Ring(),
        cmd_id=1,
        sent_cmd_id=None,
        acted=[],
        action_times=[],
        posted_lines=[],
        last_scroll=None,
        emit=emit,
        label=emit,
        request=request,
        validate_mode=lambda mode: None,
    )


# -- the wire: the value the client already sends -----------------------------


def test_the_sink_keeps_the_field_the_client_read_back() -> None:
    """`observed.text` is on the wire today; it used to be dropped here."""
    sink = ClientSink(fake_session({"ok": True, "at": None, "observed": {"via": "actor", "text": "the code 4471"}}))
    cmd = parse_line(ASKED)
    assert not isinstance(cmd, str), cmd
    result = asyncio.run(sink.execute(cmd, Ring().newest()))
    assert result.error is None, result.error
    assert result.shown == "the code 4471", "the client read the field back and the sink threw it away"


def test_an_acknowledgement_with_no_observation_leaves_the_field_unknown() -> None:
    sink = ClientSink(fake_session({"ok": True, "at": None}))
    cmd = parse_line(ASKED)
    assert not isinstance(cmd, str), cmd
    result = asyncio.run(sink.execute(cmd, Ring().newest()))
    assert result.error is None, result.error
    assert result.shown is None, "a client that read nothing was recorded as having read an empty field"


# -- the judgement ------------------------------------------------------------


def test_a_field_that_shows_the_text_is_verified() -> None:
    decision = parse(ASKED)
    assert decision is not None
    engine = brain(Provider([[]]), ShowingSink("the code 4471"))
    outcome = engine._outcome_typed(SimpleNamespace(shown="the code 4471"), decision, "sent type")
    assert outcome.ok and outcome.verified, outcome
    assert outcome.counts, "the one lane that observed its effect did not count"
    assert outcome.shown == "the code 4471", outcome.shown


def test_a_field_that_shows_something_else_is_a_failure_not_a_guess() -> None:
    decision = parse(ASKED)
    assert decision is not None
    engine = brain(Provider([[]]), ShowingSink("the code 447"))
    outcome = engine._outcome_typed(SimpleNamespace(shown="the code 447"), decision, "sent type")
    assert not outcome.ok, "the field did not show the text and the line was called a success"
    assert not outcome.verified, outcome
    # The value is compared, never quoted: a field can hold a password.
    assert "447" not in outcome.detail, outcome.detail


def test_no_read_back_leaves_the_line_sent_and_unverified() -> None:
    decision = parse(ASKED)
    assert decision is not None
    engine = brain(Provider([[]]), ShowingSink(None))
    outcome = engine._outcome_typed(SimpleNamespace(shown=None), decision, "sent type")
    assert outcome.ok, outcome
    assert not outcome.verified, "an acknowledgement with nothing read back was called verified"
    assert not outcome.counts, outcome


# -- the done check -----------------------------------------------------------


def test_the_done_is_refused_when_the_field_did_not_hold_the_text() -> None:
    step = Step(1, "type the code", True, True, typed="the code 4471", shown="the code 447")
    assert unverified_typing('type "the code 4471"', [step]) is not None, "the field contradicted the claim"
    held = Step(1, "type the code", True, True, typed="the code 4471", shown="the code 4471")
    assert unverified_typing('type "the code 4471"', [held]) is None


def test_a_run_that_typed_the_asked_text_into_a_field_that_did_not_show_it_is_not_done() -> None:
    """The model typed the right words and the field did not end up holding them."""
    script = Provider([["type \"the code 4471\""], ['done "typed it"'], ['done "typed it"']])
    result = asyncio.run(brain(script, ShowingSink("the code 447"), check_off=True).run('type "the code 4471"'))
    assert result.status != "done", f"the field did not hold the text and the task read as done: {result}"


def test_a_run_whose_field_holds_the_asked_text_is_done() -> None:
    """The other half: the same run, with the field agreeing, finishes."""
    script = Provider([["type \"the code 4471\""], ['done "typed it"']])
    result = asyncio.run(brain(script, ShowingSink("the code 4471"), check_off=True).run('type "the code 4471"'))
    assert result.status == "done", result


def test_unreadable_wire_result_stops_the_run_without_repeating_or_submitting() -> None:
    from drishti import readback

    scripted = Provider([[ASKED, ASKED, "press return"], [ASKED]])
    session = fake_session({"ok": True, "observed": readback.typing_observation(None)})
    sink = ClientSink(session, scripted=True)
    result = asyncio.run(brain(scripted, sink, check_off=True).run(ASKED))
    assert result.status == "unverified", result
    assert result.error and "could not read" in result.error
    assert session.posted_lines == [ASKED]


@pytest.mark.parametrize(("status", "verified"), [("match", True), ("differs", False), ("unreadable", False)])
def test_the_journal_keeps_the_three_read_back_outcomes(
    monkeypatch: pytest.MonkeyPatch, status: str, verified: bool
) -> None:
    from drishti import readback

    scripted = Provider([[ASKED, 'done "typed it"'], ['done "typed it"']])
    session = fake_session({"ok": True, "observed": {"read_back": status}})
    engine = brain(scripted, ClientSink(session, scripted=True), check_off=True)
    journal: list[dict[str, Any]] = []
    monkeypatch.setattr(engine, "_journal", lambda: journal.append)
    result = asyncio.run(engine.run(ASKED))
    assert len(journal) == 1
    [entry] = journal
    assert entry["sent"] is True and entry["verified"] is verified
    assert entry["action"]["read_back"] == status
    if status == "unreadable":
        assert entry["detail"] == result.error == readback.TYPING_UNREADABLE
