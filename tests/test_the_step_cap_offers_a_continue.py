"""A run that reaches the step cap says so, and the person can carry on.

The failure this file is for: the cap was six, and a run that hit it was told "say it as
smaller steps: one window, one job at a time". That sentence blames the person's phrasing
for a limit this build set, never says a limit stopped the run, and leaves them with no
way into the work that is half done. What is held down here:

* the ending names the cap, says nothing was lost, and offers the continue,
* the cap is the mode's own number - thirty in drive, twenty elsewhere,
* a bare "continue" resumes the task that stopped, with the goal it already had,
* and a continue inside an instruction is that instruction, not a resume.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

import drishti.server.session as session_module
from drishti.config import Config
from drishti.intent import CONTINUE
from drishti.server.session import Session


GOAL = "open YouTube and play the focus playlist"


def a_session(monkeypatch: Any) -> Session:
    """A session as far as admission is concerned."""
    monkeypatch.setattr(session_module, "log", lambda _line: None)
    session = Session.__new__(Session)
    session.ws = None
    session.clock = SimpleNamespace(now=lambda: 0.0)
    session.mode = "drive"
    session._history = []
    session.refused_text = None
    session.cap_stopped = ""
    session.current = None
    return session


def test_the_cap_is_the_mode_own_number() -> None:
    cfg = Config()
    assert cfg.turns_for("drive") == 30
    assert cfg.turns_for("background") == 20
    assert cfg.turns_for("guide") == 20
    assert cfg.turns_for("dry-run") == 20
    # The person's own setting still wins over the mode's default.
    assert Config(max_turns=12).turns_for("drive") == 12


def test_a_bare_continue_resumes_the_task_that_stopped(monkeypatch: Any) -> None:
    session = a_session(monkeypatch)
    session.cap_stopped = GOAL

    assert session.take_recovery("continue") == GOAL
    # The offer is spent once taken: a second continue does not silently run it again.
    assert session.take_recovery("continue") is None


@pytest.mark.parametrize("said", ["continue", "Continue.", "carry on", "keep going"])
def test_every_shape_of_a_bare_continue_resumes(monkeypatch: Any, said: str) -> None:
    session = a_session(monkeypatch)
    session.cap_stopped = GOAL
    assert said.strip().lower().rstrip(".") in {s.rstrip(".") for s in CONTINUE}
    assert session.take_recovery(said) == GOAL


def test_a_continue_inside_an_instruction_is_that_instruction(monkeypatch: Any) -> None:
    session = a_session(monkeypatch)
    session.cap_stopped = GOAL

    assert session.take_recovery("continue and open Spotify") is None
    assert session.cap_stopped == GOAL, "the offer was spent by a sentence that was not a continue"


def test_a_continue_with_nothing_to_resume_is_not_an_instruction(monkeypatch: Any) -> None:
    session = a_session(monkeypatch)
    assert session.take_recovery("continue") is None
