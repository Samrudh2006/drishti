"""The approved plan is what runs: no second ask, and no step it does not contain.

Two counts prove it. A run with a plan makes the one model call the preview made and
no more, and a run whose plan has a step that does not work stops with that sentence
instead of asking the model for a new plan.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.brain.loop import BrainConfig
from drishti.clock import SessionClock
from drishti.engine.adapter import OurBrain
from drishti.engine.safety import SafetyGate
from drishti.engine.tasks import TaskStore
from drishti.killswitch import KillSwitch
from tests.test_engine_vendored_parity import Ring, Sink

PLAN = ["click 10 20", 'type "quarterly report"', "scroll 1 2 0 300"]


class Counting:
    """A provider that answers with `reply` and counts the calls it was asked for."""

    name = "counting:test"

    def __init__(self, reply: str = 'done "finished"') -> None:
        self.calls = 0
        self.reply = reply

    def stream(self, messages: Any, images: Any = None, max_tokens: int = 600) -> Any:
        self.calls += 1

        async def answer() -> Any:
            yield self.reply

        return answer()


def brain(provider: Any, sink: Any = None) -> OurBrain:
    config = BrainConfig(dry_run=False)
    config.max_turns = 6
    return OurBrain(
        provider=provider,
        decider=None,
        ring=Ring(),
        executor=sink if sink is not None else Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=config,
    )


def test_an_approved_plan_runs_its_own_steps_and_makes_no_second_model_call() -> None:
    provider = Counting()
    sink = Sink()
    built = brain(provider, sink)
    result = asyncio.run(built.run_with_plan("write the report", PLAN))
    assert sink.seen[: len(PLAN)] == PLAN, sink.seen
    assert provider.calls == 0, f"a plan-driven run must not ask the model: {provider.calls} calls"
    assert result.status in ("done", "stuck", "stopped"), result.status


def test_the_preview_and_the_run_together_cost_one_model_call() -> None:
    provider = Counting('1. click 10 20\n2. done\n')
    built = brain(provider)
    steps = built.preview("write the report")
    assert steps and steps[0].startswith("click"), steps
    assert provider.calls == 1
    asyncio.run(built.run_with_plan("write the report", steps))
    assert provider.calls == 1, f"the run asked the model again: {provider.calls} calls"


def test_a_step_that_does_not_work_ends_the_run_instead_of_asking_for_a_new_plan() -> None:
    provider = Counting()
    sink = Sink(fails="click 10 20")
    built = brain(provider, sink)
    result = asyncio.run(built.run_with_plan("write the report", PLAN))
    assert result.status != "done", result.status
    assert "needs your approval" in (result.error or ""), result.error
    assert provider.calls == 0, f"the model was asked to route around a failed step: {provider.calls} calls"
    assert 'type "quarterly report"' not in sink.seen, "the rest of the plan must not run on a failed step"


def test_the_rest_of_the_plan_does_not_run_after_a_failed_step() -> None:
    sink = Sink(fails='type "quarterly report"')
    built = brain(Counting(), sink)
    asyncio.run(built.run_with_plan("write the report", PLAN))
    assert sink.seen == ["click 10 20"], sink.seen


def test_a_run_without_a_plan_still_asks_the_model() -> None:
    provider = Counting()
    built = brain(provider)
    asyncio.run(built.run("write the report"))
    assert provider.calls >= 1, "a run with no plan must ask the model as before"
