"""The two local servers, on their own wires: Ollama's native API and a GGUF server.

Both are read-only about the machine: these tests check what each adapter sends,
what it yields and what it refuses, and that asking which tags or which GGUF is
loaded never pulls, downloads or starts anything.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Callable, Sequence

import httpx
import pytest

from drishti.config import Config
from drishti.engine.commands import model_space
from drishti.engine.provider import get_provider
from drishti.engine.provider import _http as ours_http
from drishti.engine.provider import llamacpp as gguf
from drishti.engine.provider import ollama as native
from drishti.engine.provider.base import ProviderError
from drishti.engine.types import Frame, Message

MESSAGES = [Message("system", "You are Drishti."), Message("user", "click Save")]


def frames() -> list[Frame]:
    return [Frame(jpeg=b"\xff\xd8jpeg", width=640, height=400, t=0.0)]


def ndjson(*objects: Any) -> bytes:
    return ("\n".join(json.dumps(o) for o in objects) + "\n").encode()


def sse(objects: Sequence[Any]) -> bytes:
    return ("".join("data: " + json.dumps(obj) + "\n\n" for obj in objects)).encode()


def route(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def collect(provider: Any, transport: httpx.MockTransport, monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], Any]:
    """Every delta one stream yields, and the provider's timing when it finished."""

    async def run() -> tuple[list[str], Any]:
        monkeypatch.setattr(ours_http, "client", lambda base_url="": httpx.AsyncClient(transport=transport))
        deltas = [text async for text in provider.stream(MESSAGES, images=frames(), max_tokens=600)]
        return deltas, provider.timing

    return asyncio.run(run())


def collect_until_error(
    provider: Any, transport: httpx.MockTransport, monkeypatch: pytest.MonkeyPatch
) -> tuple[list[str], str]:
    """The deltas before a stream fails, and the sentence it failed with."""

    async def run() -> tuple[list[str], str]:
        monkeypatch.setattr(ours_http, "client", lambda base_url="": httpx.AsyncClient(transport=transport))
        seen: list[str] = []
        try:
            async for text in provider.stream(MESSAGES, images=frames(), max_tokens=600):
                seen.append(text)
        except ProviderError as exc:
            return seen, str(exc)
        raise AssertionError("the stream finished without an error")

    return asyncio.run(run())


# ------------------------------------------------------------------- Ollama's own API


def test_the_api_root_is_the_servers_root_not_the_openai_shim() -> None:
    assert native.api_root("http://localhost:11434/v1") == "http://localhost:11434"
    assert native.api_root("http://localhost:11434/v1/") == "http://localhost:11434"
    assert native.api_root("http://127.0.0.1:9000") == "http://127.0.0.1:9000"
    assert native.api_root("http://127.0.0.1:11434/ollama/v1") == "http://127.0.0.1:11434/ollama"


def test_the_native_body_carries_the_frames_the_options_and_the_thinking_flag() -> None:
    frame = frames()[0]
    body = native.payload("qwen3-vl:8b", MESSAGES, [frame], 600, think=True)
    assert (body["model"], body["stream"], body["think"]) == ("qwen3-vl:8b", True, True)
    assert body["options"] == {"num_predict": 600, "temperature": 0.2}
    assert body["messages"][-1] == {"role": "user", "content": "click Save", "images": [frame.b64()]}


def test_a_text_only_turn_sends_no_images_field() -> None:
    body = native.payload("qwen3:8b", MESSAGES, [], 100)
    assert "images" not in body["messages"][-1]
    assert body["think"] is False


def test_frames_land_on_a_user_turn_even_when_the_last_turn_is_not_one() -> None:
    body = native.payload("qwen3-vl:8b", [Message("user", "hi"), Message("system", "be brief")], frames(), 100)
    assert [turn["role"] for turn in body["messages"]] == ["user", "system", "user"]
    assert body["messages"][-1]["images"]


def test_a_stream_yields_each_line_and_records_the_token_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    body = ndjson(
        {"message": {"content": "a"}, "done": False},
        {"message": {"content": "b"}, "done": False},
        {"message": {"content": ""}, "done": True, "prompt_eval_count": 41, "eval_count": 3},
    )
    provider = native.OllamaProvider("qwen3:8b", "http://127.0.0.1:11434/v1")
    deltas, timing = collect(provider, route(lambda request: httpx.Response(200, content=body)), monkeypatch)
    assert deltas == ["a", "b"]
    assert (timing.input_tokens, timing.output_tokens) == (41, 3)
    assert timing.done_at is not None and timing.first_token_at is not None


def test_the_request_goes_to_the_native_chat_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=ndjson({"message": {"content": "a"}, "done": True}))

    provider = native.OllamaProvider("qwen3:8b", "http://127.0.0.1:11434/v1")
    collect(provider, route(handler), monkeypatch)
    assert str(seen[0].url) == "http://127.0.0.1:11434/api/chat"
    assert json.loads(seen[0].content)["model"] == "qwen3:8b"


def test_a_missing_tag_is_one_sentence_with_the_servers_own_words(monkeypatch: pytest.MonkeyPatch) -> None:
    body = ndjson({"error": "model 'qwen9:99b' not found, try pulling it first"})
    provider = native.OllamaProvider("qwen9:99b", "http://127.0.0.1:11434/v1")
    seen, message = collect_until_error(provider, route(lambda request: httpx.Response(200, content=body)), monkeypatch)
    assert seen == []
    assert message == "ollama error: model 'qwen9:99b' not found, try pulling it first"


def test_an_http_error_names_ollama_and_keeps_the_status(monkeypatch: pytest.MonkeyPatch) -> None:
    body = json.dumps({"error": "model 'x' not found"}).encode()
    provider = native.OllamaProvider("x", "http://127.0.0.1:11434/v1")
    with pytest.raises(ProviderError) as caught:
        collect(provider, route(lambda request: httpx.Response(404, content=body)), monkeypatch)
    assert str(caught.value) == "HTTP 404 from ollama: model 'x' not found"


def test_a_server_that_is_not_running_is_a_sentence_not_a_traceback(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    provider = native.OllamaProvider("qwen3:8b", "http://127.0.0.1:11434/v1")
    with pytest.raises(ProviderError) as caught:
        collect(provider, route(handler), monkeypatch)
    assert str(caught.value) == "ollama did not answer at http://127.0.0.1:11434"


def test_a_stream_that_stops_without_done_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    body = ndjson({"message": {"content": "a"}, "done": False})
    provider = native.OllamaProvider("qwen3:8b", "http://127.0.0.1:11434/v1")
    seen, message = collect_until_error(provider, route(lambda request: httpx.Response(200, content=body)), monkeypatch)
    assert seen == ["a"]
    assert message == "ollama closed the stream without a done line"


def test_the_adapter_names_itself_and_speaks_the_models_coordinate_space() -> None:
    provider = native.OllamaProvider("qwen3-vl:8b")
    assert (provider.vendor, provider.model, provider.name) == ("ollama", "qwen3-vl:8b", "ollama:qwen3-vl:8b")
    assert provider.coordinate_space == model_space("qwen3-vl:8b")
    assert provider.supports_images is True


def test_an_ollama_spec_builds_the_native_adapter() -> None:
    provider = get_provider("ollama:qwen3-vl:8b")
    assert isinstance(provider, native.OllamaProvider)
    assert provider.root == "http://localhost:11434"


def test_thinking_is_off_unless_the_config_keeps_it_on() -> None:
    config = Config()
    assert native.create("qwen3:8b", config).think is False
    config.ollama = {"think": ["qwen3:8b"]}
    assert native.create("qwen3:8b", config).think is True


def test_which_tags_are_pulled_is_a_read() -> None:
    body = json.dumps({"models": [{"name": "qwen3:8b"}, {"name": "qwen3-vl:8b"}, {"size": 1}]}).encode()
    transport = route(lambda request: httpx.Response(200, content=body))
    assert native.installed("http://127.0.0.1:11434/v1", transport=transport) == ("qwen3:8b", "qwen3-vl:8b")


def test_a_server_that_does_not_answer_has_no_tags_rather_than_an_empty_list() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    assert native.installed("http://127.0.0.1:11434/v1", transport=route(handler)) is None
    assert native.installed("http://127.0.0.1:11434/v1", transport=route(lambda r: httpx.Response(500))) is None


# ---------------------------------------------------------------------- a GGUF server


def test_the_gguf_server_defaults_to_loopback_and_sends_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-never-be-sent")
    provider = gguf.LlamaCppProvider()
    assert provider.base_url == "http://127.0.0.1:8080/v1"
    assert provider.name == "llamacpp:local"
    assert "authorization" not in provider.headers()


def test_a_gguf_spec_may_leave_the_model_to_the_loaded_file() -> None:
    for spec in ("llamacpp", "llamacpp:", "llama.cpp:local"):
        provider = get_provider(spec)
        assert isinstance(provider, gguf.LlamaCppProvider), spec
    assert get_provider("llamacpp:").model == "local"
    assert get_provider("llama.cpp:qwen3-8b").model == "qwen3-8b"


def test_the_gguf_stream_is_the_chat_shape_the_server_serves(monkeypatch: pytest.MonkeyPatch) -> None:
    body = sse([{"choices": [{"delta": {"content": "a"}}]}, {"choices": [{"delta": {"content": "b"}}]}])
    provider = gguf.LlamaCppProvider("local")
    deltas, timing = collect(provider, route(lambda request: httpx.Response(200, content=body)), monkeypatch)
    assert deltas == ["a", "b"]
    assert timing.first_token_at is not None


def test_the_request_goes_to_the_servers_chat_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=sse([{"choices": [{"delta": {"content": "a"}}]}]))

    collect(gguf.LlamaCppProvider("local"), route(handler), monkeypatch)
    assert str(seen[0].url) == "http://127.0.0.1:8080/v1/chat/completions"


def test_the_loaded_gguf_is_named_from_props() -> None:
    body = json.dumps(
        {"default_generation_settings": {"model_path": "/models/qwen3-8b-q4_k_m.gguf"}, "n_ctx": 8192}
    ).encode()
    transport = route(lambda request: httpx.Response(200, content=body))
    loaded = gguf.loaded("http://127.0.0.1:8080/v1", transport=transport)
    assert loaded == gguf.Loaded(model_path="/models/qwen3-8b-q4_k_m.gguf", context=8192)
    assert loaded is not None
    assert "qwen3-8b-q4_k_m.gguf" in loaded.line()
    assert "8192 tokens of context" in loaded.line()


def test_props_that_say_nothing_useful_answer_none_rather_than_a_guess() -> None:
    empty = route(lambda request: httpx.Response(200, content=b'{"build_info": {}}'))
    assert gguf.loaded("http://127.0.0.1:8080/v1", transport=empty) == gguf.Loaded()
    not_an_object = route(lambda request: httpx.Response(200, content=b"[]"))
    assert gguf.loaded("http://127.0.0.1:8080/v1", transport=not_an_object) is None


def test_the_models_a_gguf_server_serves_are_read_not_started() -> None:
    body = json.dumps({"object": "list", "data": [{"id": "local"}, {"id": "qwen3-8b"}]}).encode()
    transport = route(lambda request: httpx.Response(200, content=body))
    assert gguf.served("http://127.0.0.1:8080/v1", transport=transport) == ("local", "qwen3-8b")

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    assert gguf.served("http://127.0.0.1:8080/v1", transport=route(refused)) is None
