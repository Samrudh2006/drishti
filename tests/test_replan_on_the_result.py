"""The reason a line failed travels on the result that produced it.

A refusal the planner could route around - the screen moved under the plan, the control
it named is gone - used to be judged by a rule applied to every failure in the loop. The
line's own producer knows why it failed, so the result says it: `replan` and the one
sentence the planner reads next turn. The loop consumes that sentence instead of
composing a second opinion about a reason that is already known.
"""

from __future__ import annotations

from typing import Any

from drishti.clock import SessionClock
from drishti.engine.adapter import OurBrain
from drishti.engine.decide import parse
from drishti.engine.loop import EngineLoop, Outcome
from drishti.engine.safety import SafetyGate
from drishti.engine.tasks import TaskStore
from drishti.killswitch import KillSwitch

from tests.test_engine_loop import Frames, changed, decision


def loop_with(outcomes: dict[str, Outcome], script: list[list[Any]]) -> tuple[EngineLoop, list[str]]:
    turns = list(script)
    executed: list[str] = []

    def decide(frame: Any, task: str, said: Any, turn: Any = None) -> list[Any]:
        return turns.pop(0) if turns else [decision('done "finished"')]

    def execute(item: Any) -> Outcome:
        raw = item.raw or item.summary()
        executed.append(raw)
        return outcomes.get(raw, Outcome(True, verified=True))

    return (
        EngineLoop(capture=Frames([changed()] * 40), decide=decide, execute=execute),
        executed,
    )


def test_a_result_that_says_replan_is_consumed_as_it_stands() -> None:
    note = "the screen changed before that line was sent. Look at it again and choose another route."
    engine, executed = loop_with(
        {"click 10 20": Outcome(False, detail="stale", refused=True, replan=True, note=note)},
        [[decision("click 10 20"), decision("click 30 40")], [decision('done "done"')]],
    )
    run = engine.run("press the button")
    assert run.repairs == 1, run
    assert note in run.said, run.said
    assert run.stopped != "step failed", "a failure the planner could route around ended the task"
    assert executed == ["click 10 20"], "the rest of a plan written on a line that failed was still run"


def test_a_result_that_says_replan_with_no_words_still_names_the_line() -> None:
    engine, _ = loop_with(
        {"click 10 20": Outcome(False, detail="the control is gone", replan=True)},
        [[decision("click 10 20")], [decision('done "done"')]],
    )
    run = engine.run("press the button")
    assert run.repairs == 1, run
    assert any("the control is gone" in line and "another route" in line for line in run.said), run.said


def test_a_plain_failure_still_ends_the_task() -> None:
    engine, _ = loop_with(
        {"click 10 20": Outcome(False, detail="the client refused it")},
        [[decision("click 10 20")], [decision('done "done"')]],
    )
    run = engine.run("press the button")
    assert run.stopped == "step failed", run.stopped
    assert run.detail == "the client refused it"


# -- the producer -------------------------------------------------------------


def test_an_element_that_is_not_on_screen_any_more_says_replan() -> None:
    """The adapter decides it at the line, not the loop at the failure."""
    engine = OurBrain(
        provider=object(),
        decider=None,
        ring=object(),
        executor=object(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=None,
        printer=lambda message: None,
    )
    parsed = parse("click #7")
    assert parsed is not None
    outcome = engine._execute_on_element(parsed)
    assert not outcome.ok, outcome
    assert outcome.replan, "a control that is gone is a failure the planner can route around"
    assert "another route" in outcome.note, outcome.note
