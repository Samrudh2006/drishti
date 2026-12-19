"""A run's lines reach the person while it runs, not when it is over.

The brain appends each line it says to `said`, and the session read that list once the
run had finished, so a task that took a minute was a minute of silence and the person
heard only its last sentence. These tests are the difference: a line is sent on the next
tick of the loop the moment it is said, and the sweep at the end does not send it again.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from drishti.brain.loop import RunResult
from drishti.config import Config
from drishti.server.session import Session
from drishti.streaming import SaidStream


# -- the stream itself ----------------------------------------------------------


def test_each_line_is_handed_to_the_callback_as_it_lands() -> None:
    seen: list[str] = []
    stream = SaidStream(["earlier"], lambda line: (seen.append(line), True)[1])
    stream.append("opened the file")
    stream.append("typed the name")
    assert seen == ["opened the file", "typed the name"]
    assert stream.streamed == 2


def test_a_blank_line_is_not_sent() -> None:
    seen: list[str] = []
    stream = SaidStream([], lambda line: (seen.append(line), True)[1])
    stream.append("   ")
    assert seen == [] and stream.streamed == 0


def test_what_the_callback_did_not_take_is_still_unsent() -> None:
    stream = SaidStream([], lambda line: False)
    stream.append("one")
    assert stream.unsent(0) == ["one"], "no client, so the sweep still has it"
    assert stream.unsent(1) == []


# -- the session -----------------------------------------------------------------


class Ws:
    """A client: it keeps every event it is sent, in order."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def send(self, payload: str) -> None:
        self.events.append(json.loads(payload))

    def says(self) -> list[str]:
        return [event["data"]["text"] for event in self.events if event["type"] == "say"]


class Ring:
    class Frame:
        seq = 1
        width = 800
        height = 600
        t = 0.0

    async def wait_first(self) -> bool:
        return True

    def newest(self) -> Any:
        return Ring.Frame()


class Store:
    async def wait_for(self, *a: Any) -> None:
        return None

    def for_frame(self, *a: Any) -> None:
        return None


class Pill:
    def started(self, *a: Any) -> None:
        return None

    def titled(self, *a: Any) -> None:
        return None

    def finished(self, **k: Any) -> None:
        return None

    def failed(self, *a: Any) -> None:
        return None


class Brain:
    """A run that says two lines and checks, between them, what the client has."""

    def __init__(self, ws: Ws) -> None:
        self.ws = ws
        self.said: list[str] = []
        self.cfg = type("Cfg", (), {"guide": False, "dry_run": False, "app_response_timeout_s": 1.0})()
        self.confirmed: list[str] = []
        self.timings: list[Any] = []
        self.hints: list[str] = []
        self.private_hints: list[str] = []
        self.after_first: list[str] = []
        self.after_second: list[str] = []

    async def run(self, request: str) -> RunResult:
        self.said.append("Opening the report")
        await asyncio.sleep(0)  # the loop gets its tick; nothing else happens
        self.after_first = self.ws.says()
        self.said.append("Saved it as March.pdf")
        await asyncio.sleep(0)
        self.after_second = self.ws.says()
        return RunResult("done", "done")

    def _log(self, *a: Any, **k: Any) -> None:
        return None


@pytest.fixture()
def wired(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Session, Ws]:
    ws = Ws()
    session = Session(Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path)), ws=ws)
    session.mode = "background"

    async def noop(*a: Any, **k: Any) -> None:
        return None

    monkeypatch.setattr(session, "fresh", noop)
    monkeypatch.setattr(session, "publish_tasks", noop)
    monkeypatch.setattr(session, "label", noop)
    monkeypatch.setattr(session, "paint", lambda: None)
    monkeypatch.setattr(session, "start_capture", lambda *a, **k: None)
    monkeypatch.setattr(session, "refresh_elements", lambda *a, **k: None)
    monkeypatch.setattr(session, "pill", Pill())
    monkeypatch.setattr(session, "ring", Ring())
    monkeypatch.setattr(session, "elements", Store())
    return session, ws


def test_a_line_reaches_the_client_before_the_run_is_over(
    wired: tuple[Session, Ws], monkeypatch: pytest.MonkeyPatch
) -> None:
    session, ws = wired
    brain = Brain(ws)
    monkeypatch.setattr(session, "brain", lambda *a, **k: brain)

    async def preview(b: Any, t: Any) -> Any:
        return await b.run(t.title)

    monkeypatch.setattr(session, "_preview_then_run", preview)
    task = session.tasks.add("write the report")
    asyncio.run(session.plan(brain, task))
    assert brain.after_first == ["Opening the report"], "the first line was already out mid-run"
    assert brain.after_second == ["Opening the report", "Saved it as March.pdf"]


def test_the_end_of_the_run_does_not_say_it_again(wired: tuple[Session, Ws], monkeypatch: pytest.MonkeyPatch) -> None:
    session, ws = wired
    brain = Brain(ws)
    monkeypatch.setattr(session, "brain", lambda *a, **k: brain)

    async def preview(b: Any, t: Any) -> Any:
        return await b.run(t.title)

    monkeypatch.setattr(session, "_preview_then_run", preview)
    task = session.tasks.add("write the report")
    asyncio.run(session.plan(brain, task))
    assert ws.says() == ["Opening the report", "Saved it as March.pdf"], "each line once"
