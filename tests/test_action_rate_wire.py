"""A burst cap acts on the actual command transport and still permits cleanup."""

from __future__ import annotations

import asyncio

import pytest

from drishti.engine.sink import ClientSink
from drishti.server.dispatch import WireSink
from tests.test_sink_ours import FakeSession, cmd


@pytest.mark.parametrize("sink_type", [ClientSink, WireSink])
def test_burst_stops_at_the_wire_across_new_sinks_but_allows_releasing_input(sink_type) -> None:
    async def exercise() -> None:
        session = FakeSession(mode="drive")
        frame = session.ring.newest()
        for n in range(40):
            # Each sink can represent a fresh direct task; it must not reset the cap.
            result = await sink_type(session).execute(cmd("click", f"click {n} 20", x=n, y=20), frame)
            assert result.error is None
        overflow = await sink_type(session).execute(cmd("click", "click 41 20", x=41, y=20), frame)
        assert str(overflow.error).startswith("action_rate_limited")
        assert len(session.requests) == 40
        move_back = cmd("move", "move 0 20", x=0, y=20)
        move_back.cleanup_input = True
        assert (await sink_type(session).execute(move_back, frame)).error is None
        assert session.requests[-1][3]["cmds"][0]["line"] == "move 0 20"
        released = await sink_type(session).execute(cmd("release", "release all", key="all"), frame)
        assert released.error is None
        assert session.requests[-1][3]["cmds"][0]["line"] == "release all"

    asyncio.run(exercise())
