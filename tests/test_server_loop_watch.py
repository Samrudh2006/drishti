"""A brain loop that stops running says so, because a blocked loop leaves no trace.

Three Windows lanes have failed with `1011 keepalive ping timeout` and nothing in either
log said which side went quiet: a keepalive is answered from the brain's loop, so a gap in
that loop is a fact the brain can write down itself. This is that instrument.
"""

from __future__ import annotations

import asyncio
import time

from drishti.server import _watch_the_loop


def test_a_blocked_brain_loop_is_written_to_the_log(monkeypatch) -> None:
    lines: list[str] = []
    monkeypatch.setattr("drishti.server.session.log", lines.append)

    async def go() -> None:
        watcher = asyncio.create_task(_watch_the_loop(gap_s=0.05))
        await asyncio.sleep(0.1)
        time.sleep(0.2)  # what a blocking call on the loop looks like from here
        await asyncio.sleep(0.1)
        watcher.cancel()

    asyncio.run(go())
    assert lines, "a loop that stopped for 0.2 s was not written down"
    assert "without running" in lines[0]
    assert "0." in lines[0] or "1." in lines[0]


def test_a_busy_but_running_loop_writes_nothing(monkeypatch) -> None:
    lines: list[str] = []
    monkeypatch.setattr("drishti.server.session.log", lines.append)

    async def go() -> None:
        watcher = asyncio.create_task(_watch_the_loop(gap_s=0.3))
        for _ in range(10):
            await asyncio.sleep(0.02)
        watcher.cancel()

    asyncio.run(go())
    assert lines == [], f"an ordinary loop was reported as blocked: {lines}"
