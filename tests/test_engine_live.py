"""What the live lane's shared types, its scripted backend and its Qwen backend do.

Live mode is one always-on realtime session: audio and screen frames go in, events
come out. This file pins the parts of that lane that can be exercised without a
network: the usage arithmetic and prices, the PCM resampler, the scripted backend
that the offline benches drive the whole loop through, and the Qwen backend's
request shapes.

The package is named once, so pointing LIVE at our package runs the same tests.
"""

from __future__ import annotations

import asyncio
import base64
import importlib
import os
from typing import Any

import pytest

LIVE = os.environ.get("DRISHTI_LIVE_PACKAGE", "drishti.engine.live")


def sub(name: str) -> Any:
    return importlib.import_module(f"{LIVE}.{name}")


def pcm(samples: list[int]) -> bytes:
    import array

    return array.array("h", samples).tobytes()


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# ------------------------------------------------------------------ usage and cost


def test_usage_adds_up_by_modality() -> None:
    base = sub("base")
    a = base.Usage(in_text=10, in_audio=20, out_text=5)
    b = base.Usage(in_image=3, out_audio=7)
    a.add(b)
    assert (a.in_text, a.in_audio, a.in_image, a.out_text, a.out_audio) == (10, 20, 3, 5, 7)
    assert a.total() == 45


def test_a_session_costs_what_the_price_table_says() -> None:
    base = sub("base")
    u = base.Usage(in_text=1_000_000, out_text=1_000_000)
    price = base.PRICES["gpt-6-luna"]
    assert u.cost("gpt-6-luna") == pytest.approx(price["in_text"] + price["out_text"])


def test_an_unpriced_model_costs_nothing_rather_than_guessing() -> None:
    assert sub("base").Usage(in_text=10**6).cost("some-model-we-do-not-know") == 0.0


def test_every_price_row_has_every_modality() -> None:
    base = sub("base")
    for model, row in base.PRICES.items():
        assert set(row) == {"in_text", "in_audio", "in_image", "out_text", "out_audio"}, model


# --------------------------------------------------------------------- the resampler


def test_resampling_to_the_same_rate_changes_nothing() -> None:
    base = sub("base")
    data = pcm([1, 2, 3, 4])
    assert base.resample_pcm16(data, 24_000, 24_000) is data


def test_resampling_nothing_gives_nothing() -> None:
    assert sub("base").resample_pcm16(b"", 48_000, 16_000) == b""


def test_resampling_down_shortens_the_audio_by_the_ratio() -> None:
    base = sub("base")
    data = pcm([1000] * 480)  # 480 samples at 48 kHz is 10 ms
    out = base.resample_pcm16(data, 48_000, 16_000)
    assert len(out) // 2 == 160, "a third of the samples, and each still two bytes"


def test_resampling_up_lengthens_the_audio_by_the_ratio() -> None:
    out = sub("base").resample_pcm16(pcm([1000] * 160), 16_000, 24_000)
    assert len(out) // 2 == 240


def test_resampling_keeps_a_steady_tone_steady() -> None:
    base = sub("base")
    import array

    out = array.array("h")
    out.frombytes(base.resample_pcm16(pcm([1000] * 480), 48_000, 16_000))
    assert all(abs(sample - 1000) <= 1 for sample in out)


# ------------------------------------------------------------------ event shapes


def test_an_event_starts_empty_and_keeps_what_it_is_given() -> None:
    base = sub("base")
    quiet = base.LiveEvent("activity")
    assert (quiet.text, quiet.final, quiet.call_id, quiet.args, quiet.audio) == ("", False, "", {}, b"")
    said = base.LiveEvent("transcript_in", text="hello", final=True)
    assert (said.kind, said.text, said.final) == ("transcript_in", "hello", True)


# --------------------------------------------------------------- the scripted backend


def test_the_scripted_backend_is_built_at_the_stated_rate() -> None:
    fake = sub("fake")
    backend = fake.FakeLiveBackend()
    assert backend.name == "fake:fixture"
    assert (backend.audio_rate, backend.max_fps, backend.prefers_crops) == (24_000, 1.0, False)


def test_the_scripted_backend_remembers_what_it_was_connected_with() -> None:
    fake = sub("fake")
    types = importlib.import_module("drishti.engine.types")
    tool = types.ToolSpec(name="act", description="run lines", parameters={"type": "object"})
    backend = fake.FakeLiveBackend()
    run(backend.connect("you are an agent", [tool]))
    assert backend.system == "you are an agent"
    assert backend.tools == ["act"]


def test_quiet_audio_produces_nothing() -> None:
    fake = sub("fake")
    backend = fake.FakeLiveBackend()
    run(backend.send_audio(pcm([0] * 2400), 24_000))
    assert backend.q.empty(), "silence is not an utterance"


def test_speech_then_silence_produces_an_utterance_and_the_scripted_calls() -> None:
    fake = sub("fake")

    async def go() -> list[Any]:
        backend = fake.FakeLiveBackend(silence_ms=10)
        await backend.connect("s", [])
        await backend.send_audio(pcm([3000] * 2400), 24_000)  # speech
        await backend.send_audio(pcm([0] * 2400), 24_000)  # 100 ms of quiet, over the threshold
        events = []
        while not backend.q.empty():
            events.append(await backend.q.get())
        await asyncio.sleep(0)
        while not backend.q.empty():
            events.append(await backend.q.get())
        return events

    events = run(go())
    kinds = [event.kind for event in events]
    assert kinds[0] == "activity" and events[0].active is True, "it hears the speech start"
    assert "activity" in kinds and any(e.kind == "activity" and e.active is False for e in events)
    transcript = [e for e in events if e.kind == "transcript_in"]
    assert transcript and transcript[0].final is True
    assert transcript[0].text == "(utterance 1)"
    calls = [e for e in events if e.kind == "tool_call"]
    assert calls and calls[0].name == "act"
    assert calls[0].args["lines"][0].startswith("click ")


def test_a_frame_sent_to_the_scripted_backend_is_counted() -> None:
    fake = sub("fake")
    types = importlib.import_module("drishti.engine.types")
    backend = fake.FakeLiveBackend()
    assert run(backend.send_frame(types.Frame(jpeg=b"x", width=10, height=10, t=0.0))) is True
    assert backend.frames_sent == 1


def test_text_sent_to_the_scripted_backend_is_answered_and_ends_the_turn() -> None:
    fake = sub("fake")

    async def go() -> list[Any]:
        backend = fake.FakeLiveBackend()
        await backend.send_text("hello")
        return [await backend.q.get(), await backend.q.get()]

    events = run(go())
    assert [event.kind for event in events] == ["transcript_out", "turn_complete"]


def test_a_tool_result_is_remembered_and_reported_as_usage() -> None:
    fake = sub("fake")

    async def go() -> Any:
        backend = fake.FakeLiveBackend()
        await backend.send_tool_result("call_1", "act", {"ok": True})
        return await backend.q.get()

    event = run(go())
    assert event.kind == "usage" and event.usage is not None


def test_closing_the_scripted_backend_ends_its_events() -> None:
    fake = sub("fake")

    async def go() -> list[Any]:
        backend = fake.FakeLiveBackend()
        seen = []

        async def drain() -> None:
            async for event in backend.events():
                seen.append(event.kind)

        task = asyncio.create_task(drain())
        await asyncio.sleep(0)
        await backend.close()
        await asyncio.wait_for(task, 1.0)
        return seen

    assert run(go()) == ["closed"]


def test_the_scripted_backend_is_named_after_its_spec() -> None:
    fake = sub("fake")
    assert fake.create("", None).model == "fixture"
    assert fake.create("mine", None).name == "fake:mine"


# --------------------------------------------------------------------- Qwen's shapes


def qwen_backend(**kw: Any) -> Any:
    qwen = sub("qwen")
    config = type("Config", (), {"api_key": lambda self, vendor: "key", "base_url": lambda self, vendor: ""})()
    backend = qwen.create("", config, **kw)
    backend._sent = []

    async def record(payload: dict) -> None:
        backend._sent.append(payload)

    backend._send = record
    return backend


def test_qwen_listens_on_a_websocket_at_its_own_url() -> None:
    backend = qwen_backend()
    assert backend.url().startswith("wss://")
    assert "model=" in backend.url()
    assert backend.audio_rate == 16_000


def test_qwen_session_update_asks_for_server_vad_and_the_tools() -> None:
    types = importlib.import_module("drishti.engine.types")
    backend = qwen_backend()
    update = backend.session_update("be helpful", [types.ToolSpec(name="act", description="d", parameters={})])
    session = update["session"]
    assert update["type"] == "session.update"
    assert session["turn_detection"]["type"] == "server_vad"
    assert session["input_audio_format"] == "pcm16"
    assert session["tools"][0]["name"] == "act"


def test_qwen_resamples_audio_to_its_rate_and_sends_it_base64() -> None:
    backend = qwen_backend()
    run(backend.send_audio(pcm([1000] * 480), 48_000))
    sent = backend._sent[0]
    assert sent["type"] == "input_audio_buffer.append"
    assert len(base64.b64decode(sent["audio"])) // 2 == 160, "48 kHz in, 16 kHz out"


def test_qwen_sends_a_frame_as_an_image_append_and_counts_it() -> None:
    types = importlib.import_module("drishti.engine.types")
    backend = qwen_backend()
    assert run(backend.send_frame(types.Frame(jpeg=b"abc", width=10, height=10, t=0.0))) is True
    assert backend._sent[0]["type"] == "input_image_buffer.append"
    assert backend.frames_sent == 1


def test_qwen_without_a_key_is_refused_cleanly() -> None:
    qwen = sub("qwen")
    config = type("Config", (), {"api_key": lambda self, vendor: None, "base_url": lambda self, vendor: ""})()
    with pytest.raises(Exception) as caught:
        qwen.create("", config)
    assert "key" in str(caught.value).lower()
