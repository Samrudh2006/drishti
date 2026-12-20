"""A busy model server is waited out, not turned into a failed task."""

import asyncio
from typing import Any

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


# -- the whole table, not the five statuses that used to be here --------------

RETRYABLE = [408, 409, 425, 429, 500, 501, 502, 503, 504, 507, 599]
REQUEST_SIDE = [400, 401, 403, 404, 422]


@pytest.mark.parametrize("status", RETRYABLE)
def test_every_status_the_table_calls_retryable_is_retried(
    monkeypatch: pytest.MonkeyPatch, waits: list[float], status: int
) -> None:
    wire = Wire(httpx.Response(status, content=b"{}"), httpx.Response(200, json={"ok": True}))
    _use(monkeypatch, wire)
    assert _post() == {"ok": True}
    assert len(wire.requests) == 2
    assert waits == [1.0]


@pytest.mark.parametrize("status", REQUEST_SIDE)
def test_a_request_side_status_is_answered_once(
    monkeypatch: pytest.MonkeyPatch, waits: list[float], status: int
) -> None:
    wire = Wire(httpx.Response(status, content=b'{"error": "no"}'))
    _use(monkeypatch, wire)
    with pytest.raises(_http.ProviderError) as caught:
        _post()
    assert len(wire.requests) == 1
    assert waits == []
    # The classification travels with the sentence, so a caller that shows it can
    # say whether asking again would help.
    failure = caught.value.failure
    assert failure is not None and failure.retryable is False


def test_a_refused_connection_is_a_failure_naming_the_adapter(
    monkeypatch: pytest.MonkeyPatch, waits: list[float]
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("[Errno 111] Connection refused", request=request)

    monkeypatch.setattr(_http, "client", lambda base_url="": httpx.AsyncClient(transport=httpx.MockTransport(refuse)))
    with pytest.raises(_http.ProviderError) as caught:
        asyncio.run(
            _http.post_json("https://api.example.com/v1/x", headers={}, payload={}, provider="ollama", model="qwen3-vl:8b")
        )
    failure = caught.value.failure
    assert failure is not None
    assert (failure.provider, failure.model) == ("ollama", "qwen3-vl:8b")
    assert (failure.retryable, failure.made) == (False, False)
    # The reason is the exception's own sentence; the advice and the name travel
    # with the classification, which is what an ending shows. What the sentence carries
    # now is the row's words, so the property asserted is that it names what could not be
    # reached and carries the row's way back - not one spelling of "never reached the
    # model", which is the synonym this test used to measure.
    from drishti import failures

    assert "could not reach api.example.com" in failure.sentence(), failure.sentence()
    assert failures.row("model_unreachable").fix in failure.sentence(), failure.sentence()
    assert failure.sentence().startswith("Model call failed (ollama:qwen3-vl:8b): ")
    assert waits == [], "a wrong address is not asked again"


class Breaks(httpx.AsyncByteStream):
    """A body that delivers one event and then drops the connection."""

    def __init__(self, first: bytes) -> None:
        self.first = first

    async def __aiter__(self) -> Any:
        yield self.first
        raise httpx.ReadError("connection reset")


def test_a_stream_that_breaks_after_its_first_event_is_not_retried(
    monkeypatch: pytest.MonkeyPatch, waits: list[float]
) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200, stream=Breaks(b'data: {"a": 1}\n\n'), headers={"content-type": "text/event-stream"}
        )

    monkeypatch.setattr(_http, "client", lambda base_url="": httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    seen: list[dict] = []
    with pytest.raises(_http.ProviderError) as caught:
        async def take() -> None:
            async for event in _http.sse_json(
                "https://api.example.com/v1/s", headers={}, payload={}, provider="anthropic", model="c"
            ):
                seen.append(event)

        asyncio.run(take())
    assert seen == [{"a": 1}], "the half turn that arrived is still delivered"
    assert len(calls) == 1, "a turn that already started streaming is not replayed"
    assert waits == []
    failure = caught.value.failure
    assert failure is not None and failure.made is True and failure.retryable is True
