"""The screen question is asked for one instruction, and it carries only that one.

The failure this file is for, measured on the running app on 22 December: a person
typed an instruction, the screen question opened, and while it was open they typed a
second instruction. They pressed Yes on the first question and both instructions ran.
One yes, asked about one instruction, carried an instruction it was never asked about.

What is decided here, and pinned so it is not re-opened by accident:

* The answer covers the instruction the question was asked for. That instruction runs.
* An instruction that arrives while the question is open is not carried by that
  answer. It waits behind the first one, and when its turn comes it asks for itself.
  Saying no to that question leaves it not started, and a sentence names which
  instruction was not started.
* An agreement kept before the session started - a yes from an earlier run, or
  ``DRISHTI_CONSENT`` - still covers every instruction in the session. That is the
  promise ``drishti.engine.consent`` makes, and it is what a person who has already
  agreed expects.

The wire is the real one: a real Hub, a real session, real messages. The only stand-in
is the capture the run would start, because this machine has no display.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed
from websockets.asyncio.server import serve

from drishti.config import Config
from drishti.engine import consent
from drishti.server import Hub
from drishti.server.session import Session

# A planner that is not scripted, so the screen question is still a question. The key
# is never used for a network call: no plan gets far enough to need one.
HELD = "openai:gpt-4.1"

CREATE: dict[str, Any] = {
    "mode": "dry-run",
    "modes": ["dry-run", "background", "guide"],
    "client": "drishti-consent-binding-test/0.1",
    "platform": "windows",
    "capture": "screen",
    "capabilities": ["frames", "ax", "commands"],
    "displays": [{"id": 1, "width_pt": 640, "height_pt": 360, "scale": 1, "origin": [0, 0]}],
}

FIRST = "write me a note"
SECOND = "rewrite that note in two lines"


@pytest.fixture(autouse=True)
def no_capture(monkeypatch: pytest.MonkeyPatch) -> None:
    """The capture is not the subject, and this machine has no display to capture."""
    monkeypatch.setattr(Session, "start_capture", lambda self, op: None)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-used-for-network")
    monkeypatch.delenv(consent.ENV, raising=False)


class Client:
    """A client that says exactly what the test says, over the real wire."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.events: list[dict[str, Any]] = []
        self._ws: Any = None

    async def open(self) -> None:
        self._ws = await connect(self.url, max_size=8 << 20)
        await self._ws.send(json.dumps({"type": "session.create", "data": CREATE}))
        await self.hear(10.0, lambda events: any(e.get("type") == "session.created" for e in events))

    async def say(self, text: str) -> None:
        await self.send("input.text.append", {"text": text})

    async def send(self, kind: str, data: dict[str, Any] | None = None) -> None:
        try:
            await self._ws.send(json.dumps({"type": kind, "data": data or {}}))
        except ConnectionClosed:  # a session that has gone away is the test's business, not a crash
            return

    async def hear(self, seconds: float, until: Any = None) -> list[dict[str, Any]]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds
        while (left := deadline - loop.time()) > 0:
            try:
                raw = await asyncio.wait_for(self._ws.recv(), left)
            except (TimeoutError, asyncio.TimeoutError):
                break
            except Exception:  # a closed socket ends the collection, not the test
                break
            if isinstance(raw, str):
                self.events.append(json.loads(raw))
            if until is not None and until(self.events):
                break
        return self.events

    async def asked(self, seconds: float = 5.0) -> list[dict[str, Any]]:
        """Wait for the screen question, which is what holds the accept open."""
        return await self.hear(seconds, lambda events: any(e.get("type") == "consent.request" for e in events))

    def questions(self) -> list[str]:
        return [str(e["data"]["consent_id"]) for e in self.events if e.get("type") == "consent.request"]

    async def answer(self, question: str, approved: bool) -> None:
        await self.send("consent.reply", {"consent_id": question, "approved": approved})

    async def close(self) -> None:
        if self._ws is not None:
            await self._ws.close()
            self._ws = None


def run(tmp_path: Path, script: Any, *, settle: float = 3.0) -> list[dict[str, Any]]:
    """One session, one script of wire messages, and everything the brain said."""

    async def main() -> list[dict[str, Any]]:
        hub = Hub(Config(provider=HELD, decider="fake", data_dir=str(tmp_path)))
        async with serve(hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
            port = server.sockets[0].getsockname()[1]
            client = Client(f"ws://127.0.0.1:{port}/v1/session")
            await client.open()
            try:
                await script(client)
                await client.hear(settle)
            finally:
                await client.close()
        return client.events

    return asyncio.run(main())


def titles(events: list[dict[str, Any]]) -> list[str]:
    return [str(e["data"].get("title", "")) for e in events if e.get("type") == "task.updated"]


def sentences(events: list[dict[str, Any]]) -> list[str]:
    return [
        str(e["data"].get("text") or e["data"].get("message") or "")
        for e in events
        if e.get("type") in ("say", "error")
    ]


def questions(events: list[dict[str, Any]]) -> list[str]:
    return [str(e["data"]["consent_id"]) for e in events if e.get("type") == "consent.request"]


def states(events: list[dict[str, Any]]) -> dict[str, str]:
    """The last state the brain published for each task title.

    A queued instruction is published as a task the moment it is queued, so a title in
    this list is not the same as an instruction that ran: what ran is a title whose
    state is not "stopped".
    """
    last: dict[str, str] = {}
    for event in events:
        if event.get("type") == "task.updated":
            last[str(event["data"].get("title"))] = str(event["data"].get("state"))
    return last


def was_stopped(events: list[dict[str, Any]], text: str) -> bool:
    return any(text in title and state == "stopped" for title, state in states(events).items())


def named_as_not_started(events: list[dict[str, Any]], text: str) -> bool:
    """A sentence that says this instruction was not started, and says which one it was.

    This is the only honest evidence that an instruction did not run: every task is
    published with its title the moment it is queued, and a task that failed is
    published as stopped as well, so neither the title nor the state can tell a run
    from a refusal.
    """
    return any(text in line and "did not start" in line for line in sentences(events))


# ------------------------------------------------------- the question still guards
def test_nothing_starts_before_the_question_is_answered(tmp_path: Path) -> None:
    async def script(client: Client) -> None:
        await client.say(FIRST)
        await client.asked()
        await client.hear(1.0)

    events = run(tmp_path, script)
    assert len(questions(events)) == 1, "one instruction is one question"
    assert not named_as_not_started(events, FIRST), "the instruction was refused before anyone was asked"
    assert len(titles(events)) == 0, f"the instruction became a task before the person said yes: {titles(events)}"


# ------------------------------------- the instruction that arrives behind the question
def test_a_line_typed_behind_the_question_asks_for_itself(tmp_path: Path) -> None:
    """The person answers the first question; the second instruction is not carried by it."""

    async def script(client: Client) -> None:
        await client.say(FIRST)
        await client.asked()
        await client.say(SECOND)
        await client.hear(0.5)
        await client.answer(client.questions()[0], True)
        # The second instruction asks for itself once the first one is done with the
        # screen question; it is answered no, and it must say which one was not started.
        await client.hear(20.0, lambda events: len(questions(events)) >= 2)
        await client.answer(client.questions()[1], False)

    events = run(tmp_path, script, settle=6.0)
    assert not named_as_not_started(events, FIRST), (
        f"the instruction the question was asked for was refused anyway: {sentences(events)}"
    )
    assert len(questions(events)) == 2, (
        "the yes to the first question carried a second instruction that was typed while "
        f"it was open: {len(questions(events))} question(s) for two instructions"
    )
    assert was_stopped(events, SECOND), f"a no on its own question left it looking like it ran: {states(events)}"
    assert named_as_not_started(events, SECOND), (
        f"the second instruction was not started and no sentence said so: {sentences(events)}"
    )


def test_the_same_instruction_is_not_asked_twice(tmp_path: Path) -> None:
    """A retry of the instruction the person already agreed to does not ask again."""

    async def script(client: Client) -> None:
        await client.say(FIRST)
        await client.asked()
        await client.answer(client.questions()[0], True)
        await client.hear(3.0)
        await client.say(FIRST)
        await client.hear(3.0)

    events = run(tmp_path, script)
    assert len(questions(events)) == 1, "the same instruction asked for a second yes"


# ------------------------------------------- an agreement that was already kept
def test_an_agreement_kept_before_the_session_covers_every_instruction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DRISHTI_CONSENT, and a yes from an earlier run, still cover the whole session."""
    monkeypatch.setenv(consent.ENV, "yes")

    async def script(client: Client) -> None:
        await client.say(FIRST)
        await client.hear(1.0)
        await client.say(SECOND)
        await client.hear(1.0)

    events = run(tmp_path, script)
    assert questions(events) == [], "a machine already told yes was asked again"
    assert not named_as_not_started(events, FIRST) and not named_as_not_started(events, SECOND), (
        f"an instruction was refused on a machine already told yes: {sentences(events)}"
    )
