"""What the stream reader does with a real server's bytes, at the edges.

Two of these are losses that show up as a shorter answer rather than an error: an event
thrown away because a byte-order mark changed the shape of the line, and a stream that
never ends an event growing a buffer until the process dies.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from drishti.engine.provider import _http
from tests.hosts import mentions


class Wire:
    """An httpx transport that answers from a script."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses[min(len(self.requests) - 1, len(self.responses) - 1)]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def use(monkeypatch: pytest.MonkeyPatch, wire: Wire) -> None:
    def build(base_url: str = "") -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=wire.transport())

    monkeypatch.setattr(_http, "client", build)


def events() -> list[dict]:
    async def collect() -> list[dict]:
        return [event async for event in _http.sse_json("https://api.example.com/v1/s", headers={}, payload={})]

    return asyncio.run(collect())


def test_the_first_event_survives_a_byte_order_mark(monkeypatch: pytest.MonkeyPatch) -> None:
    """A BOM in front of "data:" made the first event of the turn disappear."""
    body = '\ufeffdata: {"a": 1}\n\ndata: {"b": 2}\n\n'.encode()
    use(monkeypatch, Wire(httpx.Response(200, content=body)))
    assert events() == [{"a": 1}, {"b": 2}]


def test_an_event_that_never_ends_is_refused_instead_of_buffered(monkeypatch: pytest.MonkeyPatch) -> None:
    """A truncated line is held for the next one to finish; held forever it is a leak.

    Before: a server that opened an object and never closed it grew this buffer for as
    long as the stream lasted, and the process died later somewhere else entirely.
    After: the stream is called broken once the held text passes the bound.
    """
    # A truncated object that ends where the parser ran out: this is the shape the
    # reader holds for the next line, which is the buffer that has to be bounded.
    body = b'data: {"a": [' + b"1," * 600_000  # over a megabyte of text, never closed
    use(monkeypatch, Wire(httpx.Response(200, content=body)))
    with pytest.raises(_http.ProviderError) as caught:
        events()
    assert "stream broke" in str(caught.value)
    assert "1 MB" in str(caught.value)


def test_a_successful_answer_that_is_not_json_names_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 200 with an HTML body is a proxy or a captive portal, not a library error.

    Before: `post_json` handed the decoder's own exception to whoever was waiting,
    which names no host, no provider and nothing a person can act on.
    """
    wire = Wire(httpx.Response(200, content=b"<html><body>sign in to the network</body></html>"))
    use(monkeypatch, wire)
    with pytest.raises(_http.ProviderError) as caught:
        asyncio.run(_http.post_json("https://api.example.com/v1/x", headers={}, payload={}))
    message = str(caught.value)
    assert mentions(message, "api.example.com")
    assert "not JSON" in message
    assert caught.value.failure is not None
