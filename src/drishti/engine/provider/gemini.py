"""Google Gemini `streamGenerateContent` (SSE) over httpx."""

from __future__ import annotations

import re
from typing import Any, AsyncIterator, Sequence, cast

from drishti.redact import redact
from drishti.engine.types import Frame, Message, ToolSpec

from ._http import sse_json
from .base import ProviderError, StreamTiming
from .errors import CONFIG, SERVER, own_failure


def default_thinking(model: str) -> dict[str, Any] | None:
    """The lowest-latency thinking setting a model accepts.

    Gemini 2.x Flash takes `thinkingBudget: 0`; Gemini 3.x Flash (except 3.8)
    takes `thinkingLevel: minimal`; Gemini 4 and `gemini-3.8-flash` reject
    `minimal` and accept `low` as their floor. Pro models keep their defaults,
    and the live, image, tts, embedding and decision models take neither.
    """
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", model)
    major = int(m.group(1)) if m else 2
    minor = int(m.group(2)) if m and m.group(2) is not None else 0
    if major >= 4:
        if any(tag in model for tag in ("live", "image", "tts", "embedding", "decision")):
            return None
        return {"thinkingLevel": "low"}
    if "flash" not in model:
        return None
    if major < 3:
        return {"thinkingBudget": 0}
    if major == 3 and minor >= 8:
        return {"thinkingLevel": "low"}
    return {"thinkingLevel": "minimal"}


def build_payload(
    messages: list[Message], images: Sequence[Frame], max_tokens: int, thinking: dict[str, Any] | None
) -> dict[str, Any]:
    """System turns become `systemInstruction`; frames come first in the last user turn."""
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    contents: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            continue
        role = "model" if m.role == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": m.content}]})
    if images:
        if not contents or contents[-1]["role"] != "user":
            contents.append({"role": "user", "parts": []})
        parts = [{"inline_data": {"mime_type": f.mime, "data": f.b64()}} for f in images]
        contents[-1]["parts"] = parts + contents[-1]["parts"]
    gen: dict[str, Any] = {"maxOutputTokens": max_tokens, "temperature": 0.2}
    if thinking:
        gen["thinkingConfig"] = dict(thinking)
    payload: dict[str, Any] = {"contents": contents, "generationConfig": gen}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    return payload


def _drop_thinking_for_retry(payload: dict[str, Any], exc: ProviderError) -> bool:
    """Take the thinking setting out of a payload for one retry, or say no.

    Only a status from the HTTP layer counts: the error body, or an SSE error on
    a successful response, can also read "HTTP 400" without the request being
    the problem.
    """
    if not str(exc).startswith("HTTP 400 from "):
        return False
    return payload["generationConfig"].pop("thinkingConfig", None) is not None


class GeminiProvider:
    supports_images = True
    supports_audio_in = True  # via inline audio parts; this adapter streams text only
    # Gemini writes points on a 0-1000 grid whatever the prompt asks; the brain
    # converts them with commands.grid_to_frame.
    coordinate_space = "norm1000"

    def __init__(self, model: str, api_key: str | None, base_url: str, thinking: dict[str, Any] | None | str = "auto"):
        self.model = model.removeprefix("models/")
        self.name = f"gemini:{self.model}"
        self._key = api_key
        self.base_url = base_url
        # Flash models think by default; a control loop wants the first line sooner.
        self.thinking: dict[str, Any] | None | str = default_thinking(self.model) if thinking == "auto" else thinking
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
                "no Gemini API key (set GEMINI_API_KEY)",
                failure=own_failure(
                    CONFIG, "no Gemini API key (set GEMINI_API_KEY)", provider="gemini", model=self.model
                ),
            )
        url = f"{self.base_url}/models/{self.model}:streamGenerateContent?alt=sse"
        headers = {"x-goog-api-key": self._key, "content-type": "application/json"}
        self.timing = StreamTiming()
        payload = build_payload(messages, images, max_tokens, cast("dict[str, Any] | None", self.thinking))
        retried = False
        while True:
            yielded = False
            try:
                async for ev in sse_json(
                    url,
                    headers=headers,
                    payload=payload,
                    timing=self.timing,
                    base_url=self.base_url,
                    provider="gemini",
                    model=self.model,
                ):
                    if "error" in ev:
                        err = ev["error"] if isinstance(ev["error"], dict) else {}
                        status = err.get("status", "unknown")
                        detail = redact(str(err.get("message") or ""))[:200]
                        said = f"Gemini error: {status}" + (f": {detail}" if detail else "")
                        raise ProviderError(
                            said, failure=own_failure(SERVER, said, provider="gemini", model=self.model)
                        )
                    for cand in ev.get("candidates", []):
                        for part in cand.get("content", {}).get("parts", []):
                            text = part.get("text")
                            if text and not part.get("thought"):
                                self.timing.mark_token()
                                # Any output at all rules out retrying the first
                                # request; only a non-blank reply confirms the fallback.
                                if not yielded:
                                    yielded = not retried or not text.isspace()
                                yield text
                    usage = ev.get("usageMetadata")
                    if usage:
                        self.timing.input_tokens = usage.get("promptTokenCount")
                        self.timing.output_tokens = usage.get("candidatesTokenCount")
            except ProviderError as exc:
                if not yielded and _drop_thinking_for_retry(payload, exc):
                    retried = True
                    self.timing = StreamTiming()
                    continue
                raise
            if retried and yielded:
                self.thinking = None
            self.timing.mark_done()
            return


def create(model: str, config: Any) -> GeminiProvider:
    return GeminiProvider(model, config.api_key("gemini"), config.base_url("gemini"))
