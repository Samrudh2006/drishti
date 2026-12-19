"""Barge-in at the loop: what a cough does, and what an instruction does.

The state machine has its own tests in tests/test_turns.py; this file drives the
live agent's own handlers, so what it pins is the wiring - that a false
interruption plans nothing and restarts nothing, and that a real one stops the
voice in flight, cancels the backend's turn where it has one, and hands the words
on as the next instruction.

The limit this wiring cannot remove is asserted too: the protocol has one voice
media kind and no stop or flush, and the client has no speech of its own, so a
cough can truncate a sentence. Nothing here pretends otherwise.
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
AUDIO = b"\x00\x01" * 2400


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def now(self) -> float:
        self.t += 0.001
        return self.t


class Ring:
    def newest(self) -> Frame:
        return Frame(jpeg=JPEG, width=640, height=480, t=0.0, seq=1)

    async def wait_for(self, predicate: Any, timeout: float = 5.0) -> Any:
        await asyncio.sleep(3600)


class Session:
    def __init__(self) -> None:
        self.clock = Clock()
        self.ring = Ring()
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.acted: list[list[str]] = []
        self.live: Any = None

    async def emit(self, kind: str, **fields: Any) -> None:
        self.events.append((kind, fields))

    async def emit_media(self, kind: int, payload: bytes) -> None:
        self.events.append((f"media{kind}", {"bytes": len(payload)}))

    async def live_act(self, lines: list[str]) -> list[str]:
        self.acted.append(list(lines))
        return [f"{line} (ok)" for line in lines]

    async def live_stop(self, disconnected: bool = False) -> None:
        self.events.append(("live_stop", {}))


class Backend(FakeLiveBackend):
    """The scripted backend, with the turn-cancel a real provider has."""

    def __init__(self) -> None:
        super().__init__(script=[])
        self.cancelled = 0

    async def cancel(self) -> None:
        self.cancelled += 1


class Finder:
    async def find(self, target: str, *, wait_s: float = 1.5) -> Found:
        return Found(x=10, y=20, label=target, via="ax", ms=1.0)


def make() -> tuple[LiveAgent, Session, Backend]:
    session = Session()
    backend = Backend()
    live = LiveAgent(session, backend, Finder(), None, speak=True)  # type: ignore[arg-type]
    session.live = live
    return live, session, backend


def media(session: Session) -> int:
    return len([e for e in session.events if e[0] == "media3"])


def test_a_false_interruption_plans_nothing_and_does_not_restart_the_turn() -> None:
    """A cough, a door, or one "hmm": nothing is planned and the voice carries on."""

    async def go() -> None:
        live, session, backend = make()
        await live._on_audio_out(LiveEvent("audio_out", audio=AUDIO))
        assert media(session) == 1, "the voice is playing"
        assert live.turns.turn.speaking() is True

        await live._on_activity(LiveEvent("activity", active=True))
        await asyncio.sleep(0)  # the backend's cancel is a task, as a real one is
        assert backend.cancelled == 1, "speech over the voice stops the voice"
        assert live._speech_stopped is True

        # Nothing worth acting on was said.
        await live._on_transcript_in(LiveEvent("transcript_in", text="hmm", final=True))
        assert live.turns.turn.resumed == 1, "the machine called it a false interruption"
        assert session.acted == [], "a cough must not become an instruction"
        assert live._speech_stopped is False, "the turn carries on"

        await live._on_audio_out(LiveEvent("audio_out", audio=AUDIO))
        assert media(session) == 2, "the voice plays again; nothing was restarted"

    asyncio.run(go())


def test_a_real_interruption_stops_the_voice_and_the_words_become_the_next_instruction() -> None:
    async def go() -> None:
        live, session, backend = make()
        await live._on_audio_out(LiveEvent("audio_out", audio=AUDIO))
        await live._on_activity(LiveEvent("activity", active=True))
        await asyncio.sleep(0)
        assert backend.cancelled == 1 and live._speech_stopped is True

        # Long enough to be speech rather than a blip (MIN_BARGE_MS = 250).
        for _ in range(400):
            session.clock.now()
        await live._on_transcript_in(LiveEvent("transcript_in", text="open notepad", final=True))

        assert live.turns.turn.resumed == 0, "a real interruption is not resumed"
        assert any(
            kind == "live.transcript" and fields.get("text") == "open notepad"
            for kind, fields in session.events
        ), "the words go on as the next instruction"

        await live._on_audio_out(LiveEvent("audio_out", audio=AUDIO))
        assert media(session) == 1, "the stopped turn stays stopped"

    asyncio.run(go())


def test_the_protocol_can_stop_speech_and_the_client_still_does_not_speak_for_itself() -> None:
    """What the wire carries now, asserted rather than described.

    This test used to assert the opposite - one voice kind and no stop - because
    that was the limit behind a reply that could not be stopped. The wire carries
    voice_stop and voice_start now, so the limit it recorded is gone and what is
    left to hold is the shape: three brain-to-client voice kinds, a stop among
    them, and a client that still does not synthesize speech on its own.
    """
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    protocol = json.loads((root / "protocol" / "drishti-protocol.v1.json").read_text(encoding="utf-8"))
    kinds = protocol["x-media"]["kinds"]
    to_client = {entry["name"] for entry in kinds.values() if entry["direction"] == "brain-to-client"}
    assert to_client == {"voice_out", "voice_stop", "voice_start"}, to_client
    client_sources = list((root / "src" / "drishti" / "client").glob("*.py"))
    assert client_sources
    for path in client_sources:
        text = path.read_text(encoding="utf-8").lower()
        assert "texttospeech" not in text and "pyttsx" not in text, path
