"""The brain, driven by a client that speaks its protocol, on this machine.

No Windows, no screen: a loopback WebSocket, JPEG frames and one typed
instruction. This is the harness the rest of the own-client work is testable
against.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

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
