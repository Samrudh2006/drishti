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
