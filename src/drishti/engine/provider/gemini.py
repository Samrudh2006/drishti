"""Gemini `streamGenerateContent`, streamed.

Flash models think before they answer, which costs seconds a control loop does
not have; the lowest-latency thinking setting is picked per model family. A
model that rejects that setting gets one retry without it, and only while no
text has been produced yet.
"""

from __future__ import annotations

import re
from typing import Any, AsyncIterator, Sequence

from .openai import NORM1000
from .wire import ProviderError, StreamTiming, events

DEFAULT_BASE = "https://generativelanguage.googleapis.com/v1beta"


def lowest_thinking(model: str) -> dict[str, Any] | None:
    """The cheapest thinking setting this model family accepts, or None.

    Gemini 2.x Flash takes `thinkingBudget: 0`; Gemini 3.x Flash (before 3.8)
    uses `thinkingLevel: minimal`; Gemini 4 and 3.8 reject `minimal` and take
    `low` as their lowest level. Pro models keep their defaults.
    """
    found = re.search(r"gemini-(\d+)(?:\.(\d+))?", model)
    major = int(found.group(1)) if found else 2
    minor = int(found.group(2)) if found and found.group(2) is not None else 0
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


def body(
    messages: Sequence[Any], images: Sequence[Any], max_tokens: int, thinking: dict[str, Any] | None
) -> dict[str, Any]:
    """The generateContent request for one turn."""
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    contents: list[dict[str, Any]] = [
        {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
        for m in messages
        if m.role != "system"
    ]
    if images:
        if not contents or contents[-1]["role"] != "user":
            contents.append({"role": "user", "parts": []})
        parts: list[dict[str, Any]] = [{"inline_data": {"mime_type": f.mime, "data": f.b64()}} for f in images]
        contents[-1]["parts"] = parts + contents[-1]["parts"]
    generation: dict[str, Any] = {"maxOutputTokens": max_tokens, "temperature": 0.2}
    if thinking:
        generation["thinkingConfig"] = dict(thinking)
    payload: dict[str, Any] = {"contents": contents, "generationConfig": generation}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    return payload


class GeminiProvider:
    """One Gemini model, answering one turn at a time."""

    supports_images = True
    supports_audio_in = True  # inline audio parts; text is all this streams
    coordinate_space = NORM1000

    def __init__(
        self,
        model: str,
        api_key: str | None,
        base_url: str = DEFAULT_BASE,
        thinking: dict[str, Any] | None | str = "auto",
    ) -> None:
        self.model = model.removeprefix("models/")
        self.name = f"gemini:{self.model}"
        self.vendor = "gemini"
        self._key = api_key
        self.base_url = (base_url or DEFAULT_BASE).rstrip("/")
        self.thinking: dict[str, Any] | None = lowest_thinking(self.model) if thinking == "auto" else thinking  # type: ignore[assignment]
        self.timing = StreamTiming()

    async def stream(
        self,
        messages: list[Any],
        *,
        images: Sequence[Any] = (),
        tools: Sequence[Any] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        if not self._key:
            raise ProviderError("no Gemini API key (set GEMINI_API_KEY)")
        url = f"{self.base_url}/models/{self.model}:streamGenerateContent?alt=sse"
        headers = {"x-goog-api-key": self._key, "content-type": "application/json"}
        self.timing = StreamTiming()
        payload = body(messages, images, max_tokens, self.thinking)
        retried = False
        while True:
            answered = False
            try:
                async for event in events(
                    url, headers=headers, payload=payload, timing=self.timing, base_url=self.base_url
                ):
                    if "error" in event:
                        err = event["error"] if isinstance(event["error"], dict) else {}
                        status = err.get("status", "unknown")
                        detail = str(err.get("message") or "")[:200]
                        raise ProviderError(f"Gemini error: {status}" + (f": {detail}" if detail else ""))
                    for candidate in event.get("candidates", []):
                        for part in (candidate.get("content") or {}).get("parts", []):
                            text = part.get("text")
                            if text and not part.get("thought"):
                                self.timing.saw_text()
                                # Any output rules out retrying the first
                                # request; only a nonblank reply confirms the
                                # fallback thinking setting.
                                if not answered:
                                    answered = not retried or not text.isspace()
                                yield text
                    usage = event.get("usageMetadata")
                    if usage:
                        self.timing.input_tokens = usage.get("promptTokenCount")
                        self.timing.output_tokens = usage.get("candidatesTokenCount")
            except ProviderError as exc:
                if not answered and self._drop_thinking(payload, exc):
                    retried = True
                    self.timing = StreamTiming()
                    continue
                raise
            if retried and answered:
                self.thinking = None
            self.timing.saw_end()
            return

    @staticmethod
    def _drop_thinking(payload: dict[str, Any], exc: ProviderError) -> bool:
        """Retry a rejected thinking setting once, reusing the encoded frames."""
        # Only the prefix comes from the HTTP status: an error body or an SSE
        # error on a successful response can mention "HTTP 400" too.
        if not str(exc).startswith("HTTP 400 from "):
            return False
        return payload["generationConfig"].pop("thinkingConfig", None) is not None
