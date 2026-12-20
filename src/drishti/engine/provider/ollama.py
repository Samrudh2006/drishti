"""Ollama's own API, streamed: `/api/chat`, not the OpenAI shim.

The shim at `/v1/chat/completions` answers a request and cannot say which tags
this machine has pulled; the native API can (`/api/tags`), it takes `think` and
`keep_alive` as first-class fields, and it streams one JSON object per line
instead of SSE. This adapter speaks that API, so a spec of `ollama:<tag>` reaches
the model the person actually installed.

Thinking is off by default, for the same reason the compatible adapter turns it
off: a control loop wants the first command line sooner than a paragraph of
reasoning. `[ollama] think = true` in config, or a list naming the model, keeps
it on.

Nothing here pulls a tag or starts a server. `installed()` only asks what is
already there.
"""

from __future__ import annotations

import json
from typing import Any, AsyncIterator, Sequence
from urllib.parse import urlsplit, urlunsplit

import httpx

from drishti.engine.commands import model_space
from drishti.engine.types import Frame, Message, ToolSpec
from drishti.redact import redact

from . import _http
from .base import ProviderError, StreamTiming
from .errors import CONFIG, NO_REPLY, NOT_RUNNING, SERVER, own_failure, status_failure, transport_failure

__all__ = ["OllamaProvider", "api_root", "create", "installed", "payload"]

OLLAMA_PORT = 11434
# Ollama's own default when the field is absent: five minutes, then the model is
# unloaded. Kept for the local model that has to answer every few seconds.
KEEP_ALIVE = "30m"


def api_root(base_url: str) -> str:
    """The API root from a configured base URL: a `/v1` tail is the shim, not the root."""
    parts = urlsplit(base_url.strip())
    path = parts.path.rstrip("/")
    if path.endswith("/v1"):
        path = path[: -len("/v1")]
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def payload(
    model: str, messages: list[Message], images: Sequence[Frame], max_tokens: int, *, think: bool = False
) -> dict[str, Any]:
    """The body of one `/api/chat` request: turns, frames on the last user turn, options."""
    turns: list[dict[str, Any]] = [{"role": m.role, "content": m.content} for m in messages]
    if images:
        if not turns or turns[-1]["role"] != "user":
            turns.append({"role": "user", "content": ""})
        turns[-1]["images"] = [frame.b64() for frame in images]
    return {
        "model": model,
        "messages": turns,
        "stream": True,
        "think": think,
        "keep_alive": KEEP_ALIVE,
        "options": {"num_predict": max_tokens, "temperature": 0.2},
    }


class OllamaProvider:
    """One Ollama tag, streamed over the native API."""

    supports_images = True
    supports_audio_in = False
    vendor = "ollama"

    def __init__(self, model: str, base_url: str = f"http://127.0.0.1:{OLLAMA_PORT}/v1", *, think: bool = False):
        self.model = model
        self.name = f"ollama:{model}"
        self.base_url = base_url.rstrip("/")
        self.root = api_root(self.base_url)
        self.think = think
        self.timing = StreamTiming()
        self.coordinate_space = model_space(model)

    def body(self, messages: list[Message], images: Sequence[Frame], max_tokens: int) -> dict[str, Any]:
        return payload(self.model, messages, images, max_tokens, think=self.think)

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        if not self.root:
            raise _refused(self.model, CONFIG, "no base URL for ollama")
        self.timing = StreamTiming()
        done = False
        yielded = False
        try:
            # The timeout is the config's, not the pooled client's default: this is
            # the adapter a local install runs, and a 2B vision model on 8 GB takes
            # 45 s for a one-token warmup - the 60 s default killed the run at 60.8 s
            # while model_call_timeout_s said 300. `_http.set_read_timeout` is set
            # where the provider is built; here it is only read.
            async with _http.client(self.root).stream(
                "POST",
                f"{self.root}/api/chat",
                json=self.body(messages, images, max_tokens),
                timeout=_http.timeout_now(),
            ) as response:
                self.timing.mark_headers()
                if response.status_code >= 400:
                    body = await response.aread()
                    # The sentence this adapter has always shipped: the status, the
                    # word "ollama", and the server's own words. What is new is the
                    # classification attached to it.
                    detail = f"HTTP {response.status_code} from ollama: {_http._safe_error_text(body)}"
                    failure = status_failure(
                        response.status_code,
                        detail,
                        host=httpx.URL(self.root).host,
                        provider="ollama",
                        model=self.model,
                    )
                    raise ProviderError(detail, failure=failure)
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    item = _object(line, self.model)
                    if (error := item.get("error")) is not None:
                        raise _refused(self.model, SERVER, f"ollama error: {redact(str(error))[:200]}")
                    text = (item.get("message") or {}).get("content")
                    if text:
                        yielded = True
                        self.timing.mark_token()
                        yield text
                    if item.get("done"):
                        done = True
                        self.timing.input_tokens = _count(item.get("prompt_eval_count"))
                        self.timing.output_tokens = _count(item.get("eval_count"))
                        self.timing.mark_done()
                        if not yielded:
                            from ..commands import EmptyModelContent, require_non_empty_content

                            try:
                                require_non_empty_content("", provider=self.name)
                            except EmptyModelContent as exc:
                                raise _refused(self.model, NO_REPLY, str(exc)) from exc
                        return
        except httpx.RequestError as exc:
            # Nothing answered, so nothing is listening: asking again asks the same
            # empty port. The sentence stays the one this adapter has always said -
            # what was observed, not a cause guessed from it - and the advice that
            # comes with NOT_RUNNING is what tells the person to start it.
            said = f"ollama did not answer at {self.root}"
            failure = transport_failure(exc, host=httpx.URL(self.root).host, provider="ollama", model=self.model)
            if not failure.made:
                failure = own_failure(NOT_RUNNING, said, provider="ollama", model=self.model)
            raise ProviderError(said, failure=failure) from None
        if not done:
            raise _refused(self.model, NO_REPLY, "ollama closed the stream without a done line")


def _refused(model: str, kind: str, detail: str) -> ProviderError:
    """One of this adapter's own failures, named for the model it was calling."""
    return ProviderError(detail, failure=own_failure(kind, detail, provider="ollama", model=model))


def _object(line: str, model: str = "") -> dict[str, Any]:
    """One NDJSON line as an object. A line that is not one is a broken server, not a delta."""
    try:
        item = json.loads(line)
    except json.JSONDecodeError:
        raise _refused(model, NO_REPLY, "ollama sent a line that is not JSON") from None
    if not isinstance(item, dict):
        raise _refused(model, NO_REPLY, "ollama sent a line that is not an object")
    return item


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def installed(
    base_url: str = f"http://127.0.0.1:{OLLAMA_PORT}/v1",
    *,
    timeout: float = 0.8,
    transport: httpx.BaseTransport | None = None,
) -> tuple[str, ...] | None:
    """The tags this server has pulled, or None when it is not answering.

    A read: nothing is pulled, loaded or started. The proxy is skipped for the
    same reason every other local call skips it, because a proxy cannot reach
    this machine's loopback.
    """
    root = api_root(base_url)
    if not root:
        return None
    try:
        with httpx.Client(timeout=timeout, trust_env=False, transport=transport) as client:
            response = client.get(f"{root}/api/tags")
            if response.status_code != 200:
                return None
            data = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list):
        return ()
    return tuple(row["name"] for row in models if isinstance(row, dict) and isinstance(row.get("name"), str))


def create(model: str, config: Any) -> OllamaProvider:
    return OllamaProvider(model, config.base_url("ollama"), think=config.ollama_think(model))
