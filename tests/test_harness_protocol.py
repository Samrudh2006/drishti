"""The brain, driven by a client that speaks its protocol, on this machine.

No Windows, no screen: a loopback WebSocket, JPEG frames and one typed
instruction. This is the harness the rest of the own-client work is testable
against.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from websockets.asyncio.server import serve

from drishti.harness import Harness, run_utterance
from drishti.config import Config
from drishti.server import Hub


def brain(tmp_path: Path):
    return Hub(Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path)))


def test_a_session_starts_and_answers(tmp_path: Path) -> None:
    async def main() -> dict:
        hub = brain(tmp_path)
        async with serve(hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
            port = server.sockets[0].getsockname()[1]
            harness = Harness(f"ws://127.0.0.1:{port}/v1/session")
            await harness.open()
            try:
                await harness.frame()
                return harness.result.session
            finally:
                await harness.close()

    session = asyncio.run(main())
    assert session.get("session")
    assert session.get("brain")


def test_one_instruction_runs_to_done(tmp_path: Path) -> None:
    async def main():
        hub = brain(tmp_path)
        async with serve(hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
            port = server.sockets[0].getsockname()[1]
            return await run_utterance(
                f"ws://127.0.0.1:{port}/v1/session",
                "show me a dry run",
                seconds=20,
                expect_tasks=1,
            )

    result = asyncio.run(main())
    assert result.errors == [] or all(e.get("code") != "bad_event" for e in result.errors), result.errors
    assert result.tasks, "the brain never reported a task"
    # A dry run ends "planned": it planned what it was asked to plan and was never
    # permitted to act, so it is neither done (which would claim an effect it was
    # not allowed to have) nor stopped (which would call a delivered plan a failure).
    states = [state for _, state in result.states]
    assert "planned" in states, f"the dry run did not end planned: {result.states}"
    assert "done" not in states, f"a dry run reported done, which claims an effect: {result.states}"


def test_two_instructions_in_one_utterance_both_run(tmp_path: Path) -> None:
    async def main():
        hub = brain(tmp_path)
        async with serve(hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
            port = server.sockets[0].getsockname()[1]
            return await run_utterance(
                f"ws://127.0.0.1:{port}/v1/session",
                "show me a dry run, then show me another dry run",
                seconds=25,
                expect_tasks=2,
            )

    result = asyncio.run(main())
    titles = [title for title, _ in result.states]
    assert len(set(titles)) >= 2, f"the utterance was not split: {titles}"
    # Both tasks finish the same way a dry run finishes: planned, not done. Two
    # separate tasks reaching that state is what "the utterance was split and both
    # ran" means now.
    assert len({t["task_id"] for t in result.tasks if t.get("state") == "planned"}) >= 2, result.states


class _Wire:
    """The smallest socket the harness can talk to: it keeps what it was sent."""

    def __init__(self) -> None:
        self.sent: list[Any] = []

    async def send(self, payload: Any) -> None:
        self.sent.append(payload)

    async def close(self) -> None:
        return None


class _Actor:
    """The client's job on a command: carry it out, then say what was done."""

    def __init__(self) -> None:
        self.ran: list[str] = []

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        self.ran.append(str(cmd.get("line", "")))
        return {"did": "typed it", "via": "harness-actor"}


def _drive(recapture: Any) -> tuple[Harness, _Wire]:
    async def main() -> tuple[Harness, _Wire]:
        harness = Harness(
            "ws://127.0.0.1:9/v1/session",
            mode="background",
            platform="windows",
            actor=_Actor(),
        )
        # What the runner hands it when it can photograph the screen. Set after
        # construction so that a client with no way to take a picture fails here for
        # the reason that matters - no frame was sent - rather than on a keyword.
        harness.recapture = recapture
        wire = _Wire()
        harness._ws = wire
        await harness._handle(
            {"type": "computer.commands", "data": {"cmds": [{"cmd_id": "c1", "line": 'type "hello"'}]}}
        )
        return harness, wire

    return asyncio.run(main())


def test_the_stand_in_client_sends_a_picture_after_each_line_it_carries_out() -> None:
    """A client that sends one picture before the task leaves nothing to check against.

    On a real desktop the work happened and the run still ended "done with an
    unreadable screen", because the brain's change check asks whether a frame newer
    than the run's first one arrived, and this stand-in sent four frames before the
    first utterance and none after. The shipped client's capture thread sends
    pictures continuously; so does this, once it is given something to photograph.
    """
    jpeg = b"\xff\xd8" + b"a fresh capture" + b"\xff\xd9"
    harness, wire = _drive(lambda: jpeg)

    frames = [payload for payload in wire.sent if isinstance(payload, bytes)]
    assert len(frames) == 1, (
        "no picture was sent after the line was carried out, so the brain has nothing "
        f"newer to read: {[type(p).__name__ for p in wire.sent]}"
    )
    assert frames[0].endswith(jpeg), "the frame does not carry the capture's own bytes"
    # The acknowledgement goes first: the picture is what came after the line, not a
    # replacement for saying the line was done.
    assert isinstance(wire.sent[0], str) and "computer.command.results" in wire.sent[0]
    assert harness._seq == 1


def test_a_capture_that_fails_sends_no_frame_so_no_change_is_invented() -> None:
    """No picture is better than a made-up one: the brain must still answer "cannot tell"."""

    def fails() -> bytes:
        raise OSError("no desktop to photograph")

    harness, wire = _drive(fails)
    assert [payload for payload in wire.sent if isinstance(payload, bytes)] == []
    assert harness._seq == 0

    harness, wire = _drive(lambda: None)
    assert [payload for payload in wire.sent if isinstance(payload, bytes)] == []
