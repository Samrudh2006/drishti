"""A plan's acting steps must reach the client, or the task is not done.

The page frames caught this one: the pill said "done 'typed the first line'" over
an empty Notepad, and the client had received one line - the open - and nothing
after it. A task that reports done while a step it planned never went anywhere is
a claim to the user's face, so it is an error here, not a completion.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from vendored.server.session import Session


class Tasks:
    """The notes the session writes, kept so a test can read them."""

    def __init__(self) -> None:
        self.notes: list[tuple[str, Any]] = []

    def note(self, text: str, task_id: Any = None) -> None:
        self.notes.append((text, task_id))


def session() -> Any:
    s = object.__new__(Session)
    s.plan_refusals = []
    s.tasks = Tasks()
    return s


def test_a_done_task_whose_plan_posted_no_line_is_an_error() -> None:
    s = session()
    brain = SimpleNamespace(confirmed=[])
    result = SimpleNamespace(status="done", summary="typed the first line")
    out = s._plan_ran(result, ['type "release notes, first draft"', 'done "typed the first line"'], 0, 0, brain, 7)
    assert out.status == "error"
    assert "none of them reached the client" in out.summary
    assert s.tasks.notes and s.tasks.notes[0][1] == 7


def test_a_done_task_whose_acting_step_reached_the_client_stays_done() -> None:
    s = session()
    brain = SimpleNamespace(confirmed=['type "release notes, first draft" (ok)'])
    result = SimpleNamespace(status="done", summary="typed the first line")
    out = s._plan_ran(result, ['type "release notes, first draft"', 'done "typed the first line"'], 0, 0, brain, 7)
    assert out is result


def test_a_line_refused_for_plan_approval_fails_the_task() -> None:
    s = session()
    s.plan_refusals.append({"line": 'type "release notes, first draft"', "task": 7})
    brain = SimpleNamespace(confirmed=[])
    result = SimpleNamespace(status="done", summary="typed the first line")
    out = s._plan_ran(result, ['type "release notes, first draft"'], 0, 0, brain, 7)
    assert out.status == "error"
    assert "not sent, waiting for approval" in out.summary
    assert 'type "release notes, first draft"' in out.summary


def test_a_plan_of_only_non_acting_steps_can_still_be_done() -> None:
    s = session()
    brain = SimpleNamespace(confirmed=[])
    result = SimpleNamespace(status="done", summary="said it")
    out = s._plan_ran(result, ['say "hello"', 'done "said it"'], 0, 0, brain, 7)
    assert out is result


def test_a_run_that_already_failed_keeps_its_own_failure() -> None:
    s = session()
    brain = SimpleNamespace(confirmed=[])
    result = SimpleNamespace(status="timeout", summary="")
    out = s._plan_ran(result, ['type "x"'], 0, 0, brain, 7)
    assert out is result and out.status == "timeout"
