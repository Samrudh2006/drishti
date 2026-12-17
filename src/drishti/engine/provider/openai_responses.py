"""The OpenAI Responses endpoint, streamed as SSE."""

import base64
import json
import os
from dataclasses import asdict

import httpx

from typing import Any, AsyncIterator, Sequence

from drishti.engine.types import Frame, Message, ToolSpec

from . import _http
from .base import ProviderError, StreamTiming
from .errors import CONFIG, NO_REPLY, SERVER, own_failure, transport_failure


def image_part(frame: Frame) -> dict[str, Any]:
    data = base64.b64encode(frame.jpeg).decode("ascii")
    return {"type": "input_image", "image_url": "data:image/jpeg;base64," + data}


def inputs(messages: list[Message], images: Sequence[Frame]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = [{"role": m.role, "content": m.content} for m in messages]
    if images:
        if not items or items[-1]["role"] != "user":
            items.append({"role": "user", "content": ""})
        text = items[-1]["content"]
        parts: list[dict[str, Any]] = [{"type": "input_text", "text": text}] if isinstance(text, str) and text else []
        items[-1]["content"] = parts + [image_part(f) for f in images]
    return items


class OpenAIResponses:
    supports_images = True
    supports_audio_in = False

    def __init__(
        self, model: str = "gpt-6-luna", *, api_key: str | None = None, base_url: str = "https://api.openai.com/v1"
    ) -> None:
        self.model = model
        self.name = f"openai:{model}"
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        self.timing = StreamTiming()
        body = {
            "model": self.model,
            "input": inputs(messages, images),
            "stream": True,
            "store": False,
            "max_output_tokens": max_tokens,
        }
        if tools:
            body["tools"] = [{"type": "function", **asdict(t)} for t in tools]
        key = self.api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            detail = "no OpenAI API key (set OPENAI_API_KEY)"
            raise ProviderError(
                detail, failure=own_failure(CONFIG, detail, provider="openai", model=self.model)
            )
        url = f"{self.base_url}/responses"
        host = httpx.URL(self.base_url).host
        # The same retry and the same classification every other adapter gets,
        # through the one place a request goes out: a 429 or a 5xx is waited out
        # before the first event, a 401 is refused at once, and a connection that
        # never opened is a failure naming this adapter rather than an httpx
        # exception reaching the person.
        async with _http.stream_response(
            url,
            headers={"Authorization": f"Bearer {key}"},
            payload=body,
            timing=self.timing,
            base_url=self.base_url,
            provider="openai",
            model=self.model,
        ) as response:
            saw_event = False
            try:
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        self.timing.mark_done()
                        return
                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError:
                        raise _refused(f"{host} sent a reply that is not valid JSON", self.model) from None
                    saw_event = True
                    kind = event.get("type") if isinstance(event, dict) else None
                    if kind == "response.output_text.delta":
                        self.timing.mark_token()
                        yield event["delta"]
                    elif kind == "response.completed":
                        self.timing.mark_done()
                        usage = event["response"].get("usage") or {}
                        self.timing.input_tokens = usage.get("input_tokens")
                        self.timing.output_tokens = usage.get("output_tokens")
                        return
                    elif kind in (
                        "error",
                        "response.failed",
                        "response.incomplete",
                        "response.refusal.done",
                    ):
                        said = f"OpenAI Responses: {kind}" + _event_reason(event)
                        raise ProviderError(
                            said, failure=own_failure(SERVER, said, provider="openai", model=self.model)
                        )
            except httpx.HTTPError as exc:
                # The body broke after the turn had started: not retried, and not
                # shown as a raw httpx exception either.
                failure = transport_failure(exc, host=host, provider="openai", model=self.model)
                raise ProviderError(failure.detail, failure=failure) from exc
            if not saw_event:
                # An answer that is not a stream at all is the endpoint or the
                # address, not a busy server: asking again would get the same page.
                kind = response.headers.get("content-type", "").split(";")[0] or "no content type"
                detail = f"{host} sent no stream events (reply type {kind})"
                raise ProviderError(
                    detail,
                    failure=own_failure(
                        NO_REPLY, detail, provider="openai", model=self.model, retryable=False
                    ),
                )
            raise _refused("Responses stream ended prematurely", self.model)


def _refused(detail: str, model: str) -> ProviderError:
    """A reply that was not a reply: worth another try, and named for this adapter."""
    return ProviderError(detail, failure=own_failure(NO_REPLY, detail, provider="openai", model=model))


def _event_reason(event: dict[str, Any]) -> str:
    """ ": <code>: <message>" of an error event, scrubbed, or ""."""
    err = event.get("error")
    if not isinstance(err, dict):
        response = event.get("response")
        err = response.get("error") or response.get("incomplete_details") if isinstance(response, dict) else None
    if not isinstance(err, dict):
        return ""
    text = _http._safe_error_text(json.dumps({"error": err}).encode(), limit=200)
    return f": {text}" if text else ""


def create(model: str, config: Any) -> OpenAIResponses:
    return OpenAIResponses(
        model,
        api_key=config.api_key("openai"),
        base_url=config.base_url("openai") or "https://api.openai.com/v1",
    )
