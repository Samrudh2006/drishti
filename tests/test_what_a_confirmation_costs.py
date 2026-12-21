"""What a confirmation costs, as two numbers instead of one exclusion.

The spoken-turn clock used to answer a question about confirmations by refusing them:
a turn that stopped to ask was left out of the latency average, with the sentence
"that wait is the person's, not the product's" standing in for a measurement. The
sentence is right about the wait a person owns. It is not right about everything that
happens after the answer: the answer to the client carrying the line out is the
product's own time, and a yes that needs a fresh plan shows up there as a whole
planning segment.

So the turn now records `question` and `answered`, and reads two numbers from them:

* `confirmation_ms` - the question to the answer. The person's, and it stays out of
  the average; the turn is still refused for the reason it always was.
* `after_yes_ms` - the answer to the client carrying the line out. The product's.

The second number is what decides whether the confirmation work is a latency change at
all, so it is measured before anything about the ask is changed.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import pytest

from drishti import spoken
from drishti.engine import confirmwire
from drishti.engine.commands import Command
from drishti.engine.safety import Verdict


def a_turn(**over: float | None) -> spoken.Turn:
    turn = spoken.Turn(lane="planned", style="english", recogniser="whisper:small", model="llamacpp:qwen2.5-0.5b")
    marks: dict[str, float | None] = {
        "heard_end": 100.000,
        "recognised": 100.400,
        "routed": 100.410,
        "asked": 100.450,
        "planned": 101.250,
        "sent": 101.252,
        "executed": 101.255,
    }
    marks.update(over)
    for name, at in marks.items():
        if at is not None:
            turn.mark(name, float(at))
    return turn


def test_the_wait_the_person_owned_is_its_own_number() -> None:
    turn = a_turn(question=101.000, answered=103.500)
    turn.confirmed = True
    turn.answer = "yes"
    assert turn.confirmation() == pytest.approx(2500.0)


def test_what_the_yes_cost_the_product_is_a_second_number() -> None:
    """A yes that lets the line run costs the transport; a yes that needs a plan costs more."""
    quick = a_turn(question=101.000, answered=101.100, executed=101.110)
    assert quick.after_yes() == pytest.approx(10.0)
    slow = a_turn(question=101.000, answered=101.100, executed=102.900)
    assert slow.after_yes() == pytest.approx(1800.0)


def test_a_turn_that_never_asked_has_neither_number() -> None:
    turn = a_turn()
    assert turn.confirmation() is None
    assert turn.after_yes() is None
    assert turn.answer == ""


def test_the_ask_does_not_move_the_total_or_enter_the_average() -> None:
    plain = a_turn()
    asked = a_turn(question=101.000, answered=103.500)
    asked.confirmed = True
    assert asked.total() == plain.total(), "the ask is not part of the turn's own clock"
    assert "confirmation" not in asked.segments()
    assert "confirmation" in asked.problem(), "the turn is still refused, as it was"


def test_the_json_line_carries_the_ask() -> None:
    turn = a_turn(question=101.000, answered=103.500, executed=103.520)
    turn.confirmed = True
    turn.answer = "no"
    line = turn.record()
    assert line["confirmation_ms"] == pytest.approx(2500.0)
    assert line["after_yes_ms"] == pytest.approx(20.0)
    assert line["answer"] == "no"
    assert set(line["ask_marks"]) == {"question", "answered"}


@dataclass
class Reply:
    payload: dict[str, Any]


class StubSession:
    """Enough of a session to drive the one function that puts the question."""

    def __init__(self, answer: Any, now: float = 50.0) -> None:
        self.ws = object()
        self.displays = {0: object()}
        self.capabilities: tuple[str, ...] = ()
        self.cmd_id = "cmd-1"
        self.stopping = False
        self.same_machine = False
        self.last_answer_how = "none"
        self.last_confirm_id = ""
        self.spoken = a_turn()
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.labels: list[str] = []
        self._answer = answer
        self._now = now

    @property
    def clock(self) -> Any:
        return type("Clock", (), {"now": staticmethod(lambda: self._now)})()

    async def request(self, key: str, kind: str, window: float, **fields: Any) -> Any:
        self.asked.append((kind, fields))
        return self._answer

    async def label(self, text: str) -> None:
        self.labels.append(text)


def ask(session: StubSession) -> bool:
    cmd = Command(verb="press", args={"key": "enter"}, raw="press enter")
    verdict = Verdict(action="confirm", reason="that line sends the message", code="SEND_CONFIRM")
    return asyncio.run(confirmwire.ask(session, cmd, verdict, set()))


def test_a_question_puts_both_marks_on_the_turn() -> None:
    session = StubSession({"approved": True})
    assert ask(session) is True
    assert "question" in session.spoken.marks
    assert "answered" in session.spoken.marks
    assert session.spoken.answer == "yes"
    assert session.asked and session.asked[0][0] == "confirm.request"


def test_a_no_is_recorded_as_a_no() -> None:
    session = StubSession({"approved": False})
    assert ask(session) is False
    assert session.spoken.answer == "no"
    assert session.spoken.confirmation() is not None


def test_an_unanswered_question_is_a_no_and_still_marks_the_answer() -> None:
    session = StubSession(None)
    assert ask(session) is False
    assert session.spoken.answer == "no"
    assert session.spoken.confirmation() is not None, "the wait still happened, even unanswered"


def test_a_client_that_cannot_show_the_question_marks_nothing() -> None:
    session = StubSession({"approved": True})
    session.ws = None
    assert ask(session) is False
    assert "question" not in session.spoken.marks, "nothing was asked, so there is nothing to time"
    assert "answered" not in session.spoken.marks
    assert session.spoken.answer == ""
