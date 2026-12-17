"""An acknowledgement is not an effect, so it cannot make a task look finished.

A dry-run client answers every line with `ok` and the words "would run ...", and
posts no input. `inspect` draws a rectangle on the overlay and `task` writes to
the task list; neither touches the app. Counted as verified actions, any of them
can carry a task to `done` having changed nothing, which is the same false
success as a keystroke that pressed no button.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any


from drishti.act.executor import ExecResult  # noqa: E402
from drishti.clock import SessionClock  # noqa: E402
from drishti.engine.adapter import OurBrain  # noqa: E402
from drishti.engine.safety import SafetyGate  # noqa: E402
from drishti.engine.sink import ClientSink  # noqa: E402
from drishti.engine.tasks import TaskStore  # noqa: E402
from drishti.killswitch import KillSwitch  # noqa: E402

from tests.test_engine_vendored_parity import BrainConfig, Provider, Ring, Sink  # noqa: E402


class PlannedSink(Sink):
    """A sink answering the way a dry-run client does: accepted, nothing carried out."""

    async def execute(self, cmd: Any, frame: Any = None) -> Any:
        self.seen.append(cmd.summary())
        return ExecResult(command=cmd, planned=True)


def brain(lines: list[str], sink: Any) -> OurBrain:
    return OurBrain(
        provider=Provider([lines]),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=4, early_done_threshold=None),
        printer=lambda message: None,
    )


def brain_with(script: Any, sink: Any) -> OurBrain:
    """The same brain, with a scripted provider of several turns."""
    return OurBrain(
        provider=script,
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=4, early_done_threshold=None),
        printer=lambda message: None,
    )


def test_a_dry_run_line_never_reads_as_a_finished_task() -> None:
    sink = PlannedSink()
    result = asyncio.run(brain(["click 10 20", 'done "clicked it"'], sink).run("click the button"))
    assert sink.seen == ["click 10 20"], "the line was still sent"
    assert result.status != "done", f"a planned line made the task read as done: {result}"
    # The claim is kept, marked as unverified: that is how the History note reads
    # "Not verified: <claim>" and how the person sees it was not marked done. It is
    # never the summary of a finished task.
    assert result.status == "unverified", result
    from drishti.server.session import failure_note

    assert failure_note(result, "") == "Not verified: clicked it", failure_note(result, "")


def test_a_planned_step_is_not_counted_and_says_so() -> None:
    from drishti.engine.loop import Step

    step = Step(1, "click 10 20", True, False, "planned, not sent (sent click)")
    assert not step.counts
    assert "unverified" in step.line()


def test_inspect_is_sent_but_is_not_an_action() -> None:
    sink = Sink()
    result = asyncio.run(brain(["inspect 300 400 700 400", 'done "looked"'], sink).run("look at that"))
    assert sink.seen == ["inspect 300 400 700 400"], "the rectangle is still drawn"
    assert result.status != "done", f"an inspect rectangle finished a task: {result}"


def test_the_sink_marks_a_dry_run_answer_as_planned() -> None:
    """The client's ok for a line it only planned is not an effect."""
    from drishti.engine.commands import parse_line

    async def emit(*args: Any, **kwargs: Any) -> None:
        return None

    async def request(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"ok": True, "at": None}

    session = SimpleNamespace(
        mode="dry-run",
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
    sink = ClientSink(session)
    cmd = parse_line("click 10 20")
    assert not isinstance(cmd, str), cmd
    result = asyncio.run(sink.execute(cmd, Ring().newest()))
    assert result.error is None, result.error
    assert result.planned is True, "a dry-run acknowledgement was reported as an effect"


def test_the_same_click_twice_on_an_empty_point_is_not_a_finished_task() -> None:
    """The click lands on nothing, the client answers ok twice, and nothing moves.

    Acknowledged is not done. The ring hands back the same frame, so the check cannot
    say the screen changed, and a run that claims done over that must end unverified -
    otherwise an ok is all it takes to look finished.
    """
    sink = Sink()
    script = Provider([["click 400 300"], ["click 400 300"], ['done "clicked it"']])
    result = asyncio.run(brain_with(script, sink).run("click the empty spot"))

    assert sink.seen == ["click 400 300", "click 400 300"], sink.seen
    assert result.status != "done", f"two acknowledged clicks that moved nothing finished the task: {result}"
    assert result.status == "unverified", result


def test_a_say_only_instruction_is_not_a_finished_task() -> None:
    """Saying something is not doing something: a task whose only lines are `say`
    has no effect behind it, so the done over it cannot be a done."""
    sink = Sink()
    script = Provider([['say "hello there"'], ['done "said it"']])
    result = asyncio.run(brain_with(script, sink).run("say hello there"))

    assert sink.seen == [], "a say is not a client action"
    assert result.status != "done", f"a say-only task finished as done: {result}"

def test_a_lane_that_observes_nothing_never_ends_done() -> None:
    """No frame check and no verdict: an acknowledgement is all there is.

    With done_needs_change off, the adapter installs neither the frame change check nor
    the table verdict (adapter.py:945-962), so a done would rest on the client's ok for
    the lines and nothing else. A dry run that never sent anything planned; it did not
    do the work, and the run must say so.
    """
    sink = PlannedSink()
    engine = OurBrain(
        provider=Provider([["click 10 20", 'done "clicked it"']]),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(
            dry_run=True, verify_done=False, done_needs_change=False, max_turns=4, early_done_threshold=None
        ),
        printer=lambda message: None,
    )
    result = asyncio.run(engine.run("click the button"))

    assert sink.seen == ["click 10 20"], "the line was still sent"
    assert result.status != "done", f"a lane that observed nothing reported the work as done: {result}"
    assert result.status == "planned", result

def test_a_lane_with_the_check_off_takes_the_done() -> None:
    """The other half: lines really were carried out, but nothing watched the screen.

    With `done_needs_change` off the person has chosen the old behaviour: the client
    carried the lines out, and that acknowledgement is the evidence the setting
    chooses, so the run finishes as done. What it must not do is claim a verdict it
    never took - the default has the check on, and tests/test_done_needs_a_change.py
    holds that side, where a done the screen does not support is refused.

    An earlier version of this rule renamed every carried-out run in this lane
    "unverified", which made the setting mean "no task can ever finish". A setting a
    person chooses means what it says.
    """
    sink = Sink()
    engine = OurBrain(
        provider=Provider([["click 10 20", 'done "clicked it"']]),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(
            dry_run=False, verify_done=False, done_needs_change=False, max_turns=4, early_done_threshold=None
        ),
        printer=lambda message: None,
    )
    result = asyncio.run(engine.run("click the button"))

    assert sink.seen == ["click 10 20"], "the line was sent"
    assert result.status == "done", result
    assert result.summary == "clicked it"


def test_the_client_carrying_a_line_out_is_sent_and_not_verified() -> None:
    """The other answer the same lane gives: the client really posted the input.

    `ok` is still only the acknowledgement. It says the input was posted, not that
    the screen changed, and this lane watches nothing else, so the step is sent and
    not counted and the trace says "sent". Reporting it as verified is how a run's
    own trace came to read "ok" over a step nothing had checked; the effect is judged
    where it can be, by the change check at done.
    """
    from drishti.act.executor import ExecResult
    from drishti.engine.commands import parse_line

    cmd = parse_line("click 10 20")
    assert not isinstance(cmd, str), cmd
    outcome = brain(["click 10 20"], Sink())._outcome(ExecResult(command=cmd), "sent click")
    assert outcome.ok and outcome.sent, outcome
    assert not outcome.verified, "the client's acknowledgement was reported as an effect"
    assert not outcome.counts, outcome
