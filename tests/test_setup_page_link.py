"""A page whose connection has dropped says so, in words a person can act on.

Measured on 20 December 2026: with the client's socket to the brain gone, the page kept
`consent: {"needed": false}` and the first-task step kept saying "The task session is
still starting." - a sentence that expires, about a cause that had already stopped being
true. Nothing on the page said the connection was gone, and nothing said what to do.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from drishti.client.setup import LINK_DROPPED, TASK_STEP, SetupServer, link_state, steps, task_state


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


def test_a_chord_that_is_not_installed_is_said_on_the_page(tmp_path) -> None:
    """A hook Windows refused is the whole product not working, and the page is where a
    person is told to press it.

    The client knew the chord was not installed and said so only in a log line, while the
    page kept telling the person "Hold these three keys" and the keys did nothing. The two
    ways in that do work - the eye, and another chord from the card - are named in the
    sentence, because a failure with no way out is a wall.
    """
    server = SetupServer(hotkey_live=lambda: {"installed": False, "why": "Windows error 5"})
    try:
        live = server.state()["hotkey_live"]
    finally:
        server.stop()
    assert live["installed"] is False
    assert "not working on this machine" in live["sentence"]
    assert "Click the eye" in live["sentence"]
    assert "another chord" in live["sentence"]


def test_a_chord_that_is_installed_says_nothing(tmp_path) -> None:
    server = SetupServer(hotkey_live=lambda: {"installed": True, "why": ""})
    try:
        live = server.state()["hotkey_live"]
    finally:
        server.stop()
    assert live["installed"] is True
    assert live["sentence"] == ""


def test_a_launch_with_no_hook_claims_nothing(tmp_path) -> None:
    """--unattended installs no chord; the page must not say it failed."""
    server = SetupServer()
    try:
        live = server.state()["hotkey_live"]
    finally:
        server.stop()
    assert live["installed"] is None
    assert live["sentence"] == ""


def test_the_page_reads_the_hotkey_reading_and_names_the_way_in() -> None:
    from drishti.client import setup_page

    assert "hotkey_live" in setup_page.PAGE
    assert "Click the eye" in setup_page.PAGE
