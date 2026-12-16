"""One behaviour per live module, end to end where it can be reached without a network.

The point of this file is not that the modules import (test_everything_imports and
the package's own tests cover that) but that each one does its job: the resolver
turns a grid answer into a point on the frame the client will click, each realtime
backend builds its session config against a fake transport and refuses cleanly
with no key, and the agent drives one scripted utterance all the way to the lines
the session is asked to run.
"""

from __future__ import annotations

import asyncio
import io
from typing import Any

import pytest
from PIL import Image

from drishti.engine.live import agent as agent_mod
from drishti.engine.live import gemini, openai, resolve
from drishti.engine.live.fake import FakeLiveBackend
from drishti.engine.types import Frame, ToolSpec


def jpeg(width: int = 40, height: int = 20, colour: str = "white") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(buffer, "JPEG")
    return buffer.getvalue()


def frame(width: int = 1000, height: int = 500) -> Frame:
    return Frame(jpeg=jpeg(), width=width, height=height, t=0.0)


# ------------------------------------------------------------ resolve: the round trip


class GridProvider:
    """A grounding model that answers on the 0-1000 grid, like Gemini."""

    name = "gemini-3.5-flash"
    coordinate_space = "norm1000"

    def __init__(self, line: str) -> None:
        self.line = line
        self.timing = None

    async def stream(self, messages: Any, images: Any = (), max_tokens: int = 0) -> Any:
        for chunk in self.line:
            yield chunk


def test_a_grid_answer_comes_back_as_a_point_on_the_frame() -> None:
    """500,500 on a 0-1000 grid of a 1000x500 frame is the middle: 500,250."""
    import drishti.engine.live.resolve as R

    grounder = R.ProviderGrounder.__new__(R.ProviderGrounder)
    grounder.spec = "gemini-3.5-flash"
    grounder.provider = GridProvider("click 500 500\n")
    grounder.name = "gemini-3.5-flash"
    grounder.calls = 0
    grounder.input_tokens = 0
    grounder.output_tokens = 0
    point = asyncio.run(grounder.locate("the search box", frame(1000, 500)))
    assert point == (500, 250)


def test_a_grid_answer_scales_with_a_smaller_frame() -> None:
    import drishti.engine.live.resolve as R

    grounder = R.ProviderGrounder.__new__(R.ProviderGrounder)
    grounder.spec = "gemini-3.5-flash"
    grounder.provider = GridProvider("click 250 750\n")
    grounder.name = "gemini-3.5-flash"
    grounder.calls = 0
    grounder.input_tokens = 0
    grounder.output_tokens = 0
    assert asyncio.run(grounder.locate("something", frame(400, 200))) == (100, 150)


def test_a_grounder_that_says_it_cannot_find_it_finds_nothing() -> None:
    import drishti.engine.live.resolve as R

    grounder = R.ProviderGrounder.__new__(R.ProviderGrounder)
    grounder.spec = "gemini-3.5-flash"
    grounder.provider = GridProvider('say "not found"\n')
    grounder.name = "gemini-3.5-flash"
    grounder.calls = 0
    grounder.input_tokens = 0
    grounder.output_tokens = 0
    assert asyncio.run(grounder.locate("nothing", frame())) is None


# ------------------------------------------- openai and gemini: config and no key


def config(**kw: Any) -> Any:
    values = {"api_key": lambda self, vendor: "test-key", "base_url": lambda self, vendor: ""}
    values.update(kw)
    return type("Config", (), values)()


def test_openai_builds_its_session_config_without_a_network() -> None:
    backend = openai.OpenAIRealtimeBackend("gpt-realtime-2.1", api_key="test-key")
    update = backend.session_update(
        "you are an agent", [ToolSpec(name="act", description="run lines", parameters={"type": "object"})]
    )
    session = update["session"]
    assert update["type"] == "session.update"
    assert session["instructions"] == "you are an agent"
    assert session["output_modalities"] == ["text"], "it does not speak unless asked"
    assert session["audio"]["input"]["format"]["rate"] == 24_000
    assert session["audio"]["input"]["turn_detection"]["type"] == "server_vad"
    assert session["tools"][0]["name"] == "act"
    assert backend.url().startswith("wss://")


def test_openai_without_a_key_is_refused_before_any_connection() -> None:
    with pytest.raises(openai.ProviderError) as caught:
        openai.OpenAIRealtimeBackend("gpt-realtime-2.1", api_key=None)
    assert "key" in str(caught.value).lower()


def test_openai_create_without_a_key_is_refused_cleanly() -> None:
    with pytest.raises(openai.ProviderError):
        openai.create("", config(api_key=lambda self, vendor: None))


def test_gemini_builds_its_session_config_without_a_network() -> None:
    backend = gemini.GeminiLiveBackend("gemini-4-live", api_key="test-key")
    assert backend.name == "gemini-live:gemini-4-live"
    assert backend.audio_rate == 16_000
    assert backend.max_fps == 1.0


def test_gemini_without_a_key_is_refused_before_any_connection() -> None:
    with pytest.raises(gemini.ProviderError) as caught:
        gemini.GeminiLiveBackend("gemini-4-live", api_key=None)
    assert "key" in str(caught.value).lower()


def test_gemini_create_without_a_key_is_refused_cleanly() -> None:
    with pytest.raises(gemini.ProviderError):
        gemini.create("", config(api_key=lambda self, vendor: None))


def test_gemini_sends_nothing_before_it_is_connected() -> None:
    """A send before connect says so instead of raising AttributeError on None."""
    backend = gemini.GeminiLiveBackend("gemini-4-live", api_key="test-key")
    with pytest.raises(gemini.ProviderError):
        asyncio.run(backend.send_text("hello"))


# ----------------------------------------------------- agent: one utterance, end to end


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        self.t += 0.001
        return self.t


class Ring:
    def __init__(self, one: Frame) -> None:
        self.one = one

    async def wait_for(self, predicate: Any, timeout: float = 5) -> Any:
        await asyncio.sleep(3600)  # the agent sends no frames in this test

    def newest(self) -> Frame:
        return self.one


class Session:
    """Only what the agent's act path asks of a session."""

    def __init__(self, one: Frame) -> None:
        self.clock = Clock()
        self.ring = Ring(one)
        self.acted: list[list[str]] = []
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.live: Any = None
        self.stopped = 0

    def live_turn(self) -> Any:
        class Turn:
            def __enter__(self) -> bool:
                return True

            def __exit__(self, *exc: Any) -> None:
                return None

        return Turn()

    async def live_act(self, lines: list[str]) -> list[str]:
        self.acted.append(list(lines))
        # The brain appends the outcome to each line it ran; a bare "ok" would be
        # unreadable to act_failed(), which fails closed on purpose.
        return [f"{line} (ok)" for line in lines]

    async def emit(self, kind: str, **fields: Any) -> None:
        self.events.append((kind, fields))

    async def emit_media(self, kind: int, data: bytes) -> None:
        self.events.append((f"media{kind}", {}))

    async def live_stop(self, disconnected: bool = False) -> None:
        self.stopped += 1


class Finder:
    """The resolver, answering with a fixed point for any description."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def find(self, target: str, *, wait_s: float = 1.5) -> Any:
        self.asked.append(target)
        return resolve.Found(x=120, y=64, label=target, via="ax", ms=1.0)


def test_one_scripted_utterance_reaches_the_session_as_lines() -> None:
    """Speech in, the scripted tool call out, and the session asked to run the
    lines with the target resolved to a point."""

    async def go() -> tuple[Session, Finder, Any]:
        session = Session(frame(1000, 500))
        finder = Finder()
        backend = FakeLiveBackend(silence_ms=10)
        live = agent_mod.LiveAgent(session, backend, finder, None)  # type: ignore[arg-type]
        session.live = live
        await live.start()
        await live.audio_q.put(b"\x00\x0c" * 1200)  # 100 ms of speech (3000-ish samples)
        await live.audio_q.put(b"\x00\x00" * 2400)  # 200 ms of quiet
        for _ in range(50):
            if session.acted:
                break
            await asyncio.sleep(0.02)
        await live.close()
        return session, finder, live

    session, finder, live = asyncio.run(go())
    assert finder.asked == ["search field"], "the description in the line was looked up"
    assert session.acted, "the session was asked to act"
    assert session.acted == [["click 120 64"], ['type "Jev"'], ["press enter"]], (
        "each line goes to the session on its own, and the description became a point"
    )
    assert live.metrics.errors == []
