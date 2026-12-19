"""Closing a live session waits for the tools it cancelled.

`cancel_tools` hands the cancelled tasks back "so a caller can wait until they have let
go of the session", and `close` cancelled them and awaited only the loops. A tool that
is mid-write therefore outlived the close: the session said stopped while work was still
going, which is the kind of lie a person cannot see and cannot forgive - the file is half
written and nothing said so.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.engine.live.agent import LiveAgent
from drishti.engine.live.base import LiveEvent
from drishti.engine.live.resolve import Found
from drishti.engine.types import Frame

JPEG = b"\xff\xd8\xff\xd9"


class Clock:
    def now(self) -> float:
        return 1.0


class Ring:
    def newest(self) -> Frame:
        return Frame(jpeg=JPEG, width=640, height=360, t=0.0, seq=1)

    async def wait_for(self, predicate: Any, timeout: float = 5.0) -> Any:
        await asyncio.sleep(3600)


class Writing:
    """A session whose tool call is still writing when the close arrives."""

    def __init__(self) -> None:
        self.clock = Clock()
        self.ring = Ring()
        self.started = asyncio.Event()
        self.writing = True

    def live_turn(self) -> Any:
        class Turn:
            def __enter__(self) -> bool:
                return True

            def __exit__(self, *exc: Any) -> None:
                return None

        return Turn()

    async def live_act(self, lines: list[str]) -> list[str]:
        self.started.set()
        try:
            while self.writing:
                await asyncio.sleep(0.01)
        finally:
            # The write is abandoned where it stood. Nothing here finishes it; the point
            # of the test is that close() did not return before this point was reached.
            self.writing = False
        return []

    async def emit(self, kind: str, **fields: Any) -> None:
        return None

    async def emit_media(self, kind: int, data: bytes) -> None:
        return None

    async def live_stop(self, disconnected: bool = False) -> None:
        return None


class Finder:
    async def find(self, target: str, *, wait_s: float = 1.5) -> Found:
        return Found(x=10, y=10, label=target, via="ax", ms=1.0)


class Backend:
    max_fps = 1.0
    audio_rate = 16000
    prefers_crops = False
    name = "scripted:test"
    model = "scripted"

    async def connect(self, system: str, tools: Any) -> None:
        return None

    async def close(self) -> None:
        return None


async def _close_on_a_writing_tool() -> None:
    session = Writing()
    live = LiveAgent(session, Backend(), Finder(), None)  # type: ignore[arg-type]
    await live._on_tool_call(LiveEvent("tool_call", call_id="c1", name="act", args={"lines": ['click @"a"']}))
    await asyncio.wait_for(session.started.wait(), timeout=2.0)
    task = live._tool_tasks["c1"]
    assert not task.done(), "the tool finished before the test could close on it"

    await asyncio.wait_for(live.close(), timeout=5.0)

    assert task.done(), "close returned while a tool was still running"
    assert session.writing is False, "the write was still going when close returned"


def test_close_waits_for_a_tool_that_is_still_writing() -> None:
    """No async plugin here, so the test drives its own loop."""
    asyncio.run(_close_on_a_writing_tool())
