"""Parity: our provider adapters against the vendored ones, on the same wire.

Every case feeds both adapters identical recorded bytes and compares what comes
out: the request body they would send, the deltas they yield, the token counts
they report and the error text they raise. Where we deliberately differ, the
test says so and why, instead of smoothing the difference over.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Callable

import httpx
import pytest

from drishti.engine.provider import anthropic as ours_anthropic
from drishti.engine.provider import gemini as ours_gemini
from drishti.engine.provider import openai as ours_openai
from drishti.engine.provider import wire as ours_wire
from vendored.providers import _http as vendored_http
from vendored.providers.anthropic import AnthropicProvider as VendoredAnthropic
from vendored.providers.gemini import GeminiProvider as VendoredGemini
from vendored.providers.openai_compatible import OpenAICompatibleProvider as VendoredChat
from drishti.engine.types import Frame, Message


def frames() -> list[Frame]:
    return [Frame(jpeg=b"\xff\xd8jpeg", width=640, height=400, t=0.0)]


def messages() -> list[Message]:
    return [
        Message(role="system", content="You are Drishti."),
        Message(role="user", content="click Save"),
        Message(role="assistant", content="el_press 1 12"),
        Message(role="user", content="now click Cancel"),
    ]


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
    provider: Any, transport: httpx.MockTransport, monkeypatch: pytest.MonkeyPatch, module: Any
) -> tuple[list[str], Any]:
    """Run one stream through `provider`, with this module's pooled client faked."""

    async def run() -> tuple[list[str], Any]:
        monkeypatch.setattr(module, "client", lambda base_url="": httpx.AsyncClient(transport=transport))
        deltas = [text async for text in provider.stream(messages(), images=frames(), max_tokens=600)]
        return deltas, provider.timing

    return asyncio.run(run())


# ---------------------------------------------------------------- request bodies


def test_chat_body_matches() -> None:
    got = ours_openai.body("qwen3-vl:8b", messages(), frames(), 600)
    want = __import__("vendored.providers.openai_compatible", fromlist=["build_payload"]).build_payload(
        "qwen3-vl:8b", messages(), frames(), 600
    )
    assert got == want


def test_anthropic_body_matches() -> None:
    got = ours_anthropic.body("claude-x", messages(), frames(), 600)
    want = __import__("vendored.providers.anthropic", fromlist=["build_payload"]).build_payload(
        "claude-x", messages(), frames(), 600
    )
    assert got == want


def test_gemini_body_matches() -> None:
    from vendored.providers.gemini import build_payload, default_thinking

    thinking = default_thinking("gemini-2.5-flash")
    got = ours_gemini.body(messages(), frames(), 600, ours_gemini.lowest_thinking("gemini-2.5-flash"))
    assert got == build_payload(messages(), frames(), 600, thinking)


@pytest.mark.parametrize(
    "model", ["gemini-2.5-flash", "gemini-3.1-flash", "gemini-3.8-flash", "gemini-4.0-flash", "gemini-2.5-pro"]
)
def test_gemini_thinking_choice_matches(model: str) -> None:
    from vendored.providers.gemini import default_thinking

    assert ours_gemini.lowest_thinking(model) == default_thinking(model)


def test_coordinate_space_matches() -> None:
    from drishti.engine.commands import model_space

    for model in ("qwen3-vl:8b", "gemini-2.5-flash", "gpt-6", "qwen2.5-vl-72b"):
        assert ours_openai.coordinate_space(model) == model_space(model)


# ------------------------------------------------------------------ streamed text


def test_anthropic_stream_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    events = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 812}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "hmm"}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "el_press "}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "1 12\n"}},
        {"type": "message_delta", "usage": {"output_tokens": 9}},
        {"type": "message_stop"},
    ]
    transport = route(lambda request: httpx.Response(200, content=sse(events)))
    mine, mine_timing = collect(
        ours_anthropic.AnthropicProvider("claude-x", "k", "https://api.anthropic.com/v1"),
        transport,
        monkeypatch,
        ours_wire,
    )
    theirs, their_timing = collect(
        VendoredAnthropic("claude-x", "k", "https://api.anthropic.com/v1"), transport, monkeypatch, vendored_http
    )
    assert mine == theirs == ["el_press ", "1 12\n"]
    assert (mine_timing.input_tokens, mine_timing.output_tokens) == (
        their_timing.input_tokens,
        their_timing.output_tokens,
    )


def test_chat_stream_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    events = [
        {"choices": [{"delta": {"content": "el_press "}}]},
        {"choices": [{"delta": {"content": "1 12\n"}}]},
        {"choices": [{"delta": {}}]},
        {"choices": [], "usage": {"prompt_tokens": 640, "completion_tokens": 7}},
    ]
    body = sse(events) + b"data: [DONE]\n\n"
    transport = route(lambda request: httpx.Response(200, content=body))
    mine, mine_timing = collect(
        ours_openai.OpenAIProvider("qwen3-vl:8b", None, "http://127.0.0.1:11434/v1"), transport, monkeypatch, ours_wire
    )
    theirs, their_timing = collect(
        VendoredChat("qwen3-vl:8b", None, "http://127.0.0.1:11434/v1"), transport, monkeypatch, vendored_http
    )
    assert mine == theirs == ["el_press ", "1 12\n"]
    assert (mine_timing.input_tokens, mine_timing.output_tokens) == (
        their_timing.input_tokens,
        their_timing.output_tokens,
    )


def test_chat_stream_without_blank_separators_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    body = sse([{"choices": [{"delta": {"content": "a"}}]}, {"choices": [{"delta": {"content": "b"}}]}], blank=False)
    transport = route(lambda request: httpx.Response(200, content=body))
    mine, _ = collect(
        ours_openai.OpenAIProvider("m", None, "http://127.0.0.1:11434/v1"), transport, monkeypatch, ours_wire
    )
    theirs, _ = collect(VendoredChat("m", None, "http://127.0.0.1:11434/v1"), transport, monkeypatch, vendored_http)
    assert mine == theirs == ["a", "b"]


def test_gemini_stream_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    events = [
        {"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}]}}]},
        {"candidates": [{"content": {"parts": [{"text": "el_press "}]}}]},
        {
            "candidates": [{"content": {"parts": [{"text": "1 12\n"}]}}],
            "usageMetadata": {"promptTokenCount": 900, "candidatesTokenCount": 6},
        },
    ]
    transport = route(lambda request: httpx.Response(200, content=sse(events)))
    mine, mine_timing = collect(
        ours_gemini.GeminiProvider("gemini-2.5-flash", "k", "https://generativelanguage.googleapis.com/v1beta"),
        transport,
        monkeypatch,
        ours_wire,
    )
    theirs, their_timing = collect(
        VendoredGemini("gemini-2.5-flash", "k", "https://generativelanguage.googleapis.com/v1beta"),
        transport,
        monkeypatch,
        vendored_http,
    )
    assert mine == theirs == ["el_press ", "1 12\n"]
    assert (mine_timing.input_tokens, mine_timing.output_tokens) == (
        their_timing.input_tokens,
        their_timing.output_tokens,
    )


# -------------------------------------------------------------------- failures


def test_http_error_text_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    body = json.dumps({"error": {"message": "Incorrect API key provided", "code": "invalid_api_key"}}).encode()
    transport = route(lambda request: httpx.Response(401, content=body))
    with pytest.raises(ours_wire.ProviderError) as mine:
        collect(
            ours_anthropic.AnthropicProvider("claude-x", "k", "https://api.anthropic.com/v1"),
            transport,
            monkeypatch,
            ours_wire,
        )
    from vendored.providers.base import ProviderError as VendoredError

    with pytest.raises(VendoredError) as theirs:
        collect(
            VendoredAnthropic("claude-x", "k", "https://api.anthropic.com/v1"), transport, monkeypatch, vendored_http
        )
    assert str(mine.value) == str(theirs.value)
    assert "invalid_api_key" in str(mine.value)


def test_truncated_anthropic_stream_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = route(
        lambda request: httpx.Response(
            200, content=sse([{"type": "content_block_delta", "delta": {"type": "text_delta", "text": "x"}}])
        )
    )
    with pytest.raises(ours_wire.ProviderError) as mine:
        collect(
            ours_anthropic.AnthropicProvider("c", "k", "https://api.anthropic.com/v1"),
            transport,
            monkeypatch,
            ours_wire,
        )
    from vendored.providers.base import ProviderError as VendoredError

    with pytest.raises(VendoredError) as theirs:
        collect(VendoredAnthropic("c", "k", "https://api.anthropic.com/v1"), transport, monkeypatch, vendored_http)
    assert str(mine.value) == str(theirs.value) == "Anthropic stream ended before message_stop"


def test_keys_never_survive_in_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secretvalue123456")
    text = ours_wire.error_text(b'{"error":{"message":"bad key sk-ant-secretvalue123456 and Bearer abcdefghij"}}')
    assert "secretvalue" not in text
    assert "abcdefghij" not in text
    assert "bad key" in text


def test_ours_is_off_until_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    from drishti.engine.provider import registry

    monkeypatch.delenv("DRISHTI_PROVIDERS", raising=False)
    assert registry.provider_from_env("anthropic:claude-x", None) is None
    monkeypatch.setenv("DRISHTI_PROVIDERS", "ours")
    assert registry.provider_from_env("anthropic:claude-x", None).name == "anthropic:claude-x"
    with pytest.raises(ValueError, match="does not serve 'openai'"):
        registry.provider_from_env("openai:gpt-6", None)


def test_the_tree_builds_ours_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    """The seam: the vendored registry is the only place the tree asks for a provider."""
    from vendored.providers import get_provider
    from vendored.providers.anthropic import AnthropicProvider as Vendored

    monkeypatch.delenv("DRISHTI_PROVIDERS", raising=False)
    assert type(get_provider("anthropic:claude-x")) is Vendored
    monkeypatch.setenv("DRISHTI_PROVIDERS", "ours")
    built = get_provider("anthropic:claude-x")
    assert type(built) is ours_anthropic.AnthropicProvider
    assert built.name == "anthropic:claude-x"
