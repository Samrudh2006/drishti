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
  never a key;
- a failure is classified once, by engine.provider.errors: the statuses worth
  retrying, the ones that are the request's fault, and the transport errors that
  never reached the model at all. A raw httpx exception never leaves this file.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, AsyncIterator, cast

import httpx

from drishti import __version__
from drishti.config import _is_loopback
from drishti.redact import redact

from .base import ProviderError, StreamTiming
from .errors import status_failure, transport_failure

DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0)

# The read timeout is the one number that must come from the config, because it is the
# number that decides whether a slow local model gets to answer at all. Measured on a
# real laptop (7.81 GB RAM, Intel UHD, 100% CPU, qwen3-vl:2b): a one-token text warmup
# took 45.26 s, and the first planning call never finished - the run died at 60.824 s
# with "localhost stopped answering", twice, with model_call_timeout_s set to 300 and
# then to the default. The 60 s was this constant, and nothing connected it to the
# config: the adapter enforced the configured deadline on its own side while the HTTP
# read timeout killed the connection underneath it.
READ_TIMEOUT_S = 60.0


def set_read_timeout(seconds: float | None) -> None:
    """How long one read may wait, from the config that owns that decision.

    Called once where a provider is built, so every adapter that speaks HTTP - the
    hosted ones and both local servers - answers to the same number. A value that is
    missing or not positive leaves the default in place rather than removing the
    timeout: a request with no read timeout hangs a task instead of failing it.
    """
    global READ_TIMEOUT_S
    if seconds is None:
        return
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return
    if value > 0:
        READ_TIMEOUT_S = value


def timeout_now() -> httpx.Timeout:
    """The timeout for a request made now: the configured read, the usual rest."""
    return httpx.Timeout(
        connect=DEFAULT_TIMEOUT.connect,
        read=READ_TIMEOUT_S,
        write=DEFAULT_TIMEOUT.write,
        pool=DEFAULT_TIMEOUT.pool,
    )

# A busy or briefly broken server is not a failed task. The set is the taxonomy's,
# so every adapter answers "can a retry help?" the same way; any other 4xx means the
# request itself is wrong, and asking again would only spend the person's time.
RETRY_STATUSES = frozenset({408, 409, 425, 429}) | frozenset(range(500, 600))
MAX_ATTEMPTS = 4
FIRST_WAIT = 1.0
MAX_WAIT = 30.0
# One SSE event larger than this is a broken stream, not a big answer: the largest
# thing a model sends in one event is a chunk of text or a base64 image, and a server
# that never ends the event it started has stopped being a stream at all.
MAX_EVENT_CHARS = 1 << 20
BROKEN_EVENT = (
    "the model's stream broke: one event ran past 1 MB without ending, so the turn stopped there"
)


def retry_after_date(raw: str) -> float | None:
    """The seconds until the date a server named, or None when it is not a date.

    Retry-After has two forms (RFC 9110): a number of seconds, and an HTTP-date. The
    date is the form a rate limiter that answers in wall-clock time uses, and a server
    that says "not before 14:32:05" means it: waiting our own backoff instead asks
    again before it is willing to answer, which is how a short throttle becomes a long
    one. A date already past means now.
    """
    try:
        when = parsedate_to_datetime(raw.strip())
    except (TypeError, ValueError, IndexError):
        return None
    if when is None:  # the stdlib returns None rather than raising on some inputs
        return None
    if when.tzinfo is None:  # an HTTP-date is always GMT; a bare one is read as such
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def wait_seconds(resp: httpx.Response | None, attempt: int) -> float:
    """How long to wait before the next try: the server's own answer, or backoff.

    Retry-After wins in either form it comes in, seconds or an HTTP-date, capped at
    MAX_WAIT so a server cannot hold the run for an hour.
    """
    raw = resp.headers.get("retry-after") if resp is not None else None
    if raw:
        try:
            seconds: float | None = float(raw.strip())
        except ValueError:
            seconds = retry_after_date(raw)
        if seconds is not None and seconds >= 0:
            return float(min(seconds, MAX_WAIT))
    # float() around the whole expression, not an annotated local: the mypy pinned
    # in pyproject (2.4.1) reads the nested min() as Any and rejects a bare return.
    return float(min(MAX_WAIT, FIRST_WAIT * (2**attempt)))


def gave_up(status: int, attempts: int, *, provider: str = "", model: str = "") -> ProviderError:
    """The honest sentence for the pill: what happened, and that nothing was sent.

    The code in the sentence is the code that actually came back, and the words match
    what it means: a 429 is a busy server, a 5xx is a server that kept failing. The
    failure it carries is retryable, because giving up after a bounded number of tries
    is not the same as a request that can never work.
    """
    what = "is busy" if status == 429 else "kept failing"
    detail = f"the model server {what} (HTTP {status} after {attempts} tries, nothing was sent)"
    return ProviderError(detail, failure=status_failure(status, detail, provider=provider, model=model))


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
    """The `data:` payload of each line, with None at every event boundary.

    A UTF-8 byte-order mark in front of the first line is stripped. Some servers write
    one, and it makes the line start with something other than "data:", so the first
    event of the turn was read as a line nobody wanted and thrown away - a silent loss
    of the beginning of the answer rather than an error anyone could see.
    """
    first = True
    async for line in resp.aiter_lines():
        if first:
            line = line.lstrip("\ufeff")
            first = False
        if not line:
            yield None
        elif line.startswith("data:"):
            data = line[5:].strip()
            if data == "[DONE]":
                break
            if data:
                yield data
    yield None


@asynccontextmanager
async def stream_response(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    timing: StreamTiming | None = None,
    base_url: str = "",
    provider: str = "",
    model: str = "",
) -> AsyncIterator[httpx.Response]:
    """POST `payload` and hand back a 2xx response, its stream still open.

    A busy server is retried, but only before the response is handed out: once a
    turn has started streaming, a second try would repeat what was already
    delivered. A status the taxonomy calls permanent is raised on the first
    answer, and a transport error that never reached the server is raised as a
    failure naming the adapter, never as a bare httpx exception and never as a
    timeout.
    """
    c = client(base_url or _origin(url))
    host = httpx.URL(url).host
    from drishti.engine.token_budget import charge_http_attempt

    for attempt in range(MAX_ATTEMPTS):
        charge_http_attempt()
        wait: float | None = None
        delivered = False
        try:
            async with c.stream("POST", url, headers=headers, json=payload, timeout=timeout_now()) as resp:
                if timing:
                    timing.mark_headers()
                if resp.status_code >= 400:
                    body = await resp.aread()
                    detail = f"HTTP {resp.status_code} from {host}: {_safe_error_text(body)}"
                    failure = status_failure(
                        resp.status_code, detail, host=host, provider=provider, model=model
                    )
                    if not failure.retryable:
                        raise ProviderError(detail, failure=failure)
                    if attempt + 1 >= MAX_ATTEMPTS:
                        raise gave_up(resp.status_code, MAX_ATTEMPTS, provider=provider, model=model)
                    wait = wait_seconds(resp, attempt)
                else:
                    delivered = True
                    yield resp
                    return
        except httpx.HTTPError as exc:
            failure = transport_failure(exc, host=host, provider=provider, model=model)
            if delivered or not failure.retryable or attempt + 1 >= MAX_ATTEMPTS:
                raise ProviderError(failure.detail, failure=failure) from exc
            wait = wait_seconds(None, attempt)
        if wait is not None:
            await _wait(wait)


async def sse_json(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    timing: StreamTiming | None = None,
    base_url: str = "",
    provider: str = "",
    model: str = "",
) -> AsyncIterator[dict[str, Any]]:
    """POST `payload` and yield each SSE `data:` object as it arrives.

    A connection that breaks after the first event is reported as a failure of
    this adapter, not retried: half a turn has already been handed to the brain.
    """
    host = httpx.URL(url).host
    async with stream_response(
        url,
        headers=headers,
        payload=payload,
        timing=timing,
        base_url=base_url,
        provider=provider,
        model=model,
    ) as resp:
        try:
            async for event in _events(resp):
                yield event
        except httpx.HTTPError as exc:
            failure = transport_failure(exc, host=host, provider=provider, model=model)
            raise ProviderError(failure.detail, failure=failure) from exc


async def _events(resp: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    """The SSE objects of one stream, in order, joining a line the server split.

    A line that ends mid-object is held for the next line to finish it. Held without a
    bound, a server that starts an event and never ends it turns this buffer into the
    whole answer's worth of memory and then the process dies somewhere else entirely;
    past MAX_EVENT_CHARS the stream is called broken and the turn stops there, which is
    a sentence a person can act on.
    """
    pending: list[str] = []
    held = 0  # characters waiting for their event to end
    async for data in _sse_data(resp):
        if data is None:
            if not pending:
                continue
            raw = "\n".join(pending)
            pending.clear()
            held = 0
        elif pending:
            pending.append(data)
            held += len(data)
            if held > MAX_EVENT_CHARS:
                raise ProviderError(BROKEN_EVENT)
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
                held += len(data)
                if held > MAX_EVENT_CHARS:
                    # The ValueError is how the event failed to parse, not why the
                    # stream is broken: the sentence is the whole answer, so it is
                    # raised from None rather than chained to a library exception
                    # that names nothing a person can act on.
                    raise ProviderError(BROKEN_EVENT) from None
            continue
        except ValueError as exc:
            # json raises ValueError for more than malformed text: a number with more
            # digits than Python will convert arrives here. A library exception is not
            # a sentence anyone can act on, so the stream is called broken instead.
            raise ProviderError(BROKEN_EVENT) from exc
        if isinstance(event, dict):
            yield event


async def post_json(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    base_url: str = "",
    timeout: float | None = None,
    provider: str = "",
    model: str = "",
) -> dict[str, Any]:
    """One request, one answer, the same classification and the same retry as a stream."""
    c = client(base_url or _origin(url))
    host = httpx.URL(url).host
    from drishti.engine.token_budget import charge_http_attempt

    for attempt in range(MAX_ATTEMPTS):
        charge_http_attempt()
        try:
            resp = await c.post(url, headers=headers, json=payload, timeout=timeout or timeout_now())
        except httpx.HTTPError as exc:
            failure = transport_failure(exc, host=host, provider=provider, model=model)
            if not failure.retryable or attempt + 1 >= MAX_ATTEMPTS:
                raise ProviderError(failure.detail, failure=failure) from exc
            await _wait(wait_seconds(None, attempt))
            continue
        if resp.status_code < 400:
            try:
                return cast("dict[str, Any]", resp.json())
            except ValueError as exc:
                # A 200 is not a promise that the body is JSON: a proxy's error page, a
                # captive portal and a server answering a different API all arrive as a
                # success. Handing the decoder's exception to a person names neither the
                # host nor what happened, so it becomes the same sentence every other
                # failure here gets.
                detail = (
                    f"{host} answered HTTP {resp.status_code} with something that is not JSON: "
                    f"{_safe_error_text(resp.content)}"
                )
                failure = status_failure(resp.status_code, detail, host=host, provider=provider, model=model)
                raise ProviderError(detail, failure=failure) from exc
        detail = f"HTTP {resp.status_code} from {host}: {_safe_error_text(resp.content)}"
        failure = status_failure(resp.status_code, detail, host=host, provider=provider, model=model)
        if not failure.retryable:
            raise ProviderError(detail, failure=failure)
        if attempt + 1 >= MAX_ATTEMPTS:
            raise gave_up(resp.status_code, MAX_ATTEMPTS, provider=provider, model=model)
        await _wait(wait_seconds(resp, attempt))
    raise AssertionError("unreachable")
