"""Every vendor the page lists, against every class of failure.

The page claims nine vendors (docs/index.html, "Works with the model you pick").
A failure is only a failure a person can act on if each of them names itself, says
whether asking again can help, and never lets a raw httpx exception out in place
of an answer. One adapter and one error would prove none of that, so this file is
the nine by the classes, over the real streaming adapters.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any, Callable

import httpx
import pytest

from drishti.engine.provider import VENDORS as REGISTRY
from drishti.engine.provider import _http
from drishti.engine.provider import anthropic, deepseek, gemini, openai_compatible, openai_responses, openrouter, vercel
from drishti.engine.provider.base import ProviderError
from drishti.engine.types import Message

MESSAGES = [Message("system", "You are Drishti."), Message("user", "click Save")]

# The nine the page lists, each with the adapter that serves it and the model
# this file drives. The keys are the vendor half of a `vendor:model` spec.
VENDORS: dict[str, tuple[str, Callable[[], Any]]] = {
    "openai": (
        "gpt-6-luna",
        lambda: openai_responses.OpenAIResponses("gpt-6-luna", api_key="k", base_url="https://api.example.com/v1"),
    ),
    "anthropic": (
        "claude-5-sonnet",
        lambda: anthropic.AnthropicProvider("claude-5-sonnet", "k", "https://api.example.com/v1"),
    ),
    "gemini": (
        "gemini-4-flash",
        # thinking off: a 400 with a thinking setting is retried once without it
        # (tests/test_engine_providers.py), and that one retry is not this file's
        # subject. The status classes below are answered the same way either way.
        lambda: gemini.GeminiProvider("gemini-4-flash", "k", "https://api.example.com/v1beta", thinking=None),
    ),
    "openrouter": (
        "google/gemini-3.1-flash-lite",
        lambda: openrouter.OpenRouterProvider("google/gemini-3.1-flash-lite", "k", "https://api.example.com/v1"),
    ),
    "deepseek": (
        "deepseek-flash",
        lambda: deepseek.DeepSeekProvider("deepseek-flash", "k", "https://api.example.com/v1"),
    ),
    "vercel": (
        "openai/gpt-6-luna",
        lambda: vercel.VercelProvider("openai/gpt-6-luna", "k", "https://api.example.com/v1"),
    ),
    "ollama": (
        "qwen3-vl:8b",
        lambda: openai_compatible.OpenAICompatibleProvider(
            "qwen3-vl:8b", None, "http://127.0.0.1:11434/v1", vendor="ollama"
        ),
    ),
    "lmstudio": (
        "local-model",
        lambda: openai_compatible.OpenAICompatibleProvider(
            "local-model", None, "http://127.0.0.1:1234/v1", vendor="lmstudio"
        ),
    ),
    "vllm": (
        "local-model",
        lambda: openai_compatible.OpenAICompatibleProvider(
            "local-model", None, "http://127.0.0.1:8000/v1", vendor="vllm"
        ),
    ),
}

# The names the page prints, and the spec vendor each one is.
PAGE_NAMES = {
    "OpenAI": "openai",
    "Anthropic": "anthropic",
    "Gemini": "gemini",
    "OpenRouter": "openrouter",
    "DeepSeek": "deepseek",
    "Vercel AI Gateway": "vercel",
    "Ollama": "ollama",
    "LM Studio": "lmstudio",
    "vLLM": "vllm",
}

# status -> whether asking again can help
STATUSES = [
    (408, True),
    (409, True),
    (425, True),
    (429, True),
    (500, True),
    (502, True),
    (503, True),
    (504, True),
    (401, False),
    (403, False),
    (404, False),
    (400, False),
    (422, False),
]

# transport exception -> (retryable, reached the model at all)
TRANSPORT: list[tuple[httpx.HTTPError, bool, bool]] = [
    (httpx.ConnectError("[Errno 111] Connection refused"), False, False),
    (httpx.ConnectTimeout("timed out"), True, False),
    (httpx.ReadTimeout("timed out"), True, True),
    (httpx.RemoteProtocolError("peer closed connection"), True, True),
]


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


def failing(exc: httpx.HTTPError) -> httpx.MockTransport:
    """A transport that raises `exc` on every request."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    return httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
def no_sleeping(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record the waits instead of sleeping through four tries per case."""
    recorded: list[float] = []

    async def fake_wait(seconds: float) -> None:
        recorded.append(seconds)

    monkeypatch.setattr(_http, "_wait", fake_wait)
    return recorded


def faked(monkeypatch: pytest.MonkeyPatch, transport: httpx.MockTransport) -> None:
    monkeypatch.setattr(_http, "client", lambda base_url="": httpx.AsyncClient(transport=transport))


def refusal(provider: Any) -> ProviderError:
    """The failure one stream raises, with the adapter's own classification on it."""

    async def run() -> None:
        async for _ in provider.stream(MESSAGES, max_tokens=600):
            pass

    with pytest.raises(ProviderError) as caught:
        asyncio.run(run())
    return caught.value


def status_wire(status: int) -> Wire:
    return Wire(httpx.Response(status, content=b'{"error": {"message": "no", "code": "c1"}}'))


def check(err: ProviderError, vendor: str, model: str, *, retryable: bool, made: bool) -> None:
    """The four things every vendor's failure has to say, whatever the class."""
    failure = err.failure
    assert failure is not None, "the failure carries no classification"
    assert failure.provider == vendor and failure.model == model
    assert failure.name() == f"{vendor}:{model}"
    assert failure.retryable is retryable
    assert failure.made is made
    # The sentence a person reads names the adapter and says both halves.
    assert failure.sentence().startswith(f"Model call failed ({vendor}:{model}): ")
    assert failure.advice() in failure.sentence()
    # And it is the exception's own sentence too, for anything that logs it alone.
    assert err.provider == f"{vendor}:{model}"
    assert err.retryable is retryable


@pytest.mark.parametrize("vendor", sorted(VENDORS))
@pytest.mark.parametrize("status,retryable", STATUSES, ids=[str(s) for s, _ in STATUSES])
def test_every_vendor_classifies_every_status(
    monkeypatch: pytest.MonkeyPatch, vendor: str, status: int, retryable: bool
) -> None:
    model, build = VENDORS[vendor]
    wire = status_wire(status)
    faked(monkeypatch, wire.transport())
    err = refusal(build())
    check(err, vendor, model, retryable=retryable, made=True)
    # Retried exactly when the taxonomy says asking again can help, and not once more.
    assert len(wire.requests) == (_http.MAX_ATTEMPTS if retryable else 1)
    assert f"HTTP {status}" in str(err)


@pytest.mark.parametrize("vendor", sorted(VENDORS))
@pytest.mark.parametrize(
    "exc,retryable,made",
    TRANSPORT,
    ids=[type(exc).__name__ for exc, _, _ in TRANSPORT],
)
def test_every_vendor_classifies_every_transport_failure(
    monkeypatch: pytest.MonkeyPatch, vendor: str, exc: httpx.HTTPError, retryable: bool, made: bool
) -> None:
    model, build = _ = VENDORS[vendor]
    faked(monkeypatch, failing(exc))
    err = refusal(build())
    check(err, vendor, model, retryable=retryable, made=made)
    assert "httpx" not in str(err) and type(exc).__name__ not in str(err)
    if not made:
        # The row's words rather than one spelling of them: a failure that never left the
        # machine says what could not be reached, and the address it names is the wire's.
        assert "could not reach" in err.failure.sentence(), err.failure.sentence()


# The three that run on this machine take no key, so a missing one is not their
# failure. The six hosted ones cannot be called without one.
KEYED = ["anthropic", "deepseek", "gemini", "openai", "openrouter", "vercel"]


@pytest.mark.parametrize("vendor", KEYED)
def test_a_hosted_vendor_with_no_key_names_itself(monkeypatch: pytest.MonkeyPatch, vendor: str) -> None:
    """A key that is missing is a failure of that adapter, not a bare sentence."""
    model, build = VENDORS[vendor]
    provider = build()
    faked(monkeypatch, Wire(httpx.Response(200, content=b"")).transport())
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    # The attribute each adapter reads its key from: `api_key` on the Responses
    # wire, `_key` on every other one.
    setattr(provider, "api_key" if hasattr(provider, "api_key") else "_key", None)
    err = refusal(provider)
    check(err, vendor, model, retryable=False, made=False)
    assert "will not help" in err.failure.advice()


def test_the_page_lists_nine_vendors_and_every_one_is_covered() -> None:
    page = (Path(__file__).resolve().parents[1] / "docs" / "index.html").read_text(encoding="utf-8")
    names = re.findall(r'<li><img src="assets/brand/providers/[^"]+"[^>]*>([^<]+)</li>', page)
    listed = list(dict.fromkeys(name.strip() for name in names))
    assert listed == list(PAGE_NAMES), "the page's provider row changed; the matrix has to follow it"
    assert len(listed) == 9
    for name, vendor in PAGE_NAMES.items():
        assert vendor in VENDORS, f"{name} is on the page and no case covers it"
        assert vendor in REGISTRY, f"{name} is on the page and no adapter serves it"
