"""Waiting on a task without guessing a poll interval.

A client that has to know when a task ended can ask over and over, and every choice of
interval is wrong for somebody. This waits on the brain's own answers, and a deadline
that passes is an answer about the task rather than an exception about the caller.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.waiting import MAX_WAIT_S, await_task


class Brain:
    """A brain that answers task_status from a script."""

    def __init__(self, *states: str) -> None:
        self.states = list(states)
        self.calls: list[tuple[str, int]] = []

    async def call(self, op: str, **args: Any) -> dict[str, Any]:
        self.calls.append((op, int(args["id"])))
        state = self.states[min(len(self.calls) - 1, len(self.states) - 1)]
        return {"task_id": args["id"], "state": state, "title": "t", "notes": [], "origin": "user"}


async def _no_sleep(seconds: float) -> None:
    return None


def test_it_waits_until_the_task_finishes() -> None:
    brain = Brain("running", "active", "done")
    answer = asyncio.run(await_task(brain.call, 7, 60.0, sleep=_no_sleep))
    assert answer["state"] == "done"
    assert len(brain.calls) == 3, "it looks again while the task is unfinished, and stops when it ends"


def test_a_finished_task_answers_at_once() -> None:
    brain = Brain("done")
    assert asyncio.run(await_task(brain.call, 7, 60.0, sleep=_no_sleep))["state"] == "done"
    assert len(brain.calls) == 1


def test_a_deadline_that_passes_answers_with_the_status_not_an_error() -> None:
    brain = Brain("running")
    times = iter([0.0, 0.0, 0.5, 1.0, 2.0])
    answer = asyncio.run(await_task(brain.call, 7, 1.0, clock=lambda: next(times), sleep=_no_sleep))
    assert answer["state"] == "running", "where it got to, which is what the caller needed"
    assert brain.calls


def test_a_state_this_build_does_not_know_is_an_answer_not_a_wait() -> None:
    brain = Brain("archived")
    assert asyncio.run(await_task(brain.call, 7, 60.0, sleep=_no_sleep))["state"] == "archived"
    assert len(brain.calls) == 1


def test_the_wait_is_capped_however_long_the_caller_asks_for() -> None:
    brain = Brain("running")
    times = iter([0.0, MAX_WAIT_S + 1])
    asyncio.run(await_task(brain.call, 7, 3600.0, clock=lambda: next(times), sleep=_no_sleep))
    assert len(brain.calls) == 1, "the deadline is the cap, not the number the caller asked for"
