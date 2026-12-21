"""A frame that says the pixels are the same is the client saying the screen held still.

The shipped client answers "are these the pixels you sent last time?" on every frame
(`client/app.py`), and the brain uses that answer to know a still screen is still the
screen. The stand-in did not send it, so a screen that had not moved looked like a
picture nobody had re-read, and a line read from one seconds ago was refused as stale
while nothing had changed on screen (run 50722169402, our-engine (typing-into) job
156516709379).

These tests are about the answer reaching the ring, which is the only thing that can
extend the run of frames the screen held still.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from websockets.asyncio.server import serve

from drishti.config import Config
from drishti.harness import Harness
from drishti.server import Hub


def brain(tmp_path: Path) -> Hub:
    return Hub(Config(provider="fake:demo", decider="fake", data_dir=str(tmp_path)))


def test_a_frame_that_says_unchanged_extends_the_still_run(tmp_path: Path) -> None:
    async def main() -> tuple[float | None, float | None]:
        hub = brain(tmp_path)
        async with serve(hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
            port = server.sockets[0].getsockname()[1]
            harness = Harness(f"ws://127.0.0.1:{port}/v1/session")
            await harness.open()
            try:
                await harness.frame()
                await harness.frame(unchanged=True)
                await asyncio.sleep(0.2)
                ring = next(iter(hub.sessions)).ring
                newest = ring.newest()
                assert newest is not None
                return newest.t, ring.held_still_at(newest.t)
            finally:
                await harness.close()

    newest_t, held = asyncio.run(main())
    assert newest_t is not None
    assert held is not None, "the frame said the pixels were the same and the ring did not keep it"


def test_a_frame_that_does_not_say_unchanged_keeps_the_run_broken(tmp_path: Path) -> None:
    """Nobody saying is not the screen holding still, and this is the control."""

    async def main() -> float | None:
        hub = brain(tmp_path)
        async with serve(hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
            port = server.sockets[0].getsockname()[1]
            harness = Harness(f"ws://127.0.0.1:{port}/v1/session")
            await harness.open()
            try:
                await harness.frame()
                await harness.frame()
                await asyncio.sleep(0.2)
                ring = next(iter(hub.sessions)).ring
                newest = ring.newest()
                assert newest is not None
                return ring.held_still_at(newest.t)
            finally:
                await harness.close()

    assert asyncio.run(main()) is None
