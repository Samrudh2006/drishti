"""A Gemini Live call that never opens names itself, and says whether to ask again.

The handshake is the one part of a live call that can fail before the model is
reached at all, and it used to leave as a bare `OSError`: no adapter named, nothing
said about a retry. A setup that opened and then went quiet had the same shape, as a
bare `TimeoutError`.

Both tests fail when the wrap is removed, because the bare exception is what comes out
and `pytest.raises(ProviderError)` catches nothing.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.engine.provider import errors, gemini_live
from drishti.engine.provider.base import ProviderError
from drishti.engine.types import Message
from tests.hosts import mentions

MESSAGES = [Message("user", "click Save")]


class Silent:
    """A socket that accepts writes and never answers."""

    async def send(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def recv(self) -> Any:
        await asyncio.sleep(3600)
        return None

    async def close(self) -> None:
        return None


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


def test_a_live_handshake_that_cannot_connect_names_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gemini_live, "connect", refuse)
    err = refusal(gemini_live.GeminiLiveProvider(model="gemini-4-live", api_key="k"))
    assert err.failure is not None
    assert err.failure.name() == "gemini-live:gemini-4-live"
    assert err.failure.kind == errors.UNREACHABLE
    assert (err.failure.retryable, err.failure.made) == (False, False)
    # The address is in the sentence: "connection refused" with no host is not actionable.
    assert mentions(err.failure.detail, "generativelanguage.googleapis.com")
    assert "Connection refused" in err.failure.detail


def test_a_live_setup_that_never_finishes_is_a_timeout_that_names_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gemini_live, "connect", lambda *args, **kwargs: opened(Silent()))
    session = gemini_live.GeminiLiveSession(
        model="gemini-4-live",
        api_key="k",
        config=gemini_live.LiveSessionConfig(recv_timeout_s=0.05),
    )
    with pytest.raises(ProviderError) as caught:
        asyncio.run(session.connect())
    err = caught.value
    assert err.failure is not None
    assert err.failure.name() == "gemini-live:gemini-4-live"
    assert err.failure.kind == errors.TIMEOUT
    assert (err.failure.retryable, err.failure.made) == (True, True)
