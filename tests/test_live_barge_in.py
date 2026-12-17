"""A barge-in stops an action, whatever the provider does about it.

Measured on gemini-4-live, a barge-in produced a toolCallCancellation in 1 of 6
sessions. These tests pin the two ends of that measurement and the case in between:
speech with no cancellation at all, speech with the provider's cancellation as well,
and a cancellation that arrives after the action has already finished. The stop has
to be the agent's own in all three, and the person has to be told.

The session here is the client's side: `live_act` records the line and then waits,
so an action is genuinely in flight when the speech starts.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.engine.live import agent as agent_mod
from drishti.engine.live.agent import BARGE_STOPPED, LiveAgent
from drishti.engine.live.base import LiveEvent
from drishti.engine.live.resolve import Found
from drishti.engine.types import Frame

JPEG = b"\xff\xd8\xff\xd9"


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def now(self) -> float:
        self.t += 0.001
        return self.t


class Ring:
    def __init__(self) -> None:
        self.one = Frame(jpeg=JPEG, width=1280, height=720, t=0.0, seq=1)

    async def wait_for(self, predicate: Any, timeout: float = 5.0) -> Any:
        await asyncio.sleep(3600)

    def newest(self) -> Frame:
        return self.one


class Session:
    """The client: records each line, then holds the call open until released."""

    def __init__(self) -> None:
        self.clock = Clock()
        self.ring = Ring()
        self.live: Any = None
        self.acted: list[list[str]] = []
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.gate = asyncio.Event()

    def live_turn(self) -> Any:
        class Turn:
            def __enter__(self) -> bool:
                return True

            def __exit__(self, *exc: Any) -> None:
                return None

        return Turn()

    async def live_act(self, lines: list[str]) -> list[str]:
        self.acted.append(list(lines))
        await self.gate.wait()
        return [f"{line} (ok)" for line in lines]

    async def emit(self, kind: str, **fields: Any) -> None:
        self.events.append((kind, fields))

    async def emit_media(self, kind: int, data: bytes) -> None:
        self.events.append((f"media{kind}", {}))

    async def live_stop(self, disconnected: bool = False) -> None:
        self.events.append(("live_stop", {}))


class Finder:
    async def find(self, target: str, *, wait_s: float = 1.5) -> Found:
        return Found(x=120, y=64, label=target, via="ax", ms=1.0)


class Backend:
    """A provider whose events this test writes by hand, in the order it wants."""

    max_fps = 1.0
    audio_rate = 16000
    prefers_crops = False

    def __init__(self) -> None:
        self.model = "scripted"
        self.name = "scripted:test"
        self.q: asyncio.Queue[LiveEvent] = asyncio.Queue()
        self.results: list[tuple[str, str, dict[str, Any]]] = []

    async def connect(self, system: str, tools: Any) -> None:
        return None

    async def send_audio(self, pcm: bytes, rate: int) -> None:
        return None

    async def send_frame(self, frame: Frame, note: str = "") -> bool:
        return True

    async def send_text(self, text: str) -> None:
        return None

    async def send_tool_result(self, call_id: str, name: str, result: dict[str, Any]) -> None:
        self.results.append((call_id, name, result))

    async def events(self) -> Any:
        while True:
            ev = await self.q.get()
            yield ev
            if ev.kind == "closed":
                return

    async def close(self) -> None:
        await self.q.put(LiveEvent("closed"))


LINES = ['click @"search field"', 'type "Jev"', "press enter"]


def setup() -> tuple[LiveAgent, Session, Backend]:
    session = Session()
    backend = Backend()
    live = LiveAgent(session, backend, Finder(), None)  # type: ignore[arg-type]
    session.live = live
    return live, session, backend


async def settle(times: int = 40) -> None:
    for _ in range(times):
        await asyncio.sleep(0)


async def until(predicate: Any, timeout: float = 2.0) -> bool:
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if predicate():
            return True
        await asyncio.sleep(0.005)
    return False


def test_speech_alone_stops_the_action_and_tells_the_person() -> None:
    """The 5-of-6 case: no cancellation arrives from the provider at all."""

    async def go() -> tuple[Session, Backend, LiveAgent]:
        live, session, backend = setup()
        await live.start()
        await backend.q.put(LiveEvent("tool_call", call_id="c1", name="act", args={"lines": LINES}))
        assert await until(lambda: session.acted), "the first line reached the client"
        await backend.q.put(LiveEvent("activity", active=True))
        assert await until(lambda: backend.results), "the brain was answered"
        await live.close()
        return session, backend, live

    session, backend, live = asyncio.run(go())
    assert session.acted == [["click 120 64"]], "only the line already sent went out; the rest stopped"
    assert backend.results[0][2]["ok"] is False
    assert "stopped" in backend.results[0][2]["error"]
    assert [s["why"] for s in live.metrics.barge_stops] == ["speech"]
    assert live.metrics.barge_stops[0]["tool"] == "act"
    assert ("say", {"text": BARGE_STOPPED}) in session.events
    assert live.barge_hold is True


def test_the_providers_cancellation_is_recorded_once_not_twice() -> None:
    """The 1-of-6 case: the provider cancels too, after the speech already did."""

    async def go() -> tuple[Session, Backend, LiveAgent]:
        live, session, backend = setup()
        await live.start()
        await backend.q.put(LiveEvent("tool_call", call_id="c1", name="act", args={"lines": LINES}))
        assert await until(lambda: session.acted)
        await backend.q.put(LiveEvent("activity", active=True))
        assert await until(lambda: backend.results)
        await backend.q.put(LiveEvent("tool_cancel", args={"ids": ["c1"]}))
        await settle()
        await live.close()
        return session, backend, live

    session, backend, live = asyncio.run(go())
    assert session.acted == [["click 120 64"]]
    assert len(backend.results) == 1, "one answer to one call"
    assert [s["why"] for s in live.metrics.barge_stops] == ["speech"], "one stop, one record"


def test_a_cancellation_after_the_action_finished_changes_nothing() -> None:
    async def go() -> tuple[Session, Backend, LiveAgent]:
        live, session, backend = setup()
        await live.start()
        session.gate.set()  # the client answers at once, so the batch finishes
        await backend.q.put(LiveEvent("tool_call", call_id="c1", name="act", args={"lines": LINES}))
        assert await until(lambda: backend.results)
        await backend.q.put(LiveEvent("tool_cancel", args={"ids": ["c1"]}))
        await settle()
        await live.close()
        return session, backend, live

    session, backend, live = asyncio.run(go())
    assert len(session.acted) == 3, "the whole batch ran before the late cancellation"
    assert backend.results[0][2]["ok"] is True
    assert live.metrics.barge_stops == []
    assert live.barge_hold is False


def test_the_stopped_action_is_refused_until_the_person_says_go_ahead() -> None:
    async def go() -> tuple[Session, Backend, LiveAgent]:
        live, session, backend = setup()
        await live.start()
        await backend.q.put(LiveEvent("tool_call", call_id="c1", name="act", args={"lines": LINES}))
        assert await until(lambda: session.acted)
        await backend.q.put(LiveEvent("activity", active=True))
        assert await until(lambda: backend.results)
        # The brain tries the same batch again while the hold stands.
        await backend.q.put(LiveEvent("tool_call", call_id="c2", name="act", args={"lines": LINES}))
        assert await until(lambda: len(backend.results) == 2)
        held = backend.results[1][2]
        assert held["ok"] is False and "held" in held["error"]
        assert session.acted == [["click 120 64"]], "nothing ran while it was held"
        # The person answers.
        await backend.q.put(LiveEvent("transcript_in", text="go ahead", final=True))
        await settle()
        assert live.barge_hold is False
        await backend.q.put(LiveEvent("tool_call", call_id="c3", name="act", args={"lines": LINES}))
        assert await until(lambda: len(session.acted) == 2)
        await live.close()
        return session, backend, live

    session, backend, live = asyncio.run(go())
    assert [s["why"] for s in live.metrics.barge_stops] == ["speech", "held"]
    assert session.acted[-1] == ["click 120 64"]


def test_a_new_instruction_while_held_is_not_the_stopped_work() -> None:
    async def go() -> tuple[Session, Backend, LiveAgent]:
        live, session, backend = setup()
        await live.start()
        await backend.q.put(LiveEvent("tool_call", call_id="c1", name="act", args={"lines": LINES}))
        assert await until(lambda: session.acted)
        await backend.q.put(LiveEvent("activity", active=True))
        assert await until(lambda: backend.results)
        session.gate.set()
        await backend.q.put(
            LiveEvent("tool_call", call_id="c2", name="act", args={"lines": ['click @"the other window"']})
        )
        assert await until(lambda: len(session.acted) == 2)
        await live.close()
        return session, backend, live

    session, backend, live = asyncio.run(go())
    assert session.acted[-1] == ["click 120 64"]
    assert [s["why"] for s in live.metrics.barge_stops] == ["speech"], "a new instruction is not a resume"
    assert live.barge_hold is False


def test_a_refusal_in_the_answer_is_not_permission() -> None:
    assert agent_mod.go_ahead("go ahead") is True
    assert agent_mod.go_ahead("yes, do it") is True
    assert agent_mod.go_ahead("sare chey") is True
    assert agent_mod.go_ahead("no, not that one") is False
    assert agent_mod.go_ahead("go ahead, no wait") is False, "a refusal anywhere in the sentence wins"
    assert agent_mod.go_ahead("open the other window") is False, "a new order is not a go-ahead"
