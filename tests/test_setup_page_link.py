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
    page kept telling the person "Hold these three keys" and the keys did nothing. The way in
    that does work - the eye - is named in the sentence, because a failure with no way out is
    a wall.

    It no longer offers another chord, and that is a correction rather than a regression: both
    presets are read by the one low-level keyboard hook in `hotkey.py`, so a hook Windows
    refused is a hook for the double tap as well, and the card used to offer a choice that
    could not work. The cause goes in the sentence too - the number is the difference between
    a policy on this machine and a bug of ours.
    """
    server = SetupServer(hotkey_live=lambda: {"installed": False, "why": "the keyboard hook could not be installed (Windows error 5)"})
    try:
        live = server.state()["hotkey_live"]
    finally:
        server.stop()
    assert live["installed"] is False
    assert "No key calls Drishti on this machine" in live["sentence"], live["sentence"]
    assert "Click the eye" in live["sentence"]
    assert "Windows error 5" in live["sentence"], live["sentence"]
    assert "another chord" not in live["sentence"], "a chord that the same missing hook would carry"
    assert "double-tap" in live["sentence"]
    assert "registered either" in live["sentence"], "both ways were refused, and the card says so"
    assert live["choosable"] is False


def test_a_chord_that_is_installed_says_nothing(tmp_path) -> None:
    server = SetupServer(hotkey_live=lambda: {"installed": True, "why": ""})
    try:
        live = server.state()["hotkey_live"]
    finally:
        server.stop()
    assert live["installed"] is True
    assert live["sentence"] == ""
    # The choice stays: with the hook installed, another preset is a preset that works.
    assert live["choosable"] is True


def test_a_chord_registered_without_a_hook_is_the_keys_the_card_draws(tmp_path) -> None:
    """The double tap needs the hook Windows refused; the chord is registered instead.

    The card must draw the keys that work. A page still showing the double tap would be
    telling the person to tap twice for a hotkey that is listening for three keys, which is
    the same deaf product one screen further on.
    """
    server = SetupServer(
        hotkey_live=lambda: {
            "installed": True,
            "why": "the keyboard hook could not be installed (Windows error 5)",
            "route": "registerhotkey",
            "live": "ctrl+alt+space",
        }
    )
    server.cfg = type("Cfg", (), {"hotkey": "double-ctrl"})()
    try:
        live = server.hotkey_live()
    finally:
        server.stop()
    assert live["installed"] is True
    assert "Windows error 5" in live["sentence"], live["sentence"]
    assert "Ctrl + Alt + Space" in live["sentence"], live["sentence"]
    assert "double-tap needs a keyboard hook" in live["sentence"], live["sentence"]
    assert live["choosable"] is False, "a tap that cannot work was offered again"


def test_a_chord_registered_without_a_hook_says_nothing_when_it_is_the_one_chosen(tmp_path) -> None:
    """The default chord, registered with Windows itself, is a working way in: no caveat."""
    server = SetupServer(
        hotkey_live=lambda: {
            "installed": True,
            "why": "the keyboard hook could not be installed (Windows error 5)",
            "route": "registerhotkey",
            "live": "ctrl+alt+space",
        }
    )
    try:
        live = server.hotkey_live()
    finally:
        server.stop()
    assert live["installed"] is True
    assert live["sentence"] == "", live["sentence"]
    assert live["choosable"] is True


def test_a_launch_with_no_hook_claims_nothing(tmp_path) -> None:
    """--unattended installs no chord; the page must not say it failed."""
    server = SetupServer()
    try:
        live = server.state()["hotkey_live"]
    finally:
        server.stop()
    assert live["installed"] is None
    assert live["sentence"] == ""
    assert live["choosable"] is True


def test_the_page_reads_the_hotkey_reading_and_names_the_way_in() -> None:
    from drishti.client import setup_page

    assert "hotkey_live" in setup_page.PAGE
    assert "Click the eye" in setup_page.PAGE


def test_the_brain_trouble_branch_paints_before_it_prints() -> None:
    """The wiring, not the behaviour: the catch that ends a run must reach the panel.

    A behaviour test would have to drive the whole client into a dead socket, which is the
    run that takes a Windows desktop. This holds the one line that matters - the sentence is
    painted on the panel, and the console is only the fallback when there is no panel - so
    removing it fails here rather than in a person's evening.
    """
    import inspect

    from drishti.client import __main__ as entry

    source = inspect.getsource(entry._main_locked)
    branch = source.split("except trouble.BrainTrouble as exc:", 1)[1].split("except trouble.Refused", 1)[0]
    assert "_report_failure(icon" in branch, "a brain that cannot be reached is back to a console line"
    assert branch.index("_report_failure") < branch.index("trouble.say"), "the console is tried before the panel"


def test_a_brain_that_cannot_be_reached_is_said_on_the_panel(monkeypatch) -> None:
    """A console line is not a message to somebody who double-clicked an exe.

    The installed client printed "the brain did not answer at ws://127.0.0.1:8765/v1/session
    after 3 attempts (...); start it with `drishti serve` and check the address" and exited.
    A person saw an eye that did nothing. The sentence is written for them, so it goes where
    they are looking.
    """
    from drishti.client import __main__ as entry
    from drishti.client import trouble

    said: list[str] = []

    class Icon:
        def say(self, sentence: str) -> bool:
            said.append(sentence)
            return True

    monkeypatch.setattr(entry.time, "sleep", lambda _s: None)
    entry._report_failure(Icon(), "the brain did not answer")
    assert said == ["the brain did not answer"]
    assert trouble.SERVE in trouble.missing("ws://127.0.0.1:8765/v1/session", 3, None).sentence
