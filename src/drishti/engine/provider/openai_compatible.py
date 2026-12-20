"""Chat Completions, streamed: Ollama, LM Studio, vLLM, and every server that speaks it.

One wire format serves all of them. What differs is the knobs: thinking is off
where it can be turned off, because a control loop wants the first command line
sooner than a paragraph of reasoning.
"""

from __future__ import annotations

from typing import Any, AsyncIterator, Sequence
from urllib.parse import urlsplit

from drishti.engine.commands import model_space
from drishti.config import _is_loopback
from drishti.engine.types import Frame, Message, ToolSpec
from drishti.redact import redact
from ._http import sse_json
from .base import ProviderError, StreamTiming
from .errors import CONFIG, SERVER, own_failure

OLLAMA_PORT = 11434
# Ollama reads `reasoning_effort` on /v1/chat/completions ("none" turns thinking
# off) and `think` on /api/chat. It ignores fields it does not know, so both go
# out and whichever this version reads takes effect.
OLLAMA_THINK_OFF = {"reasoning_effort": "none", "think": False}


def build_payload(model: str, messages: list[Message], images: Sequence[Frame], max_tokens: int) -> dict[str, Any]:
    """The body every compatible server gets: text turns, frames as data URLs."""
    out: list[dict[str, Any]] = [{"role": m.role, "content": m.content} for m in messages]
    if images:
        if not out or out[-1]["role"] != "user":
            out.append({"role": "user", "content": ""})
        text = out[-1]["content"]
        parts: list[dict[str, Any]] = [{"type": "image_url", "image_url": {"url": f.data_url()}} for f in images]
        if text:
            parts.append({"type": "text", "text": text})
        out[-1]["content"] = parts
    return {
        "model": model,
        "messages": out,
        "stream": True,
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "stream_options": {"include_usage": True},
    }


class OpenAICompatibleProvider:
    supports_images = True
    supports_audio_in = False
    vendor = "openai-compatible"
    # The engine sets this for each turn from the table that turn carries: when it is
    # true, a provider that constrains its decoder (llama.cpp) offers only lines that
    # name a control. Declared here rather than on the one provider that reads it,
    # because the engine assigns it through the protocol and an attribute that only
    # exists on one subclass made the assignment a no-op on every other - the decoder
    # kept offering the coordinate press and nothing said so.
    elements_only = False

    def __init__(
        self,
        model: str,
        api_key: str | None,
        base_url: str,
        vendor: str | None = None,
        think_off: bool = False,
        reasoning_effort: str = "",
    ):
        if vendor:
            self.vendor = vendor
        self.think_off = think_off
        # Config reasoning_effort, and only from create() below: the OpenRouter,
        # DeepSeek and Vercel adapters build their own and never send it.
        self.reasoning_effort = reasoning_effort.strip()
        self.model = model
        self.name = f"{self.vendor}:{model}"
        self._key = api_key
        self.base_url = base_url
        self.timing = StreamTiming()
        self.coordinate_space = model_space(model)

    def headers(self) -> dict[str, str]:
        h = {"content-type": "application/json"}
        if self._key:
            h["authorization"] = f"Bearer {self._key}"
        return h

    def payload(self, messages: list[Message], images: Sequence[Frame], max_tokens: int) -> dict[str, Any]:
        p = build_payload(self.model, messages, images, max_tokens)
        if self.think_off:
            p.update(OLLAMA_THINK_OFF)
        elif self.reasoning_effort:
            p["reasoning_effort"] = self.reasoning_effort
        return p

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        if not self.base_url:
            raise ProviderError(
                f"no base URL for {self.vendor}",
                failure=own_failure(
                    CONFIG, f"no base URL for {self.vendor}", provider=self.vendor, model=self.model
                ),
            )
        self.timing = StreamTiming()
        async for ev in sse_json(
            f"{self.base_url}/chat/completions",
            headers=self.headers(),
            payload=self.payload(messages, images, max_tokens),
            timing=self.timing,
            base_url=self.base_url,
            provider=self.vendor,
            model=self.model,
        ):
            if "error" in ev:
                err = ev["error"]
                msg = err.get("message", "") if isinstance(err, dict) else str(err)
                said = f"{self.vendor} error: {redact(msg)[:200]}"
                raise ProviderError(
                    said, failure=own_failure(SERVER, said, provider=self.vendor, model=self.model)
                )
            for choice in ev.get("choices") or []:
                text = (choice.get("delta") or {}).get("content")
                if text:
                    self.timing.mark_token()
                    yield text
            usage = ev.get("usage")
            if usage:
                self.timing.input_tokens = usage.get("prompt_tokens")
                self.timing.output_tokens = usage.get("completion_tokens")
        self.timing.mark_done()


def is_ollama(vendor: str, base_url: str) -> bool:
    """The `ollama:` spec, or any compatible spec on Ollama's port on this machine."""
    if vendor == "ollama":
        return True
    try:
        parts = urlsplit(base_url)
        return parts.port == OLLAMA_PORT and _is_loopback(parts.hostname)
    except ValueError:
        return False


def create(model: str, config: Any, vendor: str = "openai-compatible") -> OpenAICompatibleProvider:
    key_vendor = vendor if vendor in config.key_envs else "openai-compatible"
    base_url = config.base_url(vendor)
    think_off = is_ollama(vendor, base_url) and not config.ollama_think(model)
    return OpenAICompatibleProvider(
        model,
        config.api_key(key_vendor),
        base_url,
        vendor=vendor,
        think_off=think_off,
        reasoning_effort=config.reasoning_effort,
    )
