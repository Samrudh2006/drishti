"""A busy model server is waited out, not turned into a failed task."""

import asyncio

import httpx
import pytest

from drishti.engine.provider import _http


class Wire:
    """An httpx transport that answers from a script and keeps what it was sent."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses[min(len(self.requests) - 1, len(self.responses) - 1)]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record the waits instead of sleeping through them."""
    recorded: list[float] = []

    async def fake_wait(seconds: float) -> None:
        recorded.append(seconds)

    monkeypatch.setattr(_http, "_wait", fake_wait)
    return recorded


def _use(monkeypatch: pytest.MonkeyPatch, wire: Wire) -> None:
    real = _http.client

    def build(base_url: str = "") -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=wire.transport())

    monkeypatch.setattr(_http, "client", build)
    assert real is not None


def _post() -> dict:
    return asyncio.run(_http.post_json("https://api.example.com/v1/x", headers={}, payload={}))


def test_a_429_is_waited_out_and_the_answer_kept(monkeypatch: pytest.MonkeyPatch, waits: list[float]) -> None:
    wire = Wire(httpx.Response(429, content=b"{}"), httpx.Response(200, json={"ok": True}))
    _use(monkeypatch, wire)
    assert _post() == {"ok": True}
    assert len(wire.requests) == 2
    assert waits == [1.0]


def test_retry_after_is_honoured(monkeypatch: pytest.MonkeyPatch, waits: list[float]) -> None:
    wire = Wire(
        httpx.Response(429, headers={"retry-after": "7"}, content=b"{}"),
        httpx.Response(200, json={"ok": True}),
    )
    _use(monkeypatch, wire)
    assert _post() == {"ok": True}
    assert waits == [7.0]


def test_a_retry_after_longer_than_the_cap_is_capped(monkeypatch: pytest.MonkeyPatch, waits: list[float]) -> None:
    wire = Wire(
        httpx.Response(503, headers={"retry-after": "3600"}, content=b"{}"),
        httpx.Response(200, json={"ok": True}),
    )
    _use(monkeypatch, wire)
    assert _post() == {"ok": True}
    assert waits == [_http.MAX_WAIT]


def test_it_gives_up_with_an_honest_sentence(monkeypatch: pytest.MonkeyPatch, waits: list[float]) -> None:
    wire = Wire(httpx.Response(500, content=b"{}"))
    _use(monkeypatch, wire)
    with pytest.raises(_http.ProviderError) as caught:
        _post()
    assert str(caught.value) == (
        f"the model server kept failing (HTTP 500 after {_http.MAX_ATTEMPTS} tries, nothing was sent)"
    )
    assert len(wire.requests) == _http.MAX_ATTEMPTS
    assert waits == [1.0, 2.0, 4.0]


def test_a_400_is_not_retried(monkeypatch: pytest.MonkeyPatch, waits: list[float]) -> None:
    wire = Wire(httpx.Response(400, content=b'{"error": "bad"}'))
    _use(monkeypatch, wire)
    with pytest.raises(_http.ProviderError) as caught:
        _post()
    assert "HTTP 400" in str(caught.value)
    assert len(wire.requests) == 1
    assert waits == []


def test_a_stream_retries_before_its_first_event(monkeypatch: pytest.MonkeyPatch, waits: list[float]) -> None:
    body = b'data: {"a": 1}\n\ndata: [DONE]\n\n'
    wire = Wire(httpx.Response(429, content=b"{}"), httpx.Response(200, content=body))
    _use(monkeypatch, wire)

    async def run() -> list[dict]:
        return [e async for e in _http.sse_json("https://api.example.com/v1/s", headers={}, payload={})]

    assert asyncio.run(run()) == [{"a": 1}]
    assert len(wire.requests) == 2
    assert waits == [1.0]


def test_the_sentence_carries_the_code_that_came_back(monkeypatch: pytest.MonkeyPatch, waits: list[float]) -> None:
    """A 503 must not tell the person a 429 happened, and a 429 is not "failing"."""
    wire = Wire(httpx.Response(503, content=b"{}"))
    _use(monkeypatch, wire)
    with pytest.raises(_http.ProviderError) as caught:
        _post()
    assert "HTTP 503" in str(caught.value)
    assert "kept failing" in str(caught.value)


def test_a_429_says_the_server_is_busy(monkeypatch: pytest.MonkeyPatch, waits: list[float]) -> None:
    wire = Wire(httpx.Response(429, content=b"{}"))
    _use(monkeypatch, wire)
    with pytest.raises(_http.ProviderError) as caught:
        _post()
    assert str(caught.value) == (
        f"the model server is busy (HTTP 429 after {_http.MAX_ATTEMPTS} tries, nothing was sent)"
    )
