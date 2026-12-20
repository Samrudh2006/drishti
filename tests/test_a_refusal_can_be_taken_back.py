"""A refusal can be taken back, because the classifier will be wrong again.

`intent.lane` decides whether a sentence is work, talk, or text to keep, and when it
says "text to keep" the model is never asked - the session says one sentence and creates
nothing. That verdict has no argument built into it, and a verb list will never be
complete, so the refusal says how to overrule it and these tests hold both halves:

* the sentence tells the person the shape that works,
* `do it` on the very next turn runs the refused instruction unchanged,
* and `do it: <anything>` is a task at any time, with or without a refusal before it.

The safety of the follow-up is the condition, not the phrase: `do it` answers a dictation
refusal and nothing else, so the same words after "want me to press Save?" stay the
confirmation they always were.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

import drishti.server.session as session_module
from drishti.server.session import Session


NOTE = (
    "keep this note, the meeting moved to Thursday and the room is the small one on the "
    "second floor by the stairs, and the person to ask is the one who ran the last review"
)


def a_session(monkeypatch: Any) -> tuple[Session, list[str]]:
    """A session as far as admission is concerned, with the sentences it says kept."""
    said: list[str] = []
    monkeypatch.setattr(session_module, "log", said.append)
    session = Session.__new__(Session)
    session.ws = None
    session.clock = SimpleNamespace(now=lambda: 0.0)
    session.mode = "dry-run"
    session._history = []
    session.refused_text = None
    session.current = None
    return session, said


def test_a_dictation_refusal_says_how_to_take_it_back(monkeypatch: Any) -> None:
    session, said = a_session(monkeypatch)

    assert asyncio.run(session.converse(NOTE)) is True

    assert said, "the refusal was not said at all"
    spoken = said[-1].split(": ", 1)[-1]
    assert spoken.startswith("That sounded like text to keep rather than a task, so I have not acted on it."), spoken
    assert "Say 'do it'" in spoken, f"the refusal does not say how to overrule it: {spoken}"
    assert session.refused_text == NOTE, "the refused instruction was not kept for the next turn"


def test_do_it_runs_the_refused_instruction_unchanged(monkeypatch: Any) -> None:
    session, _said = a_session(monkeypatch)
    asyncio.run(session.converse(NOTE))

    assert session.take_recovery("do it") == NOTE
    assert session.take_recovery("do it") is None, "the same refusal was taken back twice"


@pytest.mark.parametrize("said", ["do it", "do it.", "that was a task", "that's a task", "no, do it", "it was a task"])
def test_every_shape_of_taking_it_back_works(monkeypatch: Any, said: str) -> None:
    session, _said = a_session(monkeypatch)
    asyncio.run(session.converse(NOTE))

    assert session.take_recovery(said) == NOTE


def test_do_it_after_something_else_is_not_the_refusal(monkeypatch: Any) -> None:
    """The condition is the whole safety of it: a confirmation is not a recovery."""
    session, _said = a_session(monkeypatch)
    asyncio.run(session.converse(NOTE))
    asyncio.run(session.converse("what can you do?"))

    assert session.take_recovery("do it") is None, "do it was taken as a recovery after an unrelated answer"


def test_do_it_with_nothing_refused_before_it_is_nothing(monkeypatch: Any) -> None:
    session, _said = a_session(monkeypatch)

    assert session.take_recovery("do it") is None


def test_the_prefix_is_a_task_with_or_without_a_refusal(monkeypatch: Any) -> None:
    session, _said = a_session(monkeypatch)

    assert session.take_recovery("do it: change app.py so that total handles an empty list") == (
        "change app.py so that total handles an empty list"
    )
    assert session.take_recovery("as a task: open Notepad") == "open Notepad"


def test_a_prefix_with_nothing_after_it_is_not_a_task(monkeypatch: Any) -> None:
    session, _said = a_session(monkeypatch)

    assert session.take_recovery("do it:") is None
