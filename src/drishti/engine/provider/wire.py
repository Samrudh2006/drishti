"""Our model transport: text streams over httpx, no vendor SDKs.

One request, one stream. Deltas are yielded the moment they arrive, because the
brain parses command lines out of a reply while the model is still writing it:
an adapter that buffers its reply looks exactly like a model that has stalled.

Three promises this module keeps:

- a key never reaches a log, a report or a user, even when a gateway echoes the
  request back in an error body;
- a pooled client is never shared across event loops (its sockets and locks
  belong to the loop that opened them);
- a local model does not need NO_PROXY to be reachable.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx

__all__ = [
    "MARK",
    "ProviderError",
    "StreamTiming",
    "client",
    "close_clients",
    "error_text",
    "events",
    "is_loopback",
    "post",
    "scrub",
]

TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0)
USER_AGENT = "drishti/0.3"
ERROR_LIMIT = 400
MARK = "[redacted]"

# Key env vars this process may hold. Values are scrubbed from error text; a
# value shorter than 8 characters is not a key and would scrub ordinary words.
_SECRET_ENVS = (
    "ANTHROPIC_API_KEY",
    "DEEPSEEK_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "MISTRAL_API_KEY",
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "VERCEL_AI_GATEWAY_API_KEY",
    "XAI_API_KEY",
)
# Token shapes vendors print in errors. Scrubbing the shape is the backstop for
# a key we were never told the name of.
_SHAPES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=\-]{6,}", re.I), r"\1 " + MARK),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}"), MARK),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{12,}"), MARK),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"), MARK),
    (re.compile(r"([?&]key=)[^&\s\"']+"), r"\1" + MARK),
    (re.compile(r"(x-api-key\"?\s*[:=]\s*\"?)[^\s\"',;&}]{6,}", re.I), r"\1" + MARK),
    (re.compile(r"(x-goog-api-key\"?\s*[:=]\s*\"?)[^\s\"',;&}]{6,}", re.I), r"\1" + MARK),
)


def scrub(text: str) -> str:
    """Remove credentials from text, keeping the status code and error type.

    Two passes: the values of the key env vars this process holds, then the
    token shapes vendors print. The rest of the message survives because the
    code and the type are what make an error useful.
    """
    if not text:
        return text
    for name in _SECRET_ENVS:
        value = os.environ.get(name, "")
        if len(value) >= 8:
            text = text.replace(value, MARK)
    for pattern, repl in _SHAPES:
        text = pattern.sub(repl, text)
    return text


class ProviderError(RuntimeError):
    """An HTTP or protocol failure, scrubbed of keys before it exists."""

    def __init__(self, message: object) -> None:
        super().__init__(scrub(message) if isinstance(message, str) else message)


@dataclass
class StreamTiming:
    """Where one streamed request spent its time, in monotonic seconds.

    The brain reads these names directly to split transport time from
    inference time, so they are part of the contract, not an implementation
    detail. All of them are optional: a provider that cannot report a mark
    leaves it None and the brain falls back to first-token time.
    """

    request_start: float = field(default_factory=time.monotonic)
    headers_at: float | None = None
    first_token_at: float | None = None
    done_at: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None

    def saw_headers(self) -> None:
        if self.headers_at is None:
            self.headers_at = time.monotonic()

    def saw_text(self) -> None:
        if self.first_token_at is None:
            self.first_token_at = time.monotonic()

    def saw_end(self) -> None:
        self.done_at = time.monotonic()


def is_loopback(host: str | None) -> bool:
    """True for localhost and any loopback literal, written as a URL would."""
    if not host:
        return False
    name = host.strip("[]").lower().rstrip(".")
    if name == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False  # any other name may resolve off this machine
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped.is_loopback
    return ip.is_loopback


def _origin(url: str) -> str:
    """Pool key: scheme and host only, so no path or query string is cached."""
    target = httpx.URL(url)
    return f"{target.scheme}://{target.netloc.decode('ascii')}"


# base URL -> (event loop, pooled client). An httpx.AsyncClient belongs to the
# loop that first used it, so a client left over from a finished loop is never
# handed to the next one: the CLI runs several asyncio.run() blocks in a row.
_pool: dict[str, tuple[asyncio.AbstractEventLoop, httpx.AsyncClient]] = {}


def client(base_url: str = "") -> httpx.AsyncClient:
    """One pooled client per base URL and event loop, so TLS is set up once."""
    loop = asyncio.get_running_loop()
    entry = _pool.get(base_url)
    if entry is None or entry[0] is not loop or entry[1].is_closed:
        made = httpx.AsyncClient(
            timeout=TIMEOUT,
            headers={"user-agent": USER_AGENT},
            trust_env=not is_loopback(httpx.URL(base_url).host),
        )
        _pool[base_url] = (loop, made)
        return made
    return entry[1]


async def close_clients() -> None:
    """Close this loop's pooled clients; another loop's are dropped, not touched."""
    loop = asyncio.get_running_loop()
    for key in [k for k, (owner, _) in _pool.items() if owner is loop]:
        await _pool.pop(key)[1].aclose()


def error_text(body: bytes, limit: int = ERROR_LIMIT) -> str:
    """The useful part of an error body: message, then code. No echoed ids.

    Scrubbing happens before the cut so a key is never left half-visible at
    the limit. The code goes after the message: a leading `code: value` reads
    to the scrubber as an assignment and eats the word before it.
    """
    text = body.decode("utf-8", "replace")
    try:
        data: Any = json.loads(text)
    except ValueError:
        return scrub(text)[:limit]
    err: Any = data.get("error", data) if isinstance(data, dict) else data
    if isinstance(err, list) and err and isinstance(err[0], dict):
        err = err[0].get("error", err[0])
    if isinstance(err, dict):
        text = str(err.get("message") or err.get("type") or err.get("status") or err)
        code = err.get("code") or err.get("status")
        if isinstance(code, (str, int)) and str(code) not in text:
            text = f"{text} ({code})"
    else:
        text = str(err)
    return scrub(text)[:limit]


def _drain(pending: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse whole objects out of buffered `data:` lines.

    Servers separate events with a blank line; a few omit it between complete
    objects, and a long object can arrive split across several data lines. Try
    the joined text first, then each line alone, and keep whatever tail does
    not parse yet.
    """
    if not pending:
        return [], []
    try:
        whole: Any = json.loads("\n".join(pending))
    except json.JSONDecodeError:
        whole = None
    if isinstance(whole, dict):
        return [whole], []
    events: list[dict[str, Any]] = []
    keep: list[str] = []
    for line in pending:
        try:
            one: Any = json.loads(line)
        except json.JSONDecodeError:
            keep.append(line)
            continue
        if isinstance(one, dict):
            events.append(one)
        else:
            keep.append(line)
    return events, keep


async def events(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    timing: StreamTiming | None = None,
    base_url: str = "",
) -> AsyncIterator[dict[str, Any]]:
    """POST `payload` and yield each server-sent JSON object as it arrives."""
    pooled = client(base_url or _origin(url))
    async with pooled.stream("POST", url, headers=headers, json=payload) as resp:
        if timing is not None:
            timing.saw_headers()
        if resp.status_code >= 400:
            body = await resp.aread()
            raise ProviderError(f"HTTP {resp.status_code} from {httpx.URL(url).host}: {error_text(body)}")
        pending: list[str] = []
        async for line in resp.aiter_lines():
            if line.startswith("data:"):
                piece = line[5:].strip()
                if piece == "[DONE]":
                    break
                if piece:
                    pending.append(piece)
                continue
            if line:
                continue  # an event name, an id or a comment: not a payload
            ready, pending = _drain(pending)
            for event in ready:
                yield event
        ready, pending = _drain(pending)
        for event in ready:
            yield event


async def post(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    base_url: str = "",
    timeout: float | None = None,
) -> dict[str, Any]:
    """One JSON request and its JSON answer, with the same error handling."""
    pooled = client(base_url or _origin(url))
    resp = await pooled.post(url, headers=headers, json=payload, timeout=timeout or TIMEOUT)
    if resp.status_code >= 400:
        raise ProviderError(f"HTTP {resp.status_code} from {httpx.URL(url).host}: {error_text(resp.content)}")
    answer: dict[str, Any] = resp.json()
    return answer
