"""Anthropic Messages, streamed over httpx."""

from __future__ import annotations

from typing import Any, AsyncIterator, Sequence

from drishti.engine.types import Frame, Message, ToolSpec

from ._http import sse_json
from .base import ProviderError, StreamTiming
from .errors import CONFIG, NO_REPLY, SERVER, own_failure

API_VERSION = "2023-06-01"


def build_payload(model: str, messages: list[Message], images: Sequence[Frame], max_tokens: int) -> dict[str, Any]:
    """System turns become `system`; frames ride in front of the last user turn."""
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    convo: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            continue
        convo.append({"role": m.role, "content": [{"type": "text", "text": m.content}]})
    if images:
        if not convo or convo[-1]["role"] != "user":
            convo.append({"role": "user", "content": []})
        blocks = [
            {"type": "image", "source": {"type": "base64", "media_type": f.mime, "data": f.b64()}} for f in images
        ]
        convo[-1]["content"] = blocks + convo[-1]["content"]
    payload: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "messages": convo, "stream": True}
    if system:
        payload["system"] = system
    return payload


class AnthropicProvider:
    supports_images = True
    supports_audio_in = False

    def __init__(self, model: str, api_key: str | None, base_url: str):
        self.model = model
        self.name = f"anthropic:{model}"
        self._key = api_key
        self.base_url = base_url
        self.timing = StreamTiming()

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        if not self._key:
            raise ProviderError(
                "no Anthropic API key (set ANTHROPIC_API_KEY)",
                failure=own_failure(
                    CONFIG, "no Anthropic API key (set ANTHROPIC_API_KEY)", provider="anthropic", model=self.model
                ),
            )
        self.timing = StreamTiming()
        headers = {"x-api-key": self._key, "anthropic-version": API_VERSION, "content-type": "application/json"}
        payload = build_payload(self.model, messages, images, max_tokens)
        async for ev in sse_json(
            f"{self.base_url}/messages",
            headers=headers,
            payload=payload,
            timing=self.timing,
            base_url=self.base_url,
            provider="anthropic",
            model=self.model,
        ):
            kind = ev.get("type")
            if kind == "content_block_delta":
                delta = ev.get("delta")
                if not isinstance(delta, dict):
                    raise _refused("Anthropic sent an invalid content block delta", self.model)
                if delta.get("type") != "text_delta":
                    continue
                text = delta.get("text")
                if not isinstance(text, str):
                    raise _refused("Anthropic sent an invalid content block delta", self.model)
                if text:
                    self.timing.mark_token()
                    yield text
            elif kind == "message_start":
                usage = ev.get("message", {}).get("usage", {})
                self.timing.input_tokens = usage.get("input_tokens")
            elif kind == "message_delta":
                self.timing.output_tokens = ev.get("usage", {}).get("output_tokens")
            elif kind == "error":
                said = f"Anthropic error: {ev.get('error', {}).get('type', 'unknown')}"
                raise ProviderError(said, failure=own_failure(SERVER, said, provider="anthropic", model=self.model))
            elif kind == "message_stop":
                self.timing.mark_done()
                return
        raise _refused("Anthropic stream ended before message_stop", self.model)


def _refused(detail: str, model: str) -> ProviderError:
    """A reply that was not a reply: worth another try, and named for this adapter."""
    return ProviderError(detail, failure=own_failure(NO_REPLY, detail, provider="anthropic", model=model))


def create(model: str, config: Any) -> AnthropicProvider:
    return AnthropicProvider(model, config.api_key("anthropic"), config.base_url("anthropic"))
