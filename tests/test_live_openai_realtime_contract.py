"""The OpenAI Realtime backend: the wire it sends, the items it retires, and the
events it turns into the session's own vocabulary.

The shapes asserted here are OpenAI's Realtime API, not this file's idea of it:
`session.update` with server VAD, `input_image` conversation items, and
`conversation.item.delete` when the context has to make room.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json

import pytest
from PIL import Image

from drishti.engine.live import openai as realtime
from drishti.engine.provider.base import ProviderError
from drishti.engine.types import Frame, ToolSpec


class FakeWS:
    def __init__(self, inbox: list[str] | None = None) -> None:
        self.sent: list[dict[str, object]] = []
        self.inbox = list(inbox or [])

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))

    async def recv(self) -> str:
        if not self.inbox:
            raise realtime.ConnectionClosed(None, None)  # type: ignore[arg-type]
        return self.inbox.pop(0)


def backend(**kwargs: object) -> realtime.OpenAIRealtimeBackend:
    base: dict[str, object] = {"api_key": "test-key"}
    base.update(kwargs)
    return realtime.OpenAIRealtimeBackend(**base)  # type: ignore[arg-type]


def connected(ws: FakeWS, **kwargs: object) -> realtime.OpenAIRealtimeBackend:
    live = backend(**kwargs)
    live._ws = ws
    return live


def a_frame(meta: dict[str, object] | None = None) -> Frame:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 20, 30)).save(buf, "JPEG")
    return Frame(jpeg=buf.getvalue(), width=8, height=8, t=0.0, meta=meta or {})


def test_no_key_is_a_sentence_naming_the_vendor() -> None:
    with pytest.raises(ProviderError) as caught:
        realtime.OpenAIRealtimeBackend(api_key=None)
    assert "no openai API key" in str(caught.value)


def test_the_socket_url_is_wss_and_carries_the_model() -> None:
    live = backend(model="gpt-realtime-2.1")
    assert live.url() == "wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1"
    assert live.name == "openai-realtime:gpt-realtime-2.1"


def test_the_session_update_asks_for_server_vad_and_keeps_the_text_modality_by_default() -> None:
    live = backend(silence_ms=250)
    update = live.session_update("be careful", [])
    assert update["type"] == "session.update"
    session = update["session"]
    assert session["type"] == "realtime"
    assert session["instructions"] == "be careful"
    assert session["output_modalities"] == ["text"]
    assert session["audio"]["input"]["turn_detection"] == {
        "type": "server_vad",
        "silence_duration_ms": 250,
        "create_response": True,
        "interrupt_response": True,
    }
    assert session["audio"]["input"]["format"] == {"type": "audio/pcm", "rate": 24000}
    assert session["audio"]["input"]["transcription"] == {"model": "gpt-4o-mini-transcribe"}


def test_speaking_out_loud_changes_the_modality_and_no_transcription_is_omitted() -> None:
    session = backend(speak=True, transcribe=None).session_update("hi", [])["session"]
    assert session["output_modalities"] == ["audio"]
    assert "transcription" not in session["audio"]["input"]


def test_tools_are_sent_as_functions_with_their_parameters() -> None:
    tool = ToolSpec(name="click", description="click a control", parameters={"type": "object", "properties": {}})
    session = backend().session_update("hi", [tool])["session"]
    assert session["tools"] == [
        {
            "type": "function",
            "name": "click",
            "description": "click a control",
            "parameters": {"type": "object", "properties": {}},
        }
    ]
    assert session["tool_choice"] == "auto"


def test_sending_before_connecting_is_refused_rather_than_swallowed() -> None:
    with pytest.raises(ProviderError) as caught:
        asyncio.run(backend().send_text("hello"))
    assert "not connected" in str(caught.value)


def test_audio_is_appended_as_base64_pcm() -> None:
    ws = FakeWS()
    live = connected(ws)
    asyncio.run(live.send_audio(b"\x00\x01" * 800, 16_000))
    payload = ws.sent[0]
    assert payload["type"] == "input_audio_buffer.append"
    assert base64.b64decode(str(payload["audio"]))[:2] == b"\x00\x01"


def test_a_crop_is_refused_until_a_full_screen_has_been_sent() -> None:
    ws = FakeWS()
    live = connected(ws)
    assert asyncio.run(live.send_frame(a_frame({"crop": [0, 0, 4, 4]}))) is False
    assert ws.sent == []


def test_a_full_frame_is_an_image_item_and_the_note_goes_first() -> None:
    ws = FakeWS()
    live = connected(ws)
    assert asyncio.run(live.send_frame(a_frame(), note="the browser is in front")) is True
    item = ws.sent[0]["item"]
    assert ws.sent[0]["type"] == "conversation.item.create"
    assert item["role"] == "user"
    assert item["content"][0] == {"type": "input_text", "text": "the browser is in front"}
    assert item["content"][1]["type"] == "input_image"
    assert str(item["content"][1]["image_url"]).startswith("data:image/jpeg;base64,")
    assert live.frames_sent == 1


def test_the_oldest_image_is_retired_once_the_context_is_full() -> None:
    ws = FakeWS()
    live = connected(ws)
    live.prefers_crops = False
    for _ in range(3):
        asyncio.run(live.send_frame(a_frame()))
    deletes = [payload for payload in ws.sent if payload["type"] == "conversation.item.delete"]
    assert len(deletes) == 1
    assert deletes[0]["item_id"] == "img_000001"


def test_events_become_the_sessions_own_vocabulary() -> None:
    ws = FakeWS([
        json.dumps({"type": "response.output_text.delta", "delta": "Hel"}),
        json.dumps({"type": "input_audio_buffer.speech_started"}),
        json.dumps(
            {"type": "response.function_call_arguments.done", "call_id": "c1", "name": "click", "arguments": '{"id": 4}'}
        ),
        json.dumps(
            {"type": "response.function_call_arguments.done", "call_id": "c2", "name": "click", "arguments": "{not json"}
        ),
        json.dumps({"type": "response.done", "response": {"status": "cancelled", "usage": {"input_tokens": 7}}}),
    ])
    live = connected(ws)

    async def drain() -> list[realtime.LiveEvent]:
        seen = []
        async for event in live.events():
            seen.append(event)
            if event.kind == "turn_complete":
                return seen
        return seen

    seen = asyncio.run(drain())
    assert [event.kind for event in seen] == [
        "transcript_out",
        "activity",
        "tool_call",
        "tool_call",
        "interrupted",
        "usage",
        "turn_complete",
    ]
    assert seen[0].text == "Hel"
    assert seen[1].active is True
    assert seen[2].args == {"id": 4}
    assert seen[3].args == {"_raw": "{not json"}
    assert seen[5].usage.in_text == 7


def test_a_closed_socket_is_an_error_event_then_a_close() -> None:
    live = connected(FakeWS([]))

    async def first_two() -> list[realtime.LiveEvent]:
        seen = []
        async for event in live.events():
            seen.append(event)
            if event.kind == "closed":
                return seen
        return seen

    seen = asyncio.run(first_two())
    assert [event.kind for event in seen] == ["error", "closed"]
