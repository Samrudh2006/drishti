"""A confirmation answered end to end: a yes, a no, silence, and a late yes.

No person has ever answered a confirmation in this build - every run so far was on a
runner with nobody there, and the line is refused rather than clicked, which is right
and is not the same thing as the path carrying an answer. These tests put a stand-in
person on the client's side of the wire: the question is asked through `Session.request`,
the answer arrives as `confirm.reply` exactly as the client sends it, and the answer is
judged by `Confirmation.answer`, which is the rule the gate uses. Nothing is mocked
between those three, so a change in any of them shows up here.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from drishti.config import Config
from drishti.engine.confirmation import Confirmation
from drishti.engine.confirmtarget import CAPABILITY
from drishti.server.session import Session


class Ws:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))


def session() -> Session:
    s = Session(Config(), ws=Ws())
    s.capabilities.add(CAPABILITY)  # the surface a person answers on
    return s


async def ask(s: Session, timeout: float = 5.0) -> Any:
    return await s.request("c1", "confirm.request", timeout, confirm_id="c1", summary="send the message")


async def reply(s: Session, **fields: Any) -> Any:
    return await s.receive(json.dumps({"type": "confirm.reply", "data": {"confirm_id": "c1", **fields}}))


def judged(answer: Any, opened_at: float = 10.0) -> tuple[bool, str]:
    return Confirmation(opened_at=opened_at, confirm_id="c1").answer(answer, now=11.0)


def test_a_person_says_yes_and_the_line_may_run() -> None:
    async def scenario() -> Any:
        s = session()
        task = asyncio.create_task(ask(s))
        await asyncio.sleep(0.01)
        await reply(s, approved=True, answered_at=s.clock.now(), source="client")
        return await task

    ok, sentence = judged(asyncio.run(scenario()))
    assert ok is True, sentence
    assert sentence == "you confirmed it"


def test_a_person_says_no_and_nothing_runs() -> None:
    async def scenario() -> Any:
        s = session()
        task = asyncio.create_task(ask(s))
        await asyncio.sleep(0.01)
        await reply(s, approved=False, answered_at=s.clock.now(), source="client")
        return await task

    ok, sentence = judged(asyncio.run(scenario()))
    assert ok is False
    assert sentence == "you did not confirm it, so nothing was done"


def test_nobody_answers_and_the_answer_is_no() -> None:
    async def scenario() -> Any:
        return await ask(session(), timeout=0.05)

    ok, sentence = judged(asyncio.run(scenario()))
    assert ok is False
    assert "nobody answered within" in sentence


def test_a_yes_that_arrives_after_the_deadline_is_not_an_answer() -> None:
    """The session stamps when the answer arrived; the question says when it was asked.

    A client cannot claim its own answer time - `receive` overwrites `answered_at` with
    the session clock - so lateness is tested the way it happens: a question that opened
    two minutes before the answer came back.
    """

    async def scenario() -> Any:
        s = session()
        task = asyncio.create_task(ask(s))
        await asyncio.sleep(0.01)
        await reply(s, approved=True, source="client")
        return await task

    answer = asyncio.run(scenario())
    ok, sentence = Confirmation(opened_at=float(answer["answered_at"]) - 120.0, confirm_id="c1").answer(answer)
    assert ok is False
    assert "after 60 seconds" in sentence


def test_the_side_that_asked_cannot_answer_itself() -> None:
    async def scenario() -> Any:
        s = session()
        task = asyncio.create_task(ask(s))
        await asyncio.sleep(0.01)
        await reply(s, approved=True, answered_at=s.clock.now(), source="brain")
        return await task

    ok, sentence = judged(asyncio.run(scenario()))
    assert ok is False
    assert "cannot answer itself" in sentence
