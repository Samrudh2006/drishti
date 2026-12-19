"""What a provider failure is, and whether asking again can help.

One table decides what "retryable" means for every adapter, so a vendor added
tomorrow cannot answer the question differently from the nine here. The rule:

* a 408, 409, 425, 429 or any 5xx is the server's own trouble, and asking again
  is the right move;
* a 401, 403, 404 or any other 4xx is the request's trouble, and asking again
  spends the person's time to get the same answer;
* a transport error that never reached the server is its own fact, not a
  timeout: a wrong host, a closed port and a refused connection are permanent
  until the address or the machine is fixed, while a connection that timed out
  may connect on the next try.

A failure carries the name of the adapter that hit it, so a stall is never
reported as "the model" when it was one vendor's server, and the sentence a
person reads says whether a retry can help.
"""

from __future__ import annotations

import asyncio
import socket
import ssl
from dataclasses import dataclass, replace

import httpx

__all__ = [
    "Failure",
    "RETRYABLE_STATUSES",
    "retryable_status",
    "status_failure",
    "transport_failure",
    "socket_failure",
    "own_failure",
    "failure_behind",
    "ending",
    # kinds
    "RATE_LIMITED",
    "STALLED",
    "CONFLICT",
    "NOT_READY",
    "SERVER",
    "AUTH",
    "NOT_FOUND",
    "REQUEST",
    "UNREACHABLE",
    "TIMEOUT",
    "BROKEN",
    "NO_REPLY",
    "CONFIG",
    "NOT_RUNNING",
    "ERROR",
]

# The statuses where asking again is the right move. Every 5xx joins them:
# a gateway that answered 507 is as much the server's trouble as a 503.
RETRYABLE_STATUSES = frozenset({408, 409, 425, 429})

RATE_LIMITED = "rate-limited"
STALLED = "stalled"
CONFLICT = "conflict"
NOT_READY = "not-ready"
SERVER = "server"
AUTH = "auth"
NOT_FOUND = "not-found"
REQUEST = "request"
UNREACHABLE = "unreachable"
TIMEOUT = "timeout"
BROKEN = "broken"
NO_REPLY = "no-reply"
CONFIG = "config"
# Nothing is listening at the address: a local model server that was never started,
# or a CLI that is not running. Not retryable, because asking again asks the same
# empty port; the honest answer is to start it.
NOT_RUNNING = "not-running"
ERROR = "error"

# Why a retry cannot help, per kind, for the failures that are the request's
# fault rather than the server's. Keyed by kind so a new kind that forgets an
# entry still says something true instead of nothing.
def _fix(key: str) -> str:
    """One row's fix, imported here so the advice and the table say one thing."""
    from drishti import failures

    return failures.row(key).fix


_NOT_RETRYABLE = {
    AUTH: _fix("key_refused"),
    NOT_FOUND: "Trying again will not help until the model name is fixed.",
    REQUEST: "Trying again will not help until the request is fixed.",
    CONFIG: "Trying again will not help until that is set.",
    NOT_RUNNING: _fix("local_model_not_running"),
}


@dataclass(frozen=True)
class Failure:
    """One provider failure: who it was, what it was, and whether to ask again.

    `detail` is the reason in one sentence, already scrubbed of keys; `provider`
    and `model` are the adapter's own names, so `name()` is the exact spec a
    person can put back in a config. `made` is False when the request never
    reached the model at all, which is a different fact from a timeout and has
    to be reported as one.
    """

    provider: str
    model: str
    kind: str
    retryable: bool
    detail: str
    status: int | None = None
    made: bool = True

    def name(self) -> str:
        """The adapter's spec: `openrouter:google/gemini-3.1-flash-lite`."""
        if self.provider and self.model:
            return f"{self.provider}:{self.model}"
        return self.provider or self.model

    def advice(self) -> str:
        """Whether asking again can help, in the words a person reads."""
        if self.retryable:
            if not self.made:
                return "The request never reached the model. Try again in a moment."
            return "Try again in a moment."
        if self.kind in _NOT_RETRYABLE:
            return _NOT_RETRYABLE[self.kind]
        if not self.made:
            # The row's own way back: an action, where this used to restate the cause.
            return _fix("model_unreachable")
        return "Trying again will not help until that is fixed."

    def sentence_body(self) -> str:
        """The reason and the advice: what follows the model's name."""
        return f"{self.detail} {self.advice()}".strip()

    def sentence(self) -> str:
        """The whole thing, for anything that shows an exception on its own."""
        return f"Model call failed ({self.name()}): {self.sentence_body()}" if self.name() else self.sentence_body()


def retryable_status(status: int) -> bool:
    """Whether asking again can help for this HTTP status."""
    return status in RETRYABLE_STATUSES or 500 <= status <= 599


def _kind_for_status(status: int) -> str:
    if status == 429:
        return RATE_LIMITED
    if status == 408:
        return STALLED
    if status == 409:
        return CONFLICT
    if status == 425:
        return NOT_READY
    if 500 <= status <= 599:
        return SERVER
    if status in (401, 403):
        return AUTH
    if status == 404:
        return NOT_FOUND
    return REQUEST


def status_failure(status: int, detail: str, *, host: str = "", provider: str = "", model: str = "") -> Failure:
    """A failure the server answered with a status. `detail` is the sentence."""
    return Failure(
        provider=provider,
        model=model,
        kind=_kind_for_status(status),
        retryable=retryable_status(status),
        detail=detail,
        status=status,
        made=True,
    )


def transport_failure(exc: BaseException, *, host: str = "", provider: str = "", model: str = "") -> Failure:
    """A failure from the wire, classified, with a sentence for a person.

    The exception's own words are kept when they say something (a refused
    connection names the errno), and the host is named either way: "connection
    refused" with no address is a sentence nobody can act on.
    """
    where = host or "the model server"
    if isinstance(exc, httpx.ConnectError):
        return Failure(provider, model, UNREACHABLE, False, _wire_detail(f"could not reach {where}", exc), made=False)
    if isinstance(exc, httpx.ConnectTimeout):
        return Failure(
            provider, model, UNREACHABLE, True, _wire_detail(f"could not reach {where} in time", exc), made=False
        )
    if isinstance(exc, (httpx.UnsupportedProtocol, httpx.InvalidURL, httpx.LocalProtocolError)):
        return Failure(
            provider, model, CONFIG, False, _wire_detail(f"{where} is not an address Drishti can call", exc), made=False
        )
    if isinstance(exc, httpx.TimeoutException):
        return Failure(provider, model, TIMEOUT, True, _wire_detail(f"{where} stopped answering", exc))
    if isinstance(exc, httpx.RemoteProtocolError):
        return Failure(provider, model, BROKEN, True, _wire_detail(f"{where} cut the reply short", exc))
    if isinstance(exc, httpx.HTTPError):
        return Failure(provider, model, BROKEN, True, _wire_detail(f"the connection to {where} failed", exc))
    return Failure(provider, model, BROKEN, True, _wire_detail(f"the connection to {where} failed", exc))


# Errnos that mean the request never left this machine's stack: a closed port, a
# host that does not route, an address that is not there. Each is permanent until
# the address or the machine is fixed, which is the same answer a refused httpx
# connection gets.
_UNREACHABLE_ERRNOS = frozenset(
    e
    for e in (
        getattr(socket, "ECONNREFUSED", None),
        getattr(socket, "EHOSTUNREACH", None),
        getattr(socket, "ENETUNREACH", None),
        getattr(socket, "EADDRNOTAVAIL", None),
    )
    if isinstance(e, int)
)


def _handshake_status(exc: BaseException) -> int | None:
    """The HTTP status a WebSocket handshake was refused with, when it carried one."""
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    return status if isinstance(status, int) and not isinstance(status, bool) else None


def _is_websocket(exc: BaseException, name: str) -> bool:
    """Whether this is one of websockets' own exceptions, without importing it here."""
    if not (type(exc).__module__ or "").startswith("websockets"):
        return False
    return any(cls.__name__ == name for cls in type(exc).__mro__)


def socket_failure(
    exc: BaseException,
    *,
    where: str = "the model server",
    provider: str = "",
    model: str = "",
    connecting: bool = False,
) -> Failure:
    """A failure from a socket that is not httpx: a WebSocket, a TLS handshake, a read.

    `connecting=True` means the call never reached the model, which is the fact that
    separates "never got there" from "stopped answering". The kinds are the table's
    own, so a live adapter answers the retry question the same way the HTTP ones do:
    a closed port will not open by asking again, a connection that timed out might,
    and a socket that stopped answering is worth one more try.
    """
    if isinstance(exc, (ConnectionRefusedError, socket.gaierror)) or (
        isinstance(exc, OSError) and exc.errno in _UNREACHABLE_ERRNOS
    ):
        return Failure(provider, model, UNREACHABLE, False, _wire_detail(f"could not reach {where}", exc), made=False)
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        if connecting:
            return Failure(
                provider, model, UNREACHABLE, True, _wire_detail(f"could not reach {where} in time", exc), made=False
            )
        return Failure(provider, model, TIMEOUT, True, _wire_detail(f"{where} stopped answering", exc))
    if isinstance(exc, ssl.SSLError):
        return Failure(
            provider, model, CONFIG, False, _wire_detail(f"the TLS handshake with {where} failed", exc), made=False
        )
    status = _handshake_status(exc)
    if status is not None:
        # A refused handshake is a status, so it is classified like any other: a key
        # or a model name that is wrong will not fix itself, a busy server might.
        failure = status_failure(
            status, _wire_detail(f"{where} refused the handshake", exc), host=where, provider=provider, model=model
        )
        return replace(failure, made=False)
    if any(_is_websocket(exc, name) for name in ("InvalidHandshake", "InvalidURI", "InvalidProxy")):
        return Failure(
            provider, model, CONFIG, False, _wire_detail(f"{where} is not a socket Drishti can open", exc), made=False
        )
    if _is_websocket(exc, "ConnectionClosed"):
        head = f"the handshake with {where} was closed" if connecting else f"{where} cut the reply short"
        return Failure(provider, model, BROKEN, True, _wire_detail(head, exc), made=not connecting)
    return Failure(provider, model, BROKEN, True, _wire_detail(f"the connection to {where} failed", exc))


def _wire_detail(head: str, exc: BaseException) -> str:
    """`head`, plus the exception's own words when it has any that are not noise."""
    words = " ".join(str(exc).split())
    name = type(exc).__name__
    if not words or words == name:
        return head
    return f"{head} ({words})"


def own_failure(
    kind: str,
    detail: str,
    *,
    provider: str = "",
    model: str = "",
    retryable: bool | None = None,
    status: int | None = None,
    made: bool | None = None,
) -> Failure:
    """A failure the adapter knows about without the wire: a missing key, a reply
    that was not a reply, an event that ended the stream early.

    `retryable` and `made` default from the kind, so a caller that says nothing
    gets the answer the table would give, and the caller that knows better (a
    wrong endpoint, a reply the server will never produce) says so.
    """
    if retryable is None:
        retryable = kind in (RATE_LIMITED, STALLED, CONFLICT, NOT_READY, SERVER, TIMEOUT, BROKEN, NO_REPLY)
    if made is None:
        made = kind not in (CONFIG, UNREACHABLE, NOT_RUNNING)
    return Failure(provider, model, kind, retryable, detail, status=status, made=made)


def failure_behind(exc: BaseException, *, provider: str = "", model: str = "") -> Failure | None:
    """The failure behind an exception, wrapping a raw transport error.

    None means the exception is not the provider's: a bug in our own code is
    left alone rather than dressed up as a model failure.
    """
    failure = getattr(exc, "failure", None)
    if isinstance(failure, Failure):
        return failure
    if isinstance(exc, httpx.HTTPError):
        return transport_failure(exc, host=_host_of(exc), provider=provider, model=model)
    if type(exc).__name__ == "ProviderError" and provider:
        # An adapter's own refusal that did not carry a failure: name it, and do
        # not claim a retry helps, because nothing said it does.
        return own_failure(
            ERROR, str(exc).strip() or "the model call failed", provider=provider, model=model, retryable=False
        )
    return None


def _host_of(exc: BaseException) -> str:
    try:
        request = getattr(exc, "request", None)
    except RuntimeError:  # .request raises when there was no request
        return ""
    url = getattr(request, "url", None)
    return str(getattr(url, "host", "") or "") if url is not None else ""


def ending(exc: BaseException, *, provider: str = "", model: str = "") -> tuple[str, str]:
    """(the sentence a person reads, the model name to put in front of it).

    The sentence has no model name in it on purpose: the overlay already writes
    "Model call failed (<name>): ", and saying the name twice reads like two
    different failures. Empty name means the exception was not the provider's.
    """
    from drishti.redact import error_text

    failure = failure_behind(exc, provider=provider, model=model)
    if failure is None:
        return error_text(exc), ""
    return failure.sentence_body(), failure.name()
