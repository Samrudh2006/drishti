"""The planner's own model calls fail the way every other model call does.

`role_brains.transport` is a provider path with its own HTTP: Ollama's API for the
local rungs and Groq or OpenRouter for the cloud ones. Its failures used to be
bare sentences ("Ollama unavailable", "stream error"), and a cloud status came out
as an httpx exception, so the ending named no model and said nothing about a retry.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from drishti.engine import role_brains
from drishti.engine.provider.base import Message, ProviderError

MESSAGES = [Message("user", "which lane is this?")]


def rung(vendor: str = "groq", model: str = "llama-3.3-70b", key: str | None = "k") -> Any:
    return role_brains.Rung(vendor=vendor, model=model, seconds=6.0, key=key)


def collect(which: Any) -> list[str]:
    async def run() -> list[str]:
        return [text async for text in role_brains.transport(which, "router", MESSAGES, [], 100)]

    return asyncio.run(run())


def refusal(which: Any) -> ProviderError:
    with pytest.raises(ProviderError) as caught:
        collect(which)
    return caught.value


def cloud(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    monkeypatch.setattr(
        role_brains, "cloud_client", lambda base: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


def ollama(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    monkeypatch.setattr(role_brains, "client", lambda base="": httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def answers(status: int) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=b'{"error": {"message": "no", "code": "c1"}}')

    return handler


def test_a_bad_key_on_the_cloud_rung_names_the_rung_and_says_not_to_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    cloud(monkeypatch, answers(401))
    err = refusal(rung())
    assert err.failure is not None
    assert err.failure.name() == "groq:llama-3.3-70b"
    assert err.failure.retryable is False
    # The row's words: a refused key's sentence carries the `key_refused` fix, which says
    # what to do instead of restating that a retry cannot help.
    from drishti import failures

    assert failures.row("key_refused").fix in err.failure.sentence(), err.failure.sentence()
    assert "HTTPStatusError" not in str(err)


def test_a_broken_cloud_server_names_the_rung_and_is_worth_another_try(monkeypatch: pytest.MonkeyPatch) -> None:
    cloud(monkeypatch, answers(503))
    err = refusal(rung("openrouter", "qwen/qwen3-8b:free"))
    assert err.failure is not None
    assert err.failure.name() == "openrouter:qwen/qwen3-8b:free"
    assert err.failure.retryable is True


def test_an_ollama_that_is_not_running_never_reached_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("[Errno 111] Connection refused", request=request)

    ollama(monkeypatch, refuse)
    err = refusal(rung("ollama", "qwen3-vl:8b"))
    assert err.failure is not None
    assert err.failure.name() == "ollama:qwen3-vl:8b"
    assert (err.failure.retryable, err.failure.made) == (False, False)
    assert "could not reach" in err.failure.sentence(), err.failure.sentence()


def test_a_stream_that_ends_early_names_the_rung(monkeypatch: pytest.MonkeyPatch) -> None:
    def short(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"message": {"content": "screen"}}\n')

    ollama(monkeypatch, short)
    err = refusal(rung("ollama", "qwen3-vl:8b"))
    assert err.failure is not None
    assert err.failure.name() == "ollama:qwen3-vl:8b"
    assert err.failure.retryable is True


def test_an_unconfigured_rung_is_our_configuration_and_says_so() -> None:
    err = refusal(rung(key=None))
    assert err.failure is not None
    assert err.failure.name() == "groq:llama-3.3-70b"
    assert (err.failure.retryable, err.failure.made) == (False, False)
    assert "will not help" in err.failure.advice()


def test_a_paid_model_on_the_free_rung_is_refused_by_name() -> None:
    err = refusal(rung("openrouter", "openai/gpt-6-luna", key="k"))
    assert err.failure is not None
    assert err.failure.name() == "openrouter:openai/gpt-6-luna"
    assert err.failure.retryable is False
