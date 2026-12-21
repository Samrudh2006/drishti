"""A page whose connection has dropped says so, in words a person can act on.

Measured on 20 December 2026: with the client's socket to the brain gone, the page kept
`consent: {"needed": false}` and the first-task step kept saying "The task session is
still starting." - a sentence that expires, about a cause that had already stopped being
true. Nothing on the page said the connection was gone, and nothing said what to do.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from drishti.client.setup import LINK_DROPPED, TASK_STEP, link_state, steps, task_state


@dataclass
class _Report:
    """The parts of the client's report the page reads."""

    tasks: list[dict[str, Any]] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    closed: str = ""


@dataclass
class _Model:
    ready: bool = True
    label: str = "your local model"
    detail: str = ""


def _evidence(task: dict[str, Any], mode: str = "dry-run") -> str:
    return next(step.evidence for step in steps(_Model(), task, mode) if step.key == TASK_STEP)


def test_a_dropped_connection_is_not_reported_as_still_starting() -> None:
    task = task_state(_Report(closed="closed: ConnectionClosedError: no close frame received"))
    assert link_state(task) == {"connected": False, "why": LINK_DROPPED}
    assert _evidence(task) == LINK_DROPPED, "a page with no connection still told the person it was starting"
    assert "starting" not in _evidence(task).lower()


def test_a_brain_that_hung_up_is_the_same_answer() -> None:
    task = task_state(_Report(closed="the brain closed the session"))
    assert link_state(task)["connected"] is False
    assert _evidence(task) == LINK_DROPPED


def test_a_live_session_keeps_its_own_words() -> None:
    task = task_state(_Report())
    assert link_state(task) == {"connected": True, "why": ""}
    assert _evidence(task) == "No request has finished yet."


def test_a_request_that_worked_outranks_the_ending() -> None:
    """A finished task stays finished: the sentence is for the case with nothing to show."""
    report = _Report(tasks=[{"task_id": 1, "title": "type hello", "state": "done"}], closed="closed: ConnectionClosedError")
    task = task_state(report)
    assert _evidence(task) == 'did "type hello"'
    assert link_state(task)["connected"] is False
