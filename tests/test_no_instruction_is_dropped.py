"""An instruction the brain takes is a task or a sentence - never a silence.

The failure this file is for: a typed instruction is taken in and then dropped when a
Stop lands between the taking and the task. The person sees their message go, nothing
happens, and nothing says nothing happened.

The guarantee, in one sentence: every instruction either becomes a task or comes back
with a sentence that says it was not taken. This file holds the accept path to it - the
stretch inside `Session.start` before the task is committed - and holds the refusal to
being true as well as present: a sentence must never deny an instruction that is
already a task.

The brain is the real one. Where a case needs an instruction to sit inside the accept,
it is held at a real await of the shipped path - the screen question, or the app index a
close waits on - and the only stand-in is the display the capture would need, which this
machine does not have.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from drishti.config import Config
from drishti.server import Hub
from drishti.server.session import Session

# A planner that is not scripted, so the first frame of the screen is still a question
# to be answered. That question is what holds an instruction inside the accept, and it
# is where a Stop can land. The key is never used: no plan runs in these cases.
HELD = "openai:gpt-4.1"
# A scripted planner answers its own screen consent, so the instruction is committed
# straight away and what happens afterwards is the task's own business.
SCRIPTED = "fake:demo"

CREATE: dict[str, Any] = {
    "mode": "dry-run",
    "modes": ["dry-run", "background", "guide"],
    "client": "drishti-drop-test/0.1",
    "platform": "windows",
    "capture": "screen",
    "capabilities": ["frames", "ax", "commands"],
    "displays": [{"id": 1, "width_pt": 640, "height_pt": 360, "scale": 1, "origin": [0, 0]}],
}

STOPS = [
    pytest.param(("stop", {}), id="wire-stop"),
    pytest.param(("input.text.append", {"text": "stop"}), id="typed-stop"),
    pytest.param(("computer.input.nack", {"scope": "escape"}), id="escaped-nack"),
]


@pytest.fixture(autouse=True)
def no_capture(monkeypatch: pytest.MonkeyPatch) -> None:
    """The capture a run starts is not the subject, and this machine has no display."""
    monkeypatch.setattr(Session, "start_capture", lambda self, op: None)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-used-for-network")


class Recorder:
    """A websocket that keeps what the brain sent."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))

    def of_kind(self, kind: str) -> list[dict[str, Any]]:
        return [m for m in self.sent if m.get("type") == kind]

    def sentences(self) -> list[str]:
        return [str(m["data"].get("text") or m["data"].get("message") or "") for m in self.sent if m.get("type") in ("say", "error")]

    def titles(self) -> list[str]:
        return [str(m["data"].get("title", "")) for m in self.sent if m.get("type") == "task.updated"]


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
        await self._ws.send(json.dumps({"type": kind, "data": data or {}}))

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

    async def close(self) -> None:
        if self._ws is not None:
            await self._ws.close()
            self._ws = None


def run(tmp_path: Path, script: Any, *, provider: str = HELD, settle: float = 2.0) -> list[dict[str, Any]]:
    """One session, one script of wire messages, and everything the brain said."""

    async def main() -> list[dict[str, Any]]:
        hub = Hub(Config(provider=provider, decider="fake", data_dir=str(tmp_path)))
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


def named(events: list[dict[str, Any]], text: str) -> bool:
    """A sentence that says this instruction was not taken, and which one it was."""
    return any(text in line for line in sentences(events))


def assert_accounted(events: list[dict[str, Any]], text: str) -> None:
    assert any(text in title for title in titles(events)) or named(events, text), (
        f"{text!r} was taken in and then dropped in silence. "
        f"Tasks: {titles(events)}. Sentences: {sentences(events)}"
    )


def assert_not_denied(events: list[dict[str, Any]], text: str) -> None:
    """A refusal that names a running instruction is the same failure, other way round."""
    if not any(text in title for title in titles(events)):
        return
    denied = [line for line in sentences(events) if text in line and "did not start" in line]
    assert not denied, f"a task carries {text!r} and a sentence says it was not started: {denied}"


# ---------------------------------------------------------------- the baseline
def test_instructions_with_no_stop_both_become_tasks(tmp_path: Path) -> None:
    """The happy path the guarantee has to stay true of: two asks, two tasks, no refusal."""

    async def script(client: Client) -> None:
        await client.say("write me a note")
        await client.hear(0.5, lambda events: bool(titles(events)))
        await client.say("open the calculator")

    events = run(tmp_path, script, provider=SCRIPTED)
    for text in ("write me a note", "open the calculator"):
        assert_accounted(events, text)
        assert_not_denied(events, text)


# ------------------------------------------------ the instruction the stop cuts off
@pytest.mark.parametrize("stop_message", STOPS)
def test_a_stop_while_the_screen_question_is_open_names_the_instruction(
    tmp_path: Path, stop_message: tuple[str, dict[str, Any]]
) -> None:
    """"Stopped before the task started" says something happened; it does not say what.

    The instruction the Stop cancelled is the one the person is waiting on, so the
    sentence has to name it - otherwise it cannot be told apart from the queued ask
    that a Stop also takes away.
    """

    async def script(client: Client) -> None:
        await client.say("write me a note")
        await client.asked()
        await client.send(*stop_message)

    events = run(tmp_path, script)
    assert_accounted(events, "write me a note")


def test_a_stop_while_the_app_index_is_scanned_names_the_instruction(tmp_path: Path) -> None:
    """The other await before the commit: a close waits on the installed-app index.

    Nothing is pending here - no question is open - so a Stop at this point leaves
    nothing at all on the wire for the instruction. This is the window that is silent
    even when a single ask is in flight.
    """

    async def main() -> None:
        session = Session(Config(provider=SCRIPTED, decider="fake", data_dir=str(tmp_path)), ws=Recorder())  # type: ignore[arg-type]
        await session.create(CREATE)
        scanning = asyncio.Event()

        async def scanning_index() -> Any:
            await scanning.wait()  # the filesystem walk a close waits on
            return None

        session.app_index_built = scanning_index  # type: ignore[method-assign]
        answer = asyncio.create_task(session.start("close chrome", user=True))
        session.wire_answer = answer
        await asyncio.sleep(0.05)  # inside the scan, before any task exists
        assert not session.tasks.all_tasks(), "the task existed before the scan finished"
        await session.stop()
        said = session.ws.sent  # type: ignore[union-attr]
        sentences = [str(m["data"].get("text", "")) for m in said if m.get("type") == "say"]
        assert any("close chrome" in line for line in sentences), (
            f"the instruction was dropped with nothing said about it: {sentences}"
        )

    asyncio.run(main())


def test_a_stop_after_the_task_exists_leaves_the_task(tmp_path: Path) -> None:
    """Past the commit the task is real, so a Stop ends it rather than losing it."""

    async def script(client: Client) -> None:
        await client.say("write me a note")
        await client.hear(5.0, lambda events: any(e.get("type") == "task.updated" for e in events))
        await client.send("stop")

    events = run(tmp_path, script, provider=SCRIPTED)
    assert_accounted(events, "write me a note")
    assert_not_denied(events, "write me a note")
    states = [str(e["data"].get("state", "")) for e in events if e.get("type") == "task.updated"]
    assert "stopped" in states, f"the stop never reached the task: {states}"


def test_a_stop_inside_the_commit_does_not_deny_a_task_that_exists(tmp_path: Path) -> None:
    """The refusal must be true as well as present.

    The commit and the publish are two steps: the task is in the store and the answer is
    still waiting on the client. A Stop that lands between them cancels the answer, and
    the sentence that goes out must not say the instruction was never started while the
    row carrying it is right there.
    """

    async def main() -> None:
        session = Session(Config(provider=SCRIPTED, decider="fake", data_dir=str(tmp_path)), ws=Recorder())  # type: ignore[arg-type]
        await session.create(CREATE)
        screen = asyncio.create_task(asyncio.sleep(3600))
        session.job = screen  # a run holds the screen, so the next ask is queued
        gate = asyncio.Event()
        calls = {"n": 0}

        async def publish(*_: Any, **__: Any) -> None:
            calls["n"] += 1
            if calls["n"] == 1:
                await gate.wait()  # the answer is held here, past the commit

        session.publish_tasks = publish  # type: ignore[method-assign]
        answer = asyncio.create_task(session.start("open the calculator", user=True))
        session.wire_answer = answer
        await asyncio.sleep(0.05)
        assert [task.title for task in session.tasks.all_tasks()] == ["open the calculator"]
        await session.stop()
        screen.cancel()
        said = [str(m["data"].get("text", "")) for m in session.ws.sent if m.get("type") == "say"]  # type: ignore[union-attr]
        assert not [line for line in said if "did not start" in line], said

    asyncio.run(main())


# ------------------------------------------- the other ends that were in wrong words
def test_a_consent_refusal_names_the_instruction_it_was_asking_for(tmp_path: Path) -> None:
    """The timeout is the same naming gap as a cancellation, on a different end.

    `request` returns None when the question times out, so this is the shipped path and
    not a stand-in. The sentence a person gets has to name the ask it abandoned.
    """

    async def main() -> None:
        session = Session(Config(provider=HELD, decider="fake", data_dir=str(tmp_path)), ws=Recorder())  # type: ignore[arg-type]
        await session.create(CREATE)

        async def timed_out(*_: Any, **__: Any) -> Any:
            return None  # exactly what request() gives back on TimeoutError

        session.request = timed_out  # type: ignore[method-assign]
        with pytest.raises(Exception) as caught:
            await session.start("write me a note", user=True)
        assert "write me a note" in str(caught.value), str(caught.value)
        assert not session.tasks.all_tasks(), "a refused consent must leave no task"

    asyncio.run(main())


def test_a_queued_ask_whose_model_will_not_start_says_so(tmp_path: Path) -> None:
    """It used to end as a note on a stopped row: visible, and nothing said to the person."""

    async def main() -> None:
        recorder = Recorder()
        session = Session(Config(provider=SCRIPTED, decider="fake", data_dir=str(tmp_path)), ws=recorder)  # type: ignore[arg-type]
        await session.create(CREATE)
        session.tasks.add("the running one", activate=True)
        session.tasks.add("the queued one")

        def no_brain(*_: Any, **__: Any) -> Any:
            raise RuntimeError("no model on this machine")

        session.brain = no_brain  # type: ignore[method-assign]
        await session._run_next_queued()  # noqa: SLF001 - the queue drain is the subject
        sentences = [str(m["data"].get("text", "")) for m in recorder.sent if m.get("type") == "say"]
        assert any("the queued one" in line for line in sentences), sentences

    asyncio.run(main())


def test_a_task_file_that_will_not_take_the_write_is_a_reason_not_an_invalid_event(tmp_path: Path) -> None:
    """"Invalid event or busy session" is a confident wrong reason for a full disk."""

    async def main() -> None:
        recorder = Recorder()
        session = Session(Config(provider=SCRIPTED, decider="fake", data_dir=str(tmp_path)), ws=recorder)  # type: ignore[arg-type]
        await session.create(CREATE)

        def full(*_: Any, **__: Any) -> None:
            raise OSError(28, "No space left on device")

        session.tasks.save = full  # type: ignore[method-assign]
        assert await session.start("write me a note", user=True) is None
        sentences = [str(m["data"].get("text", "")) for m in recorder.sent if m.get("type") == "say"]
        assert any("write me a note" in line and "could not be saved" in line for line in sentences), sentences

    asyncio.run(main())


# ------------------------------------------------------------- the number, not a run
@pytest.mark.parametrize("count", [20])
def test_no_interrupted_instruction_is_lost_in_a_burst(tmp_path: Path, count: int) -> None:
    """One is an anecdote; twenty is a rate.

    Each ask is taken in, held at the screen question, and stopped. The number this
    prints is how many of them left no task and no sentence naming them - the whole of
    what a person loses when the accept is interrupted.
    """

    async def main() -> None:
        recorder = Recorder()
        session = Session(Config(provider=HELD, decider="fake", data_dir=str(tmp_path)), ws=recorder)  # type: ignore[arg-type]
        await session.create(CREATE)
        lost: list[str] = []
        for index in range(count):
            text = f"ask number {index}"
            asked = len(recorder.of_kind("consent.request"))
            answer = asyncio.create_task(session.start(text, user=True))
            session.wire_answer = answer
            for _ in range(100):  # wait for the question, which is the hold
                if len(recorder.of_kind("consent.request")) > asked:
                    break
                await asyncio.sleep(0.005)
            await session.stop()
            if not session.tasks.all_tasks() and not any(text in line for line in recorder.sentences()):
                lost.append(text)
        print(f"\nDROPPED: {len(lost)} of {count} interrupted instructions left no task and no sentence")
        assert not lost, f"{len(lost)} of {count} interrupted instructions were dropped in silence: {lost}"

    asyncio.run(main())


# ------------------------------------------------- the same guarantee, structurally
def test_the_accept_guard_is_what_holds_the_property() -> None:
    """The cases above only cover the awaits that exist today.

    A new await in the accept path - another question asked before the task is made -
    is the next instance of this bug, so the guard is pinned structurally as well: the
    accept is one place, and a cancellation anywhere inside it is answered in words.
    """
    import ast
    import inspect

    from drishti.server import session as module

    source = inspect.getsource(module.Session.start)
    tree = ast.parse("\n".join(line[4:] for line in source.splitlines()))

    def is_cancelled(node: Any) -> bool:
        return (isinstance(node, ast.Name) and node.id == "CancelledError") or (
            isinstance(node, ast.Attribute) and node.attr == "CancelledError"
        )

    handlers = [
        handler
        for node in ast.walk(tree)
        if isinstance(node, ast.Try)
        for handler in node.handlers
        if is_cancelled(handler.type)
    ]
    assert handlers, "Session.start no longer answers a cancellation of the accept"
    named_it = [
        handler
        for handler in handlers
        if any(
            isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "not_taken"
            for call in ast.walk(handler)
        )
    ]
    assert named_it, "a cancellation of the accept no longer says which instruction it dropped"
