"""Empty model content must fail loudly with a named error, never silently no-op."""

from __future__ import annotations

import pytest

from drishti.engine.commands import EmptyModelContent, require_non_empty_content


def test_empty_string_raises_named_failure() -> None:
    with pytest.raises(EmptyModelContent, match="empty content"):
        require_non_empty_content("", provider="ollama:qwen3-vl:2b")


def test_whitespace_only_raises_named_failure() -> None:
    with pytest.raises(EmptyModelContent, match="empty content"):
        require_non_empty_content("   \n\t  ", provider="ollama:qwen3-vl:2b")


def test_non_empty_content_passes_through() -> None:
    out = require_non_empty_content('click 509 470\ntype "hello"', provider="ollama:qwen2.5:1.5b")
    assert out == 'click 509 470\ntype "hello"'


def test_ollama_stream_refuses_thinking_only_empty_reply() -> None:
    import asyncio
    import json

    import httpx

    from drishti.engine.provider import Message, ProviderError, _http
    from drishti.engine.provider.ollama import OllamaProvider

    body = "\n".join([
        json.dumps({"message": {"role": "assistant", "content": "", "thinking": "hmm"}, "done": False}),
        json.dumps({"message": {"role": "assistant", "content": ""}, "done": True, "eval_count": 64}),
    ]) + "\n"

    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=body.encode("utf-8")))
    orig_client = _http.client

    def fake_client(root: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport)

    _http.client = fake_client
    try:
        provider = OllamaProvider("qwen3-vl:2b", base_url="http://127.0.0.1:11434/v1")

        async def collect() -> list[str]:
            return [chunk async for chunk in provider.stream([Message(role="user", content="hi")])]

        with pytest.raises(ProviderError, match="empty content"):
            asyncio.run(collect())
    finally:
        _http.client = orig_client
