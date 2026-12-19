"""A model call is bounded, and a call that never answers ends the task with a reason.

A task on the Windows runner started, logged `engine: task starts`, made no model
call, emitted no error and stayed `active` until the harness gave up. The loop was
blocked inside the provider read with nothing timing it out, so the person watching
would have seen a pill that looked alive and a task that never ended. This is the
bound that ends it, and the sentence they read.
"""

from __future__ import annotations

import asyncio
import time

from drishti.brain.loop import BrainConfig
from drishti.clock import SessionClock
from drishti.engine.adapter import OurBrain
from drishti.engine.safety import SafetyGate
from drishti.engine.tasks import TaskStore
from drishti.killswitch import KillSwitch
from tests.test_engine_vendored_parity import Ring, Sink


class Silent:
    """A provider that accepts the call and never yields a token."""

    name = "silent:test"

    def stream(self, messages, images=None, max_tokens=600):
        async def never():
            await asyncio.sleep(3600)
            yield ""

        return never()


class SlowFirst:
    """A provider that answers, but only after the first-token bound."""

    name = "slow:test"

    def __init__(self, delay: float) -> None:
        self.delay = delay

    def stream(self, messages, images=None, max_tokens=600):
        async def late():
            await asyncio.sleep(self.delay)
            yield 'done "finished"\n'

        return late()


def _brain(provider, *, first: float, total: float) -> OurBrain:
    config = BrainConfig(dry_run=False)
    config.model_first_token_s = first
    config.model_call_timeout_s = total
    return OurBrain(
        provider=provider,
        decider=None,
        ring=Ring(),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=config,
    )


def test_a_model_that_never_answers_ends_the_task_with_a_sentence() -> None:
    brain = _brain(Silent(), first=0.2, total=0.4)
    started = time.monotonic()
    result = asyncio.run(brain.run("open the editor"))
    took = time.monotonic() - started

    # "timeout", not "stuck", and the word is the product's: a model that never
    # answered has its own fix (try again, or pick another model), where "stuck"
    # appends the screen's advice - "say it again with the window open on the control
    # you want" - for a step the model never reached. 366cc390 made that the status
    # and tests/test_failure_sentences.py pins it; this test still expected the old
    # word, so it read as a regression in the engine when the engine was right.
    assert result.status == "timeout", result
    assert "did not answer in time" in (result.error or ""), result.error
    assert "Try again" in (result.error or ""), "the sentence has to be actionable"
    assert took < 5.0, f"the bound did not fire: {took:.1f}s"


def test_a_model_that_answers_after_the_first_token_bound_still_ends_the_task() -> None:
    brain = _brain(SlowFirst(0.6), first=0.2, total=2.0)
    result = asyncio.run(brain.run("open the editor"))
    assert result.status == "timeout", result
    assert "did not start answering" in (result.error or ""), result.error
