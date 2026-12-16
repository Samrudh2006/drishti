"""Our provider package on its own terms.

What a caller can feel from any provider is pinned in test_engine_providers.py,
which runs against whichever package DRISHTI_PROVIDERS_ROOT names. This file is
what is left once the comparison with the other implementation is gone: the
wiring from a spec to an adapter, the error a caller actually reads, and the
stream reader against the servers that leave the blank line out.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Callable

import httpx
import pytest

from drishti.engine.provider import VENDORS, get_provider
from drishti.engine.provider import _http as ours_http
from drishti.engine.provider import gemini as ours_gemini
from drishti.engine.provider import openai_compatible as ours_chat
from drishti.engine.provider.base import ProviderError
# night2 moved the types out of the vendored tree; the rest of this file is main's body.
from drishti.engine.types import Frame, Message


def messages() -> list[Message]:
    return [
        Message(role="system", content="You are Drishti."),
        Message(role="user", content="click Save"),
    ]


def frames() -> list[Frame]:
    return [Frame(jpeg=b"\xff\xd8jpeg", width=640, height=400, t=0.0)]


def sse(objects: list[dict[str, Any]], *, blank: bool = True) -> bytes:
    out = []
    for obj in objects:
        out.append("data: " + json.dumps(obj))
        if blank:
            out.append("")
    return ("\n".join(out) + "\n").encode()


def route(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def collect(
    provider: Any, transport: httpx.MockTransport, monkeypatch: pytest.MonkeyPatch
) -> tuple[list[str], Any]:
    """Run one stream through `provider`, with this package's pooled client faked."""

    async def run() -> tuple[list[str], Any]:
        monkeypatch.setattr(ours_http, "client", lambda base_url="": httpx.AsyncClient(transport=transport))
        deltas = [text async for text in provider.stream(messages(), images=frames(), max_tokens=600)]
        return deltas, provider.timing

    return asyncio.run(run())


# ------------------------------------------------------------------------ wiring


def test_every_vendor_in_the_table_builds_its_adapter() -> None:
    for vendor, module in VENDORS.items():
        spec = f"{vendor}:model-x" if vendor not in ("fake", "chatgpt", "codex") else vendor
        assert type(get_provider(spec)).__module__ == f"drishti.engine.provider.{module}", vendor


def test_an_unknown_vendor_is_refused_with_the_ones_we_serve() -> None:
    with pytest.raises(ValueError, match="unknown provider vendor 'nope'"):
        get_provider("nope:model")
    with pytest.raises(ValueError, match="needs a model"):
        get_provider("gemini")


def test_a_spec_keeps_the_model_after_the_first_colon() -> None:
    provider = get_provider("ollama:qwen3-vl:8b")
    assert (provider.vendor, provider.model, provider.name) == ("ollama", "qwen3-vl:8b", "ollama:qwen3-vl:8b")


# ------------------------------------------------------------------------ bodies


def test_the_chat_body_holds_the_frames_as_data_urls() -> None:
    frame = frames()[0]
    body = ours_chat.build_payload("qwen3-vl:8b", messages(), [frame], 600)
    assert body["messages"][-1]["content"] == [
        {"type": "image_url", "image_url": {"url": frame.data_url()}},
        {"type": "text", "text": "click Save"},
    ]
    assert (body["stream"], body["max_tokens"], body["temperature"]) == (True, 600, 0.2)


@pytest.mark.parametrize(
    ("model", "thinking"),
    [
        ("gemini-2.5-flash", {"thinkingBudget": 0}),
        ("gemini-3.1-flash", {"thinkingLevel": "minimal"}),
        ("gemini-3.8-flash", {"thinkingLevel": "low"}),
        ("gemini-4-flash", {"thinkingLevel": "low"}),
        ("gemini-2.5-pro", None),
    ],
)
def test_the_thinking_setting_a_gemini_model_gets(model: str, thinking: dict | None) -> None:
    assert ours_gemini.default_thinking(model) == thinking


def test_coordinate_space_matches() -> None:
    from drishti.engine.commands import model_space

    for model in ("qwen3-vl:8b", "gemini-2.5-flash", "gpt-6", "qwen2.5-vl-72b"):
        assert ours_chat.OpenAICompatibleProvider(model, None, "http://x/v1").coordinate_space == model_space(model)


# ------------------------------------------------------------------------ streams


def test_a_chat_stream_without_blank_separators_still_yields_each_object(monkeypatch: pytest.MonkeyPatch) -> None:
    body = sse([{"choices": [{"delta": {"content": "a"}}]}, {"choices": [{"delta": {"content": "b"}}]}], blank=False)
    transport = route(lambda request: httpx.Response(200, content=body))
    provider = ours_chat.OpenAICompatibleProvider("m", None, "http://127.0.0.1:11434/v1")
    deltas, _ = collect(provider, transport, monkeypatch)
    assert deltas == ["a", "b"]


def test_an_http_error_carries_the_vendors_words_and_its_code(monkeypatch: pytest.MonkeyPatch) -> None:
    body = json.dumps({"error": {"message": "Incorrect API key provided", "code": "invalid_api_key"}}).encode()
    transport = route(lambda request: httpx.Response(401, content=body))
    provider = ours_chat.OpenAICompatibleProvider("m", "k", "https://api.example.com/v1")
    with pytest.raises(ProviderError) as caught:
        collect(provider, transport, monkeypatch)
    assert str(caught.value) == "HTTP 401 from api.example.com: Incorrect API key provided (invalid_api_key)"


def test_a_key_never_survives_in_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secretvalue123456")
    text = ours_http._safe_error_text(b'{"error":{"message":"bad key sk-ant-secretvalue123456 and Bearer abcdefghij"}}')
    assert "secretvalue" not in text
    assert "abcdefghij" not in text
    assert "bad key" in text
