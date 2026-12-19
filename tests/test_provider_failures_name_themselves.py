"""The adapters that are not the nine on the page name themselves too.

Ollama's own API, the two live sockets and the Codex CLI are provider paths as
well. A failure from any of them used to reach a person as a bare sentence with
no model named and nothing about a retry. One rule matters most here: a local
server that was never started must not say "try again", because the honest
answer is "start it".
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from drishti.engine.provider import _http
from drishti.engine.provider import chatgpt, gemini_live, ollama, openai_realtime
from drishti.engine.provider.base import Message, ProviderError
from drishti.engine.provider.errors import NOT_RUNNING

MESSAGES = [Message("user", "click Save")]


def faked(monkeypatch: pytest.MonkeyPatch, transport: httpx.MockTransport) -> None:
    monkeypatch.setattr(_http, "client", lambda base_url="": httpx.AsyncClient(transport=transport))


def refuse(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("[Errno 111] Connection refused", request=request)


def answers(status: int) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=b'{"error": {"message": "no", "code": "c1"}}')

    return handler


def collect(provider: Any) -> None:
    async def run() -> None:
        async for _ in provider.stream(MESSAGES, max_tokens=600):
            pass

    asyncio.run(run())


def refusal(provider: Any) -> ProviderError:
    with pytest.raises(ProviderError) as caught:
        collect(provider)
    return caught.value


def model() -> Any:
    return ollama.OllamaProvider("qwen3-vl:8b", "http://127.0.0.1:11434/v1")


def test_an_ollama_that_is_not_running_says_to_start_it(monkeypatch: pytest.MonkeyPatch) -> None:
    faked(monkeypatch, httpx.MockTransport(refuse))
    err = refusal(model())
    assert err.failure is not None
    assert err.failure.name() == "ollama:qwen3-vl:8b"
    assert err.failure.kind == NOT_RUNNING
    assert (err.failure.retryable, err.failure.made) == (False, False)
    # The sentence the tree already shipped, pinned here so a rewrite cannot
    # quietly replace it again: it says what was observed and where, not a cause.
    assert str(err) == "ollama did not answer at http://127.0.0.1:11434"
    # The way back is the `local_model_not_running` row's, not a sentence of its own.
    from drishti.failures import row as failure_row

    advice = err.failure.advice()
    assert advice == failure_row("local_model_not_running").fix
    assert "Try again in a moment" not in advice, "a server that is not running is not a busy server"


def test_an_ollama_busy_or_broken_server_is_classified_by_its_status(monkeypatch: pytest.MonkeyPatch) -> None:
    faked(monkeypatch, httpx.MockTransport(answers(503)))
    busy = refusal(model())
    assert busy.failure is not None and busy.failure.retryable is True

    faked(monkeypatch, httpx.MockTransport(answers(401)))
    wrong = refusal(model())
    assert wrong.failure is not None and wrong.failure.retryable is False


def test_an_ollama_stream_that_ends_early_names_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    faked(monkeypatch, httpx.MockTransport(lambda request: httpx.Response(200, content=b'{"message": {}}\n')))
    err = refusal(model())
    assert err.failure is not None
    assert err.failure.name() == "ollama:qwen3-vl:8b"
    assert err.failure.retryable is True


def test_a_live_provider_with_no_key_names_itself() -> None:
    live = gemini_live.GeminiLiveProvider(model="gemini-4-live", api_key=None)
    err = refusal(live)
    assert err.failure is not None
    assert err.failure.name() == "gemini-live:gemini-4-live"
    assert (err.failure.retryable, err.failure.made) == (False, False)


def test_a_live_socket_that_closed_is_worth_another_try() -> None:
    """The socket, not the handshake: the call reached the model and the line broke."""
    from websockets.exceptions import ConnectionClosed

    session = gemini_live.GeminiLiveSession(
        model="gemini-4-live",
        config=gemini_live.LiveSessionConfig(),
        api_key="k",
    )
    err = session._ws_closed_error(ConnectionClosed(None, None))
    assert err.failure is not None
    assert err.failure.name() == "gemini-live:gemini-4-live"
    assert (err.failure.retryable, err.failure.made) == (True, True)


def test_the_realtime_provider_with_no_key_names_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    err = refusal(openai_realtime.OpenAIRealtime("gpt-realtime-2.1", api_key=None))
    assert err.failure is not None
    assert err.failure.name() == "openai-realtime:gpt-realtime-2.1"
    assert err.failure.retryable is False


def test_a_codex_cli_that_is_not_running_says_to_start_it() -> None:
    class Silent:
        async def recv(self) -> None:
            return None

        async def send(self, msg: Any) -> None:
            return None

    async def run() -> ProviderError:
        client = chatgpt.CodexClient(Silent())  # type: ignore[arg-type]
        client.closed = True  # the process is gone, which is the fact under test
        with pytest.raises(ProviderError) as caught:
            await client.request("thread/start", {})
        return caught.value

    err = asyncio.run(run())
    assert err.failure is not None
    assert err.failure.name() == "chatgpt"
    assert err.failure.kind == NOT_RUNNING
    from drishti.failures import row as failure_row

    assert err.failure.advice() == failure_row("local_model_not_running").fix
    # The sentence names the binary, so a person knows which one to start.
    assert "codex" in err.failure.detail
