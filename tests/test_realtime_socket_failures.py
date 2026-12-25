"""The OpenAI Realtime socket names itself when it cannot open, stalls, or drops.

The stall is the case the provider taxonomy was written for: a socket that goes quiet
used to raise a bare `TimeoutError`, so a person read "a timeout" with no model named
and no answer about whether asking again helps. A refused handshake had the same
shape, as a bare `OSError`.

Every test here fails when the wrap is removed, because the bare exception is what
comes out and `pytest.raises(ProviderError)` catches nothing.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from websockets.exceptions import ConnectionClosed

from drishti.engine.provider import errors, openai_realtime
from drishti.engine.provider.base import ProviderError
from drishti.engine.types import Message
from tests.hosts import mentions

MESSAGES = [Message("user", "click Save")]


class Stall:
    """A socket whose read times out the way `asyncio.wait_for` reports it."""

    async def send(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def recv(self) -> Any:
        raise asyncio.TimeoutError()


class Gone:
    """A socket the far end closed mid-reply."""

    async def send(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def recv(self) -> Any:
        raise ConnectionClosed(None, None)


def opened(socket: Any) -> Any:
    """An async context manager around `socket`, the shape `connect(...)` returns."""

    class Opened:
        async def __aenter__(self) -> Any:
            return socket

        async def __aexit__(self, *exc: Any) -> bool:
            return False

    return Opened()


def refuse(*args: Any, **kwargs: Any) -> Any:
    raise ConnectionRefusedError(111, "Connection refused")


def refusal(provider: Any) -> ProviderError:
    async def run() -> None:
        async for _ in provider.stream(MESSAGES, max_tokens=600):
            pass

    with pytest.raises(ProviderError) as caught:
        asyncio.run(run())
    return caught.value


def test_a_realtime_handshake_that_cannot_connect_names_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_realtime, "connect", refuse)
    err = refusal(openai_realtime.OpenAIRealtime("gpt-realtime-2.1", api_key="k"))
    assert err.failure is not None
    assert err.failure.name() == "openai-realtime:gpt-realtime-2.1"
    assert err.failure.kind == errors.UNREACHABLE
    assert (err.failure.retryable, err.failure.made) == (False, False)
    assert mentions(err.failure.detail, "api.openai.com")


def test_a_realtime_receive_that_stalls_is_a_timeout_that_names_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(openai_realtime, "connect", lambda *args, **kwargs: opened(Stall()))
    err = refusal(openai_realtime.OpenAIRealtime("gpt-realtime-2.1", api_key="k"))
    assert err.failure is not None
    assert err.failure.name() == "openai-realtime:gpt-realtime-2.1"
    assert err.failure.kind == errors.TIMEOUT
    assert (err.failure.retryable, err.failure.made) == (True, True)
    assert "stopped answering" in err.failure.detail


def test_a_realtime_socket_closed_mid_reply_is_a_broken_reply_worth_another_try(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(openai_realtime, "connect", lambda *args, **kwargs: opened(Gone()))
    err = refusal(openai_realtime.OpenAIRealtime("gpt-realtime-2.1", api_key="k"))
    assert err.failure is not None
    assert err.failure.name() == "openai-realtime:gpt-realtime-2.1"
    assert err.failure.kind == errors.BROKEN
    assert (err.failure.retryable, err.failure.made) == (True, True)
