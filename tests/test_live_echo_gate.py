"""The stop path asks the gate: our own speech leaves the action running.

Both cases are driven through the real path - `feed_audio` -> the audio pump ->
the backend's own voice detector -> an activity event -> `_stop_for_speech` - with
the scripted backend that answers to energy the way a provider does. The only
thing swapped is the gate's verdict, because the gate has its own tests.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.engine.live.agent import LiveAgent
from drishti.engine.live.base import LiveEvent
from drishti.engine.live.fake import FakeLiveBackend
from drishti.engine.live.resolve import Found
from drishti.engine.types import Frame

JPEG = b"\xff\xd8\xff\xd9"
LINES = ['click @"search field"', 'type "Jev"', "press enter"]
LOUD = (b"\x40\x1f" * 12000)  # 24 kHz PCM16, well above the energy floor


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


class ScriptedVoice:
    """The gate's answer, fixed for the test. The gate itself is tested elsewhere."""

    def __init__(self, verdict: str) -> None:
        self.verdict = verdict
        self.asked = 0

    def heard(self, pcm: bytes, *, now: float = 0.0) -> str:
        self.asked += 1
        return self.verdict


async def until(predicate: Any, timeout: float = 2.0) -> bool:
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if predicate():
            return True
        await asyncio.sleep(0.005)
    return False


def run_case(verdict: str) -> tuple[Session, LiveAgent]:
    async def go() -> tuple[Session, LiveAgent]:
        session = Session()
        backend = FakeLiveBackend(script=[[("act", {"lines": LINES})]])
        voice = ScriptedVoice(verdict)
        live = LiveAgent(session, backend, Finder(), None, voice=voice)  # type: ignore[arg-type]
        session.live = live
        await live.start()
        # The provider calls an acting tool, so an action is genuinely in flight
        # before any audio arrives: this is the case the gate exists for.
        await backend.q.put(LiveEvent("tool_call", call_id="c1", name="act", args={"lines": LINES}))
        assert await until(lambda: session.acted), "the action never started"
        # Now the microphone hears something.
        for _ in range(3):
            live.feed_audio(LOUD)
            await asyncio.sleep(0.01)
        await until(lambda: live.metrics.speech_events or live.metrics.echo_dropped, timeout=1.0)
        await asyncio.sleep(0.05)
        state = (session.acted, live.metrics.barge_stops, live.metrics.echo_dropped, live.barge_hold)
        await live.close()
        assert state is not None
        return session, live

    return asyncio.run(go())


def test_our_own_voice_does_not_stop_our_own_action() -> None:
    session, live = run_case("self")
    assert live.metrics.echo_dropped > 0, "the gate's verdict was never asked for"
    assert live.metrics.barge_stops == [], "our own speech stopped the action"
    assert live.barge_hold is False


def test_a_person_speaking_over_us_still_stops_the_action() -> None:
    session, live = run_case("other")
    assert live.metrics.echo_dropped == 0
    assert [s["why"] for s in live.metrics.barge_stops] == ["speech"], "a person must still stop it"
    assert live.barge_hold is True


def test_the_live_path_feeds_the_gate_what_it_plays() -> None:
    """The gate can only compare against what it was told we played.

    A caller that never feeds the reference is not left with a broken gate - with
    nothing to compare against every block is somebody else, so the caller falls
    back to its own rule - but it is a gate that cannot do its job. This is the
    wire that makes it able to.
    """
    from drishti.voice.echo import PersonVoice, Reference, SelfVoiceGate

    async def go() -> tuple[int, str]:
        session = Session()
        backend = FakeLiveBackend(script=[])
        voice = PersonVoice(SelfVoiceGate(Reference(), comparison="mel", consecutive_other_ms=480))
        live = LiveAgent(session, backend, Finder(), None, speak=True, voice=voice)  # type: ignore[arg-type]
        session.live = live
        await live.start()
        await live._on_audio_out(LiveEvent("audio_out", audio=b"\x10\x00" * 1600))
        played = voice.gate.reference.played_samples
        await live.close()
        return played, voice.gate.comparison

    played, comparison = asyncio.run(go())
    assert played == 1600, f"the gate was told about {played} samples of our own audio"
    assert comparison == "mel"


def test_a_caller_that_passes_nothing_keeps_todays_behaviour() -> None:
    """The gate is on for the barge-in path only; everyone else is untouched."""
    async def go() -> Any:
        session = Session()
        live = LiveAgent(session, FakeLiveBackend(script=[]), Finder(), None)  # type: ignore[arg-type]
        session.live = live
        await live.start()
        voice = live.voice
        await live.close()
        return voice

    assert asyncio.run(go()) is None
