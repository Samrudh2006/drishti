"""One explicit turn per WebSocket. Audio chunks are raw mono PCM16LE at 24 kHz."""

import asyncio
import base64
import json
import os
import ssl
from dataclasses import asdict
from typing import Any, AsyncIterator, Sequence, cast
from urllib.parse import urlencode, urlparse

import certifi
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from drishti.config import ws_proxy

from drishti.engine.types import Frame, Message, ToolSpec

from .base import ProviderError, StreamTiming
from .errors import CONFIG, SERVER, own_failure, socket_failure
from .openai_responses import image_part


class OpenAIRealtime:
    supports_images = True
    supports_audio_in = True

    def __init__(
        self,
        model: str = "gpt-realtime-2.1",
        *,
        api_key: str | None = None,
        base_url: str = "https://api.openai.com/v1",
    ) -> None:
        self.model = model
        self.name = f"openai-realtime:{model}"
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
        audio: AsyncIterator[bytes] | None = None,
    ) -> AsyncIterator[str]:
        """Hand `audio` a finite async iterable of PCM chunks to stream an utterance."""
        self.timing = StreamTiming()
        key = self.api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            said = "no OpenAI API key (set OPENAI_API_KEY)"
            raise ProviderError(said, failure=own_failure(CONFIG, said, provider="openai-realtime", model=self.model))
        url = self.base_url.replace("https://", "wss://", 1) + "/realtime?" + urlencode({"model": self.model})
        try:
            self._ws_cm = connect(
                url,
                ssl=ssl.create_default_context(cafile=certifi.where()),
                additional_headers={"Authorization": f"Bearer {key}"},
                proxy=cast(Any, ws_proxy(url)),
            )
            ws = await self._ws_cm.__aenter__()
        except (OSError, TimeoutError, asyncio.TimeoutError, ConnectionClosed, InvalidHandshake, InvalidURI) as exc:
            # A handshake that never opened used to leave as a bare OSError, so the
            # failure reached a person with no adapter named and nothing about a retry.
            raise self._socket_failed(exc, connecting=True) from exc
        try:
            self.timing.mark_headers()

            async def send(kind: str, **fields: Any) -> None:
                await ws.send(json.dumps({"type": kind, **fields}))

            session = {
                "type": "realtime",
                "output_modalities": ["text"],
                "max_output_tokens": max_tokens,
                "audio": {
                    "input": {
                        "turn_detection": None,
                        "format": {"type": "audio/pcm", "rate": 24000},
                    }
                },
            }
            if tools:
                session["tools"] = [{"type": "function", **asdict(t)} for t in tools]
            instructions = [m.content for m in messages if m.role in ("system", "developer")]
            if instructions:
                session["instructions"] = "\n".join(instructions)
            await send("session.update", session=session)
            for message in messages:
                if message.role in ("system", "developer"):
                    continue
                kind = "output_text" if message.role == "assistant" else "input_text"
                await send(
                    "conversation.item.create",
                    item={
                        "type": "message",
                        "role": message.role,
                        "content": [{"type": kind, "text": message.content}],
                    },
                )
            for frame in images:
                await send(
                    "conversation.item.create",
                    item={
                        "type": "message",
                        "role": "user",
                        "content": [image_part(frame)],
                    },
                )
            size = 0
            if audio is not None:
                async for chunk in audio:
                    if chunk:
                        size += len(chunk)
                        await send(
                            "input_audio_buffer.append",
                            audio=base64.b64encode(chunk).decode("ascii"),
                        )
            if size:
                await send("input_audio_buffer.commit")
            await send("response.create")
            while True:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=60)
                except (TimeoutError, asyncio.TimeoutError) as exc:
                    # The exact case this adapter was reported for: a socket that went
                    # quiet used to raise a bare TimeoutError, so a stall read as "a
                    # timeout" with no model named and no answer about a retry.
                    raise self._socket_failed(exc, connecting=False) from exc
                except ConnectionClosed as exc:
                    raise self._socket_failed(exc, connecting=False) from exc
                event = json.loads(raw)
                if event["type"] == "response.output_text.delta":
                    self.timing.mark_token()
                    yield event["delta"]
                elif event["type"] == "error":
                    said = f"Realtime error: {event['error'].get('code')}"
                    raise ProviderError(
                        said, failure=own_failure(SERVER, said, provider="openai-realtime", model=self.model)
                    )
                elif event["type"] == "response.done":
                    self.timing.mark_done()
                    status = event["response"]["status"]
                    if status != "completed":
                        said = f"Realtime response: {status}"
                        raise ProviderError(
                            said, failure=own_failure(SERVER, said, provider="openai-realtime", model=self.model)
                        )
                    return
        finally:
            await self._ws_cm.__aexit__(None, None, None)

    def _socket_failed(self, exc: BaseException, *, connecting: bool) -> ProviderError:
        """A socket failure of this adapter, named for it, with the retry answer."""
        host = urlparse(self.base_url).netloc or "the OpenAI Realtime server"
        failure = socket_failure(exc, where=host, provider="openai-realtime", model=self.model, connecting=connecting)
        return ProviderError(failure.detail, failure=failure)


def create(model: str, config: Any) -> OpenAIRealtime:
    return OpenAIRealtime(
        model,
        api_key=config.api_key("openai"),
        base_url=config.base_url("openai") or "https://api.openai.com/v1",
    )
