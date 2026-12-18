"""A failed line teaches this machine something, and the next task is told.

Both engines report a refused or failed line the same way, and this is what the session
does with it: one lesson per (app, verb, error code), and - when the retry worked - the
retry itself becomes the lesson, because that is the only evidence about what actually
fixes that code.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.engine.adapter import OurBrain
from drishti.engine.decide import Decision
from drishti.engine.loop import Outcome
from drishti.engine.session import SessionOurBrain
from drishti.lessons import RETRY_WORKED, Lessons


class FakeSession:
    def __init__(self, *, target: str = "Notepad", front: str = "") -> None:
        self.target_app = target
        self.state = {"frontmost_app": front} if front else {}
        self.mode = "drive"


class FakeSink:
    def __init__(self, session: FakeSession) -> None:
        self.s = session


class FakeWire:
    def __init__(self, sent: bool = True) -> None:
        self.sent = sent
        self.posted: list[Any] = []

    def post(self, decision: Any) -> tuple[bool, str]:
        self.posted.append(decision)
        return self.sent, "" if self.sent else "stopped before send"


def build(session: FakeSession | None = None, lessons: Lessons | None = None) -> SessionOurBrain:
    return SessionOurBrain(
        provider=None,
        decider=None,
        ring=None,
        gate=None,
        clock=None,
        executor=FakeSink(session or FakeSession()),
        lessons=lessons,
        config=SimpleNamespace(max_turns=3, model_call_timeout_s=30.0, model_first_token_s=20.0),
    )


def test_a_failed_line_is_written_down_with_its_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = Lessons.in_data_dir(tmp_path)
    brain = build(lessons=store)
    brain.wire = FakeWire()
    monkeypatch.setattr(OurBrain, "_execute", lambda self, decision: Outcome(False, detail="element_disabled: it is greyed out"))
    brain._execute(Decision(verb="click", x=4, y=5))
    rows = store.for_app("Notepad")
    assert len(rows) == 1
    assert rows[0].code == "element_disabled" and rows[0].verb == "click"


def test_a_retry_that_worked_is_the_lesson(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = Lessons.in_data_dir(tmp_path)
    brain = build(lessons=store)
    brain.wire = FakeWire()
    answers = [Outcome(False, detail="stale_target: it moved"), Outcome(True)]
    monkeypatch.setattr(OurBrain, "_execute", lambda self, decision: answers.pop(0))
    brain._execute(Decision(verb="click", x=4, y=5))
    rows = store.for_app("Notepad")
    assert len(rows) == 1 and rows[0].count == 1
    assert rows[0].fix == RETRY_WORKED


def test_a_retry_that_failed_again_is_kept_without_the_retry_note(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = Lessons.in_data_dir(tmp_path)
    brain = build(lessons=store)
    brain.wire = FakeWire()
    monkeypatch.setattr(OurBrain, "_execute", lambda self, decision: Outcome(False, detail="stale_target: still there"))
    brain._execute(Decision(verb="click", x=4, y=5))
    rows = store.for_app("Notepad")
    assert rows and rows[0].fix != RETRY_WORKED


def test_the_app_comes_from_the_target_then_the_front_window(tmp_path: Path) -> None:
    brain = build(FakeSession(target="Excel", front="Notepad"))
    assert brain.lesson_app() == "Excel"
    brain = build(FakeSession(target="", front="Chrome"))
    assert brain.lesson_app() == "Chrome"
    brain = build(FakeSession(target="", front=""))
    assert brain.lesson_app() == ""


def test_a_session_with_no_lessons_object_learns_nothing_and_does_not_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    brain = build()
    brain.wire = FakeWire()
    monkeypatch.setattr(OurBrain, "_execute", lambda self, decision: Outcome(False, detail="element_gone: gone"))
    result = brain._execute(Decision(verb="click", x=1, y=1))
    assert result.ok is False


def test_a_lesson_that_cannot_be_written_does_not_fail_the_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken(Lessons):
        def record(self, *args: Any, **kwargs: Any) -> Any:
            raise OSError("the disk is full")

    brain = build(lessons=Broken(tmp_path / "lessons.json"))
    brain.wire = FakeWire()
    monkeypatch.setattr(OurBrain, "_execute", lambda self, decision: Outcome(False, detail="no_ack: nothing came back"))
    result = brain._execute(Decision(verb="click", x=1, y=1))
    assert result.ok is False


def test_the_line_is_not_posted_when_the_wire_refuses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = Lessons.in_data_dir(tmp_path)
    brain = build(lessons=store)
    brain.wire = FakeWire(sent=False)
    monkeypatch.setattr(OurBrain, "_execute", lambda self, decision: Outcome(True))
    result = brain._execute(Decision(verb="click", x=1, y=1))
    assert result.ok is False
    assert store.all() == []
