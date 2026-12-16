"""The one place a request goes out: a pooled client, an SSE reader, one error shape.

Every adapter that speaks HTTP comes through here, so the timeout, the user
agent, the proxy rule and the shape of an error message are decided once. The
two that do not (the OpenAI Responses and realtime wires) carry their own client
and are the exception this module is written to remove.

Three rules this file keeps:

- a client belongs to the loop that opened it: the CLI runs several
  `asyncio.run()` blocks in one process, and a socket from a finished loop must
  never be handed to the next one;
- a local model is reachable without NO_PROXY, because a loopback base URL
  skips the environment's proxy settings;
- an error message carries the host, the vendor's own words and its code, and
  never a key.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, cast

import httpx

from drishti import __version__
from drishti.config import _is_loopback
from drishti.redact import redact

from .base import ProviderError, StreamTiming

DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0)

# A busy or briefly broken server is not a failed task. These are the statuses where
# asking again is the right move; any other 4xx means the request itself is wrong,
# and asking again would only spend the person's time.
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_ATTEMPTS = 4
FIRST_WAIT = 1.0
MAX_WAIT = 30.0


def wait_seconds(resp: httpx.Response | None, attempt: int) -> float:
    """How long to wait before the next try: the server's own answer, or backoff.

    Retry-After wins when it is a number of seconds. The date form is not honoured:
    waiting out an arbitrary wall-clock time is worse than a capped backoff.
    """
    raw = resp.headers.get("retry-after") if resp is not None else None
    if raw:
        try:
            seconds: float | None = float(raw.strip())
        except ValueError:
            seconds = None
        if seconds is not None and seconds >= 0:
            return min(seconds, MAX_WAIT)
    # Spelled out rather than left to inference: the mypy pinned in pyproject
    # (2.4.1) reads the nested min() expression as Any and rejects the return.
    backoff: float = FIRST_WAIT * float(2**attempt)
    return min(MAX_WAIT, backoff)


def gave_up(status: int, attempts: int) -> ProviderError:
    """The honest sentence for the pill: what happened, and that nothing was sent.

    The code in the sentence is the code that actually came back, and the words match
    what it means: a 429 is a busy server, a 5xx is a server that kept failing.
    """
    what = "is busy" if status == 429 else "kept failing"
    return ProviderError(f"the model server {what} (HTTP {status} after {attempts} tries, nothing was sent)")


async def _wait(seconds: float) -> None:
    await asyncio.sleep(seconds)
USER_AGENT = f"drishti/{__version__}"

# base URL -> (event loop, pooled client). See the first rule above.
_clients: dict[str, tuple[asyncio.AbstractEventLoop, httpx.AsyncClient]] = {}


def _origin(url: str) -> str:
    """Scheme and host only: paths and query strings must not split a pool."""
    target = httpx.URL(url)
    return f"{target.scheme}://{target.netloc.decode('ascii')}"


def client(base_url: str = "") -> httpx.AsyncClient:
    """One pooled client per base URL and event loop, so TLS sessions are reused."""
    loop = asyncio.get_running_loop()
    entry = _clients.get(base_url)
    if entry is None or entry[0] is not loop or entry[1].is_closed:
        c = httpx.AsyncClient(
            timeout=DEFAULT_TIMEOUT,
            headers={"user-agent": USER_AGENT},
            trust_env=not _is_loopback(httpx.URL(base_url).host),
        )
        _clients[base_url] = (loop, c)
    else:
        c = entry[1]
    return c


async def aclose_all() -> None:
    """Close this loop's clients. Another loop's client cannot be closed from
    here; it is dropped and reclaimed by the garbage collector."""
    loop = asyncio.get_running_loop()
    for key in [k for k, (owner, _) in _clients.items() if owner is loop]:
        await _clients.pop(key)[1].aclose()


def _safe_error_text(body: bytes, limit: int = 400) -> str:
    """The vendor's message and code, with credentials scrubbed and the rest dropped.

    Account ids and other echoed fields are noise in a message a person reads,
    so only the message, its type and its code survive."""
    text = body.decode("utf-8", "replace")
    try:
        data = json.loads(text)
        err = data.get("error", data) if isinstance(data, dict) else data
        if isinstance(err, list) and err and isinstance(err[0], dict):
            err = err[0].get("error", err[0])
        if isinstance(err, dict):
            text = str(err.get("message") or err.get("type") or err.get("status") or err)
            code = err.get("code") or err.get("status")
            if isinstance(code, (str, int)) and str(code) not in text:
                # After the message, never before it: "invalid_api_key: ..." in
                # front reads to redact() as a key and eats a word.
                text = f"{text} ({code})"
        else:
            text = str(err)
    except (ValueError, AttributeError):
        pass
    # Scrub first, cut second, so a key is never left half-visible at the limit.
    return redact(text)[:limit]


async def _sse_data(resp: httpx.Response) -> AsyncIterator[str | None]:
    """The `data:` payload of each line, with None at every event boundary."""
    async for line in resp.aiter_lines():
        if not line:
            yield None
        elif line.startswith("data:"):
            data = line[5:].strip()
            if data == "[DONE]":
                break
            if data:
                yield data
    yield None


async def sse_json(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    timing: StreamTiming | None = None,
    base_url: str = "",
) -> AsyncIterator[dict[str, Any]]:
    """POST `payload` and yield each SSE `data:` object as it arrives.

    A busy server is retried, but only before the first event is handed out: once a
    turn has started streaming, a second try would repeat what was already delivered.
    """
    c = client(base_url or _origin(url))
    for attempt in range(MAX_ATTEMPTS):
        wait: float | None = None
        async with c.stream("POST", url, headers=headers, json=payload) as resp:
            if timing:
                timing.mark_headers()
            if resp.status_code >= 400:
                body = await resp.aread()
                if resp.status_code in RETRY_STATUSES:
                    if attempt + 1 >= MAX_ATTEMPTS:
                        raise gave_up(resp.status_code, MAX_ATTEMPTS)
                    wait = wait_seconds(resp, attempt)
                else:
                    raise ProviderError(
                        f"HTTP {resp.status_code} from {httpx.URL(url).host}: {_safe_error_text(body)}"
                    )
            else:
                async for event in _events(resp):
                    yield event
                return
        if wait is not None:
            await _wait(wait)


async def _events(resp: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    """The SSE objects of one stream, in order, joining a line the server split."""
    pending: list[str] = []
    async for data in _sse_data(resp):
        if data is None:
            if not pending:
                continue
            raw = "\n".join(pending)
            pending.clear()
        elif pending:
            pending.append(data)
            continue
        else:
            # Some compatible servers send complete objects with no blank line
            # between them; each one stands alone.
            raw = data
        try:
            event = json.loads(raw)
        except json.JSONDecodeError as exc:
            # Only a truncated first line can be continued by the next one.
            if data is not None and exc.pos == len(raw):
                pending.append(data)
            continue
        if isinstance(event, dict):
            yield event


async def post_json(
    url: str, *, headers: dict[str, str], payload: dict[str, Any], base_url: str = "", timeout: float | None = None
) -> dict[str, Any]:
    """One request, one answer, the same error shape and the same retry as a stream."""
    c = client(base_url or _origin(url))
    for attempt in range(MAX_ATTEMPTS):
        resp = await c.post(url, headers=headers, json=payload, timeout=timeout or DEFAULT_TIMEOUT)
        if resp.status_code < 400:
            return cast("dict[str, Any]", resp.json())
        if resp.status_code in RETRY_STATUSES:
            if attempt + 1 >= MAX_ATTEMPTS:
                raise gave_up(resp.status_code, MAX_ATTEMPTS)
            await _wait(wait_seconds(resp, attempt))
            continue
        raise ProviderError(f"HTTP {resp.status_code} from {httpx.URL(url).host}: {_safe_error_text(resp.content)}")
    raise AssertionError("unreachable")
