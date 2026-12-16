"""Anthropic Messages, streamed.

The system prompt travels in its own field, the conversation carries no system
turn, and images sit before the text of the last user turn. Deltas are text
only: a thinking or tool block is skipped, not printed into the command stream.
"""

from __future__ import annotations

from typing import Any, AsyncIterator, Sequence

from .wire import ProviderError, StreamTiming, events

API_VERSION = "2023-06-01"
DEFAULT_BASE = "https://api.anthropic.com/v1"


def body(model: str, messages: Sequence[Any], images: Sequence[Any], max_tokens: int) -> dict[str, Any]:
    """The Messages request for one turn."""
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    turns: list[dict[str, Any]] = [
        {"role": m.role, "content": [{"type": "text", "text": m.content}]} for m in messages if m.role != "system"
    ]
    if images:
        if not turns or turns[-1]["role"] != "user":
            turns.append({"role": "user", "content": []})
        blocks: list[dict[str, Any]] = [
            {"type": "image", "source": {"type": "base64", "media_type": f.mime, "data": f.b64()}} for f in images
        ]
        turns[-1]["content"] = blocks + turns[-1]["content"]
    payload: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "messages": turns, "stream": True}
    if system:
        payload["system"] = system
    return payload


class AnthropicProvider:
    """One Anthropic model, answering one turn at a time."""

    supports_images = True
    supports_audio_in = False
    coordinate_space = "pixels"

    def __init__(self, model: str, api_key: str | None, base_url: str = DEFAULT_BASE) -> None:
        self.model = model
        self.name = f"anthropic:{model}"
        self.vendor = "anthropic"
        self._key = api_key
        self.base_url = (base_url or DEFAULT_BASE).rstrip("/")
        self.timing = StreamTiming()

    def headers(self) -> dict[str, str]:
        if not self._key:
            raise ProviderError("no Anthropic API key (set ANTHROPIC_API_KEY)")
        return {"x-api-key": self._key, "anthropic-version": API_VERSION, "content-type": "application/json"}

    async def stream(
        self,
        messages: list[Any],
        *,
        images: Sequence[Any] = (),
        tools: Sequence[Any] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        """Yield text deltas, then mark the end. Never yields an empty delta."""
        self.timing = StreamTiming()
        payload = body(self.model, messages, images, max_tokens)
        async for event in events(
            f"{self.base_url}/messages",
            headers=self.headers(),
            payload=payload,
            timing=self.timing,
            base_url=self.base_url,
        ):
            kind = event.get("type")
            if kind == "content_block_delta":
                delta = event.get("delta")
                if not isinstance(delta, dict):
                    raise ProviderError("Anthropic sent an invalid content block delta")
                if delta.get("type") != "text_delta":
                    continue
                text = delta.get("text")
                if not isinstance(text, str):
                    raise ProviderError("Anthropic sent an invalid content block delta")
                if text:
                    self.timing.saw_text()
                    yield text
            elif kind == "message_start":
                usage = (event.get("message") or {}).get("usage") or {}
                self.timing.input_tokens = usage.get("input_tokens")
            elif kind == "message_delta":
                self.timing.output_tokens = (event.get("usage") or {}).get("output_tokens")
            elif kind == "error":
                detail = event.get("error") or {}
                raise ProviderError(f"Anthropic error: {detail.get('type', 'unknown')}")
            elif kind == "message_stop":
                self.timing.saw_end()
                return
        # A stream that ends without message_stop was cut, not finished: say so
        # rather than let the brain treat a half reply as a complete one.
        raise ProviderError("Anthropic stream ended before message_stop")
