"""Chat Completions, streamed: Ollama, LM Studio, vLLM, OpenRouter, DeepSeek.

One wire format serves every server that speaks `/v1/chat/completions`; what
differs is the payload knobs. Thinking is off wherever it can be turned off,
because a control loop would rather have the first command line in 300 ms than
a paragraph of reasoning before it.
"""

from __future__ import annotations

import re
from typing import Any, AsyncIterator, Sequence
from urllib.parse import urlsplit

from .wire import ProviderError, StreamTiming, events, is_loopback

OLLAMA_PORT = 11434
NORM1000 = "norm1000"
PIXELS = "pixels"

# Ollama reads `reasoning_effort` on /v1/chat/completions and `think` on
# /api/chat, and ignores fields it does not know. Send both so whichever
# version is running reads one of them.
OLLAMA_THINK_OFF: dict[str, Any] = {"reasoning_effort": "none", "think": False}


def coordinate_space(model: str) -> str:
    """Which grid a model writes points on when it is not asked for pixels.

    Qwen3-VL uses a relative 0-1000 grid; Gemini models do the same whatever
    the prompt says; DeepSeek lands on targets only on the grid. Everything
    else is answered in pixels.
    """
    name = model.lower().rsplit("/", 1)[-1]
    if re.match(r"qwen3-vl(?:$|[:-])", name):
        return NORM1000
    return NORM1000 if "gemini" in model.lower() else PIXELS


def body(model: str, messages: Sequence[Any], images: Sequence[Any], max_tokens: int) -> dict[str, Any]:
    """The Chat Completions request for one turn."""
    turns: list[dict[str, Any]] = [{"role": m.role, "content": m.content} for m in messages]
    if images:
        if not turns or turns[-1]["role"] != "user":
            turns.append({"role": "user", "content": ""})
        text = turns[-1]["content"]
        parts: list[dict[str, Any]] = [{"type": "image_url", "image_url": {"url": f.data_url()}} for f in images]
        if text:
            parts.append({"type": "text", "text": text})
        turns[-1]["content"] = parts
    return {
        "model": model,
        "messages": turns,
        "stream": True,
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "stream_options": {"include_usage": True},
    }


def is_ollama(vendor: str, base_url: str) -> bool:
    """The `ollama:` spec, or any compatible spec at Ollama's port on this box."""
    if vendor == "ollama":
        return True
    try:
        parts = urlsplit(base_url)
        return parts.port == OLLAMA_PORT and is_loopback(parts.hostname)
    except ValueError:
        return False


class OpenAIProvider:
    """One Chat Completions endpoint, answering one turn at a time."""

    supports_images = True
    supports_audio_in = False

    def __init__(
        self,
        model: str,
        api_key: str | None,
        base_url: str,
        *,
        vendor: str = "openai-compatible",
        think_off: bool = False,
        reasoning_effort: str = "",
    ) -> None:
        self.model = model
        self.vendor = vendor
        self.name = f"{vendor}:{model}"
        self._key = api_key
        self.base_url = (base_url or "").rstrip("/")
        self.think_off = think_off
        self.reasoning_effort = reasoning_effort.strip()
        self.coordinate_space = coordinate_space(model)
        self.timing = StreamTiming()

    # Vendor differences live here, so one class serves every endpoint.
    def headers(self) -> dict[str, str]:
        h = {"content-type": "application/json"}
        if self._key:
            h["authorization"] = f"Bearer {self._key}"
        return h

    def payload(self, messages: Sequence[Any], images: Sequence[Any], max_tokens: int) -> dict[str, Any]:
        p = body(self.model, messages, images, max_tokens)
        if self.think_off:
            p.update(OLLAMA_THINK_OFF)
        elif self.reasoning_effort:
            p["reasoning_effort"] = self.reasoning_effort
        if self.vendor == "openrouter":
            # Latency: no reasoning tokens unless the model insists on them.
            p["reasoning"] = {"enabled": False}
            p["usage"] = {"include": True}
        elif self.vendor == "deepseek":
            # On by default at high effort: it delays the first command and can
            # spend max_tokens before any command is written.
            p["thinking"] = {"type": "disabled"}
        return p

    async def stream(
        self,
        messages: list[Any],
        *,
        images: Sequence[Any] = (),
        tools: Sequence[Any] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        if not self.base_url:
            raise ProviderError(f"no base URL for {self.vendor}")
        if self.vendor in ("openrouter", "deepseek") and not self._key:
            raise ProviderError(f"no {self.vendor} API key (set {self.vendor.upper()}_API_KEY)")
        self.timing = StreamTiming()
        async for event in events(
            f"{self.base_url}/chat/completions",
            headers=self.headers(),
            payload=self.payload(messages, images, max_tokens),
            timing=self.timing,
            base_url=self.base_url,
        ):
            if "error" in event:
                err = event["error"]
                message = err.get("message", "") if isinstance(err, dict) else str(err)
                raise ProviderError(f"{self.vendor} error: {message[:200]}")
            for choice in event.get("choices") or []:
                text = (choice.get("delta") or {}).get("content")
                if text:
                    self.timing.saw_text()
                    yield text
            usage = event.get("usage")
            if usage:
                self.timing.input_tokens = usage.get("prompt_tokens")
                self.timing.output_tokens = usage.get("completion_tokens")
        self.timing.saw_end()
