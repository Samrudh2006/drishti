"""What a caller of the provider module can feel, pinned as it behaves today.

The module under test is named once, in ROOT. Every import in this file goes
through mod(), so DRISHTI_PROVIDERS_ROOT names whichever package is under test:
it is the only line a swap needs to change, and it only works while the package
keeps the module names and public names below.

The dataclasses (Frame, Message, ToolSpec) come from the vendored tree on
purpose: they are the vocabulary the module speaks, not part of it.

Nothing here is fixed or tidied. Where today's behaviour looks wrong, the test
records the wrong behaviour and the name or the comment says so, so that a fix
has to come with its own change to this file.
"""

from __future__ import annotations

import asyncio
import base64
import importlib
import json
import os
import sys
import types
from pathlib import Path
from typing import Any, Sequence

from drishti.platforms import local_platform

import httpx
import pytest

from drishti.engine.types import Frame, Message, ToolSpec
from tests.hosts import host_of

ROOT = os.environ.get("DRISHTI_PROVIDERS_ROOT", "drishti.engine.provider")

# Taken once, before any test replaces it: the openai modules build their own client.
REAL_CLIENT = httpx.AsyncClient

# File ownership is a POSIX idea; Windows answers it from the file's ACL instead.
POSIX = pytest.mark.skipif(sys.platform == "win32", reason="file ownership needs a POSIX uid")
WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")


def pkg() -> Any:
    """The provider package itself."""
    return importlib.import_module(ROOT)


def mod(name: str) -> Any:
    """One submodule of the provider package under test."""
    return importlib.import_module(f"{ROOT}.{name}")


MESSAGES = [Message("system", "You are Drishti."), Message("user", "click Save")]


def frames(width: int = 640, height: int = 400) -> list[Frame]:
    return [Frame(jpeg=b"\xff\xd8jpeg", width=width, height=height, t=0.0)]


def sse(objects: Sequence[Any], *, blank: bool = True) -> bytes:
    """SSE body: one `data:` line per object, with a blank line after each."""
    out: list[str] = []
    for obj in objects:
        out.append("data: " + (obj if isinstance(obj, str) else json.dumps(obj)))
        if blank:
            out.append("")
    return ("\n".join(out) + "\n").encode()


def event_stream(events: Sequence[dict], *, blank: bool = True) -> httpx.Response:
    return httpx.Response(200, content=sse(events, blank=blank), headers={"content-type": "text/event-stream"})


class Wire:
    """An httpx transport that answers from a script and keeps what it was sent.

    The last response repeats, so a provider that retries sees the same answer.
    """

    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses[min(len(self.requests) - 1, len(self.responses) - 1)]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    @property
    def body(self) -> dict:
        return json.loads(self.requests[-1].content)

    @property
    def headers(self) -> httpx.Headers:
        return self.requests[-1].headers

    @property
    def url(self) -> str:
        return str(self.requests[-1].url)


def faked(monkeypatch: pytest.MonkeyPatch, wire: Wire) -> None:
    """Point the package's pooled client at `wire`."""
    monkeypatch.setattr(mod("_http"), "client", lambda base_url="": httpx.AsyncClient(transport=wire.transport()))


def collect(provider: Any, *, images: Sequence[Frame] = (), tools: Sequence[ToolSpec] = (), **kwargs: Any) -> list[str]:
    """Every delta one stream yields."""

    async def run() -> list[str]:
        return [text async for text in provider.stream(MESSAGES, images=images, tools=tools, max_tokens=600, **kwargs)]

    return asyncio.run(run())


def refusal(provider: Any, *, images: Sequence[Frame] = (), **kwargs: Any) -> str:
    """The exact text of the error one stream raises."""
    base = mod("base")
    with pytest.raises(base.ProviderError) as caught:
        collect(provider, images=images, **kwargs)
    return str(caught.value)


# ------------------------------------------------------------------- the registry


def test_the_specs_a_caller_can_write_today() -> None:
    assert sorted(pkg().VENDORS) == [
        "anthropic",
        "chatgpt",
        "claude",
        "codex",
        "deepseek",
        "demo",
        "fake",
        "gemini",
        "gemini-computer-use",
        "gemini-live",
        "google",
        "groq",
        "llama-cpp",
        "llama.cpp",
        "llamacpp",
        "lmstudio",
        "ollama",
        "openai",
        "openai-compatible",
        "openai-realtime",
        "openai-responses",
        "openrouter",
        "realtime",
        "vercel",
        "vllm",
    ]


def test_every_alias_names_a_module_that_is_there() -> None:
    for alias, name in pkg().VENDORS.items():
        assert mod(name).__name__ == f"{ROOT}.{name}", alias


def test_a_groq_spec_builds_a_provider_rather_than_raising() -> None:
    """The config layer knows the groq vendor and the factory must too.

    `config.DEFAULT_KEY_ENVS` has `"groq": ["GROQ_API_KEY"]` and
    `config.DEFAULT_BASE_URLS` has its URL, but the factory had no groq entry, so
    asking for a groq model raised "unknown provider vendor 'groq'" at task start.
    The session turned that into an error event, the client read it as "Invalid
    event or busy session", and no model call was ever made - a configuration gap
    wearing the costume of a product failure.
    """
    provider = pkg().get_provider("groq:qwen/qwen3.8-27b")
    assert type(provider).__name__ == "OpenAICompatibleProvider"
    # It resolves, and it resolves to the compatible adapter with Groq's own URL
    # rather than to another vendor's.
    assert "groq" in pkg().VENDORS
    from drishti import config

    assert config.DEFAULT_BASE_URLS["groq"] == "https://api.groq.com/openai/v1"
    assert config.DEFAULT_KEY_ENVS["groq"] == ["GROQ_API_KEY"]


def test_groq_alone_resolves_to_the_model_we_have_called() -> None:
    """`groq:` with no model is the vision model, and only that one.

    qwen/qwen3.8-27b is the single Groq model this product has called for real.
    Speech to text and text to speech deliberately have no default: they were the
    design's picks and nobody has called them here, and Orpheus is where the Telugu
    gap lives. Naming them explicitly still resolves - a default is a promise, and
    only one of the three has evidence behind it.
    """
    provider = pkg().get_provider("groq")
    assert type(provider).__name__ == "OpenAICompatibleProvider"
    assert pkg().DEFAULT_MODELS == {"groq": "qwen/qwen3.8-27b"}
    # The models the design named still resolve when someone names them.
    for spec in ("groq:whisper-large-v3-turbo", "groq:canopylabs/orpheus-v1-english"):
        assert type(pkg().get_provider(spec)).__name__ == "OpenAICompatibleProvider"


def test_an_unknown_vendor_is_refused_with_the_known_list() -> None:
    with pytest.raises(ValueError) as caught:
        pkg().get_provider("nope:model")
    assert str(caught.value) == (
        "unknown provider vendor 'nope'; known: anthropic, chatgpt, claude, codex, deepseek, demo, fake, gemini, "
        "gemini-computer-use, gemini-live, google, groq, llama-cpp, llama.cpp, llamacpp, lmstudio, ollama, openai, "
        "openai-compatible, "
        "openai-realtime, openai-responses, openrouter, realtime, vercel, vllm"
    )


def test_a_spec_without_a_model_is_refused_except_where_a_default_exists() -> None:
    for vendor in ("gemini", "anthropic", "vercel", "openrouter"):
        with pytest.raises(ValueError) as caught:
            pkg().get_provider(vendor)
        assert str(caught.value) == f"provider spec {vendor!r} needs a model, e.g. {vendor}:<model>"
    for spec, name in (("fake", "FakeProvider"), ("chatgpt", "ChatGPTProvider"), ("codex", "ChatGPTProvider")):
        assert type(pkg().get_provider(spec)).__name__ == name


def test_a_spec_builds_the_adapter_its_alias_names() -> None:
    cases = {
        "claude:claude-x": "AnthropicProvider",
        "anthropic:claude-x": "AnthropicProvider",
        "gemini:gemini-4-flash": "GeminiProvider",
        "google:gemini-4-flash": "GeminiProvider",
        "gemini-live:gemini-4-live": "GeminiLiveProvider",
        "gemini-computer-use:gemini-4-neon": "GeminiComputerUseProvider",
        "openrouter:qwen/qwen2.5-vl-72b-instruct": "OpenRouterProvider",
        "deepseek:deepseek-flash": "DeepSeekProvider",
        "vercel:google/gemini-4-flash": "VercelProvider",
        "ollama:qwen3-vl:8b": "OllamaProvider",
        "llamacpp:local": "LlamaCppProvider",
        "openai:gpt-6": "OpenAIResponses",
        "openai-responses:gpt-6": "OpenAIResponses",
        "realtime:gpt-realtime": "OpenAIRealtime",
        "openai-realtime:gpt-realtime": "OpenAIRealtime",
        "fake:demo": "FakeProvider",
    }
    for spec, name in cases.items():
        assert type(pkg().get_provider(spec)).__name__ == name, spec


def test_the_model_after_the_first_colon_reaches_the_adapter_whole() -> None:
    provider = pkg().get_provider("ollama:qwen3-vl:8b")
    assert (provider.vendor, provider.model, provider.name) == ("ollama", "qwen3-vl:8b", "ollama:qwen3-vl:8b")


def test_instantiate_prefers_create_and_falls_back_to_a_provider_class() -> None:
    registry = pkg()
    seen: dict[str, Any] = {}

    module = types.ModuleType("pretend")
    module.create = lambda rest, config, **extra: seen.update(rest=rest, config=config, extra=extra) or "made"
    assert registry.instantiate(module, "Provider", "m1", "cfg") == "made"
    assert seen == {"rest": "m1", "config": "cfg", "extra": {}}

    module2 = types.ModuleType("pretend2")

    class ThingProvider:
        def __init__(self, model: str | None = None, config: Any = None) -> None:
            self.model, self.config = model, config

    ThingProvider.__module__ = "pretend2"
    module2.ThingProvider = ThingProvider
    built = registry.instantiate(module2, "Provider", "m2", "cfg")
    assert isinstance(built, ThingProvider)
    assert (built.model, built.config) == ("m2", "cfg")

    with pytest.raises(ValueError) as caught:
        registry.instantiate(types.ModuleType("empty"), "Provider", "m", "cfg")
    assert str(caught.value) == "empty has no create() or *Provider class"


def test_a_vendor_whose_module_is_missing_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = pkg()
    real = registry.importlib.import_module

    def fake(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.endswith(".vercel"):
            raise ModuleNotFoundError("No module named 'httpx_sse'", name="httpx_sse")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(registry.importlib, "import_module", fake)
    with pytest.raises(ValueError) as caught:
        registry.get_provider("vercel:google/gemini-4-flash")
    assert str(caught.value) == "provider 'vercel' is not available in this build (httpx_sse)"


# --------------------------------------------------------------- the scripted one


def test_the_scripted_provider_cuts_the_script_into_chunks() -> None:
    fake = mod("fake")
    provider = fake.FakeProvider("demo", script="abcdefghij", chunk=4)
    assert collect(provider) == ["abcd", "efgh", "ij"]
    assert provider.name == "demo:scripted"
    assert provider.calls == [{"messages": MESSAGES, "images": 0}]
    timing = provider.timing
    assert timing.headers_at is not None and timing.first_token_at is not None and timing.done_at is not None
    assert fake.FakeProvider("m", script="0123456789ab").chunk == 7


def test_one_script_per_call_and_the_last_one_repeats() -> None:
    fake = mod("fake")
    provider = fake.FakeProvider("m", script=["one", "two"])
    assert collect(provider) == ["one"]
    assert collect(provider) == ["two"]
    assert collect(provider) == ["two"]


def test_the_scripted_provider_without_a_script_says_what_it_is() -> None:
    fake = mod("fake")
    provider = fake.FakeProvider("")
    assert provider.name == "fake:scripted"
    assert "".join(collect(provider)) == fake.DEFAULT_SCRIPT


def test_the_demo_aims_at_the_middle_of_the_last_screenshot(monkeypatch: pytest.MonkeyPatch) -> None:
    """`fake:demo` through create(), not FakeProvider("demo"): only create() picks
    the demo script out of SCRIPTS."""
    fake = mod("fake")
    monkeypatch.delenv("DRISHTI_FAKE_SCRIPT_FILE", raising=False)
    demo = fake.create("demo", None)
    small = "".join(collect(demo, images=[Frame(jpeg=b"x", width=400, height=300, t=0.0)]))
    assert "move 200 150" in small and "click 200 150" in small
    # 640 360 fits inside this one, so the original demo target survives.
    fits = "".join(collect(fake.create("demo", None), images=frames(800, 600)))
    assert "move 640 360" in fits
    # A provider built by hand with the model name "demo" gets the plain default.
    by_hand = "".join(collect(fake.FakeProvider("demo"), images=frames(800, 600)))
    assert by_hand == fake.DEFAULT_SCRIPT
    # The dry run is watched by a person: this is the text they read on screen.
    assert fake.DEMO_SCRIPT == (
        'say "This is a dry run. I plan every click and key, and post nothing."\n'
        "move 640 360\n"
        "click 640 360\n"
        'type "hello from Drishti"\n'
        'done "dry run finished, nothing was sent to your apps"\n'
    )


def test_the_script_file_is_read_once_per_provider(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = mod("fake")
    script = tmp_path / "script.txt"
    script.write_text("first reply\n---\nsecond reply", encoding="utf-8")
    monkeypatch.setenv("DRISHTI_FAKE_SCRIPT_FILE", str(script))
    monkeypatch.setenv("DRISHTI_FAKE_TTFT_MS", "250")
    monkeypatch.setenv("DRISHTI_FAKE_CHUNK_MS", "40")
    provider = fake.create("m", None)
    assert provider.scripts == ["first reply\n", "second reply\n"]
    assert (provider.first_token_s, provider.delay_s) == (0.25, 0.04)


def test_a_script_file_that_cannot_be_read_is_refused_by_name(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = mod("fake")
    monkeypatch.setenv("DRISHTI_FAKE_SCRIPT_FILE", str(tmp_path / "missing.txt"))
    with pytest.raises(ValueError) as caught:
        fake.create("m", None)
    assert str(caught.value).startswith("DRISHTI_FAKE_SCRIPT_FILE: cannot read ")
    assert str(tmp_path / "missing.txt") in str(caught.value)

    binary = tmp_path / "binary.txt"
    binary.write_bytes(b"\xff\xfe\x00binary")
    monkeypatch.setenv("DRISHTI_FAKE_SCRIPT_FILE", str(binary))
    with pytest.raises(ValueError) as caught:
        fake.create("m", None)
    assert str(caught.value) == f"DRISHTI_FAKE_SCRIPT_FILE: {binary} is not UTF-8 text"


# ---------------------------------------------------------------------- the contract


def test_a_provider_error_scrubs_a_configured_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secretvalue123456")
    error = mod("base").ProviderError("bad key sk-ant-secretvalue123456")
    assert "secretvalue" not in str(error)
    assert "[redacted]" in str(error)


def test_the_timing_marks_keep_the_first_of_each() -> None:
    timing = mod("base").StreamTiming()
    assert (timing.headers_at, timing.first_token_at, timing.done_at) == (None, None, None)
    assert (timing.input_tokens, timing.output_tokens) == (None, None)
    timing.mark_headers()
    first = timing.headers_at
    timing.mark_headers()
    assert timing.headers_at == first
    timing.mark_token()
    first = timing.first_token_at
    timing.mark_token()
    assert timing.first_token_at == first
    timing.mark_done()
    assert timing.done_at is not None


def test_the_contract_types_are_the_shared_ones() -> None:
    import drishti.engine.types as shared

    base = mod("base")
    assert (base.Frame, base.Message, base.ToolSpec) == (shared.Frame, shared.Message, shared.ToolSpec)


# ------------------------------------------------------------------------ the wire


def test_every_request_carries_our_name_and_version() -> None:
    import drishti

    http = mod("_http")
    assert http.USER_AGENT == f"drishti/{drishti.__version__}"

    async def run() -> httpx.Headers:
        return http.client("https://api.example.com/v1").headers

    assert asyncio.run(run())["user-agent"] == f"drishti/{drishti.__version__}"


def test_the_timeouts_a_slow_model_gets() -> None:
    timeout = mod("_http").DEFAULT_TIMEOUT
    assert (timeout.connect, timeout.read, timeout.write, timeout.pool) == (10.0, 60.0, 30.0, 10.0)


def test_one_client_per_base_url_and_event_loop() -> None:
    http = mod("_http")

    async def once() -> httpx.AsyncClient:
        return http.client("https://api.example.com/v1")

    assert asyncio.run(once()) is not asyncio.run(once())

    async def twice() -> tuple[httpx.AsyncClient, httpx.AsyncClient, httpx.AsyncClient]:
        return (
            http.client("https://api.example.com/v1"),
            http.client("https://api.example.com/v1"),
            http.client("https://other.example.com/v1"),
        )

    same, again, other = asyncio.run(twice())
    assert same is again
    assert same is not other


def test_a_local_model_does_not_need_no_proxy() -> None:
    http = mod("_http")

    async def run() -> tuple[httpx.AsyncClient, httpx.AsyncClient]:
        return http.client("http://127.0.0.1:11434/v1"), http.client("https://api.example.com/v1")

    local, remote = asyncio.run(run())
    assert (local.trust_env, remote.trust_env) == (False, True)


def test_closing_drops_this_loops_clients_only() -> None:
    http = mod("_http")

    async def run() -> bool:
        client = http.client("https://close.example.com/v1")
        await http.aclose_all()
        return client.is_closed

    assert asyncio.run(run()) is True


def test_an_error_body_is_reduced_to_its_message_and_code() -> None:
    safe = mod("_http")._safe_error_text
    assert safe(b'{"error": {"message": "Incorrect API key provided", "code": "invalid_api_key"}}') == (
        "Incorrect API key provided (invalid_api_key)"
    )
    assert safe(b'{"error": {"message": "x", "type": "t"}}') == "x"
    assert safe(b'{"error": {"type": "overloaded"}}') == "overloaded"
    assert safe(b'{"error": [{"error": {"message": "inner", "code": "c1"}}]}') == "inner (c1)"
    assert safe(b'{"error": "flat string"}') == "flat string"
    assert safe(b"not json at all") == "not json at all"
    assert safe(json.dumps({"error": {"message": "a" * 900}}).encode()) == "a" * 400


def test_an_error_body_loses_the_key_before_it_is_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secretvalue123456")
    safe = mod("_http")._safe_error_text
    text = safe(b'{"error": {"message": "key sk-ant-secretvalue123456 rejected"}}')
    assert "secretvalue" not in text
    assert "rejected" in text


def test_an_http_error_names_the_host_and_never_the_path(monkeypatch: pytest.MonkeyPatch) -> None:
    http = mod("_http")
    wire = Wire(httpx.Response(401, content=b'{"error": {"message": "bad key", "code": "invalid_api_key"}}'))
    faked(monkeypatch, wire)

    async def run() -> list[dict]:
        return [event async for event in http.sse_json("https://api.example.com/v1/messages", headers={}, payload={})]

    with pytest.raises(mod("base").ProviderError) as caught:
        asyncio.run(run())
    assert str(caught.value) == "HTTP 401 from api.example.com: bad key (invalid_api_key)"
    assert "/v1/messages" not in str(caught.value)


def test_the_stream_reader_marks_event_boundaries_and_stops_at_done(monkeypatch: pytest.MonkeyPatch) -> None:
    http = mod("_http")
    body = b'data: {"n": 1}\n\ndata: {"n": 2}\n\ndata: [DONE]\n\ndata: {"n": 3}\n\n'
    faked(monkeypatch, Wire(httpx.Response(200, content=body)))

    async def run() -> list[dict]:
        return [event async for event in http.sse_json("https://api.example.com/v1", headers={}, payload={})]

    assert asyncio.run(run()) == [{"n": 1}, {"n": 2}]


def test_the_stream_reader_joins_an_event_that_spans_several_data_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    http = mod("_http")
    faked(monkeypatch, Wire(httpx.Response(200, content=b'data: {"n":\ndata: 1}\n\n')))

    async def run() -> list[dict]:
        return [event async for event in http.sse_json("https://api.example.com/v1", headers={}, payload={})]

    assert asyncio.run(run()) == [{"n": 1}]


def test_the_stream_reader_takes_one_object_per_line_when_the_server_omits_blank_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http = mod("_http")
    body = b'data: {"n": 1}\ndata: {"n": 2}\ndata: {"n": 3}\n'
    faked(monkeypatch, Wire(httpx.Response(200, content=body)))

    async def run() -> list[dict]:
        return [event async for event in http.sse_json("https://api.example.com/v1", headers={}, payload={})]

    assert asyncio.run(run()) == [{"n": 1}, {"n": 2}, {"n": 3}]


def test_the_stream_reader_skips_a_line_that_is_not_json(monkeypatch: pytest.MonkeyPatch) -> None:
    http = mod("_http")
    body = b'data: {"n": 1}\n\ndata: not json\n\ndata: {"n": 2}\n\n'
    faked(monkeypatch, Wire(httpx.Response(200, content=body)))

    async def run() -> list[dict]:
        return [event async for event in http.sse_json("https://api.example.com/v1", headers={}, payload={})]

    assert asyncio.run(run()) == [{"n": 1}, {"n": 2}]


def test_the_stream_reader_posts_the_payload_it_was_given(monkeypatch: pytest.MonkeyPatch) -> None:
    http = mod("_http")
    wire = Wire(httpx.Response(200, content=b""))
    faked(monkeypatch, wire)

    async def run() -> list[dict]:
        return [
            event
            async for event in http.sse_json(
                "https://api.example.com/v1/messages", headers={"x-api-key": "k"}, payload={"a": 1}
            )
        ]

    assert asyncio.run(run()) == []
    assert (wire.url, wire.headers["x-api-key"], wire.body) == ("https://api.example.com/v1/messages", "k", {"a": 1})


def test_one_shot_post_returns_the_body_or_the_same_error(monkeypatch: pytest.MonkeyPatch) -> None:
    http = mod("_http")
    wire = Wire(httpx.Response(200, json={"ok": True}), httpx.Response(400, content=b'{"error": "bad request"}'))
    faked(monkeypatch, wire)

    async def ok() -> dict:
        return await http.post_json("https://api.example.com/v1/x", headers={}, payload={})

    assert asyncio.run(ok()) == {"ok": True}

    async def bad() -> dict:
        return await http.post_json("https://api.example.com/v1/x", headers={}, payload={})

    # A 400 is the request's fault, so it is reported as it came back, with no retry.
    with pytest.raises(mod("base").ProviderError) as caught:
        asyncio.run(bad())
    assert str(caught.value) == "HTTP 400 from api.example.com: bad request"
    assert len(wire.requests) == 2


# ------------------------------------------------------------------------- anthropic


def test_anthropic_sends_the_system_prompt_apart_and_images_before_the_text() -> None:
    anthropic = mod("anthropic")
    frame = frames()[0]
    payload = anthropic.build_payload("claude-x", MESSAGES, [frame], 600)
    assert payload == {
        "model": "claude-x",
        "max_tokens": 600,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/jpeg",
                            "data": base64.b64encode(frame.jpeg).decode("ascii"),
                        },
                    },
                    {"type": "text", "text": "click Save"},
                ],
            }
        ],
        "stream": True,
        "system": "You are Drishti.",
    }


def test_anthropic_adds_a_user_turn_when_the_images_have_nowhere_to_go() -> None:
    anthropic = mod("anthropic")
    payload = anthropic.build_payload("claude-x", [*MESSAGES, Message("assistant", "ok")], frames(), 600)
    assert [m["role"] for m in payload["messages"]] == ["user", "assistant", "user"]
    assert payload["messages"][-1]["content"][0]["type"] == "image"


def test_anthropic_streams_text_deltas_and_the_token_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    anthropic = mod("anthropic")
    wire = Wire(
        event_stream(
            [
                {"type": "message_start", "message": {"usage": {"input_tokens": 812}}},
                {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hmm"}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "click "}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Save\n"}},
                {"type": "message_delta", "usage": {"output_tokens": 9}},
                {"type": "message_stop"},
            ]
        )
    )
    faked(monkeypatch, wire)
    provider = anthropic.AnthropicProvider("claude-x", "k", "https://api.anthropic.com/v1")
    assert collect(provider, images=frames()) == ["click ", "Save\n"]
    assert (provider.timing.input_tokens, provider.timing.output_tokens) == (812, 9)
    assert provider.timing.done_at is not None
    assert wire.url == "https://api.anthropic.com/v1/messages"
    assert wire.headers["x-api-key"] == "k"
    assert wire.headers["anthropic-version"] == "2023-06-01"
    assert provider.name == "anthropic:claude-x"


def test_anthropic_refusals_are_whole_sentences(monkeypatch: pytest.MonkeyPatch) -> None:
    anthropic = mod("anthropic")
    faked(monkeypatch, Wire(event_stream([])))
    assert refusal(anthropic.AnthropicProvider("c", None, "https://api.anthropic.com/v1")) == (
        "no Anthropic API key (set ANTHROPIC_API_KEY)"
    )

    faked(monkeypatch, Wire(event_stream([{"type": "message_start", "message": {}}])))
    assert refusal(anthropic.AnthropicProvider("c", "k", "https://api.anthropic.com/v1")) == (
        "Anthropic stream ended before message_stop"
    )

    faked(monkeypatch, Wire(event_stream([{"type": "content_block_delta", "delta": "text"}])))
    assert refusal(anthropic.AnthropicProvider("c", "k", "https://api.anthropic.com/v1")) == (
        "Anthropic sent an invalid content block delta"
    )

    faked(monkeypatch, Wire(event_stream([{"type": "error", "error": {"type": "overloaded_error"}}])))
    assert refusal(anthropic.AnthropicProvider("c", "k", "https://api.anthropic.com/v1")) == (
        "Anthropic error: overloaded_error"
    )


def test_anthropic_takes_tools_and_sends_none_of_them(monkeypatch: pytest.MonkeyPatch) -> None:
    anthropic = mod("anthropic")
    wire = Wire(event_stream([{"type": "message_stop"}]))
    faked(monkeypatch, wire)
    provider = anthropic.AnthropicProvider("c", "k", "https://api.anthropic.com/v1")
    assert collect(provider, tools=[ToolSpec("click", "click", {"type": "object", "properties": {}})]) == []
    assert "tools" not in wire.body


# --------------------------------------------------------------------------- gemini


@pytest.mark.parametrize(
    ("model", "thinking"),
    [
        ("gemini-2.5-flash", {"thinkingBudget": 0}),
        ("gemini-3-flash", {"thinkingLevel": "minimal"}),
        ("gemini-3.1-flash-lite", {"thinkingLevel": "minimal"}),
        ("gemini-3.8-flash", {"thinkingLevel": "low"}),
        ("gemini-4-flash", {"thinkingLevel": "low"}),
        ("gemini-10-flash", {"thinkingLevel": "low"}),
        ("gemini-4-live", None),
        ("gemini-4-image", None),
        ("gemini-4-tts", None),
        ("gemini-2.5-pro", None),
        ("gemini-pro", None),
        ("gpt-6", None),
    ],
)
def test_the_thinking_setting_a_gemini_model_gets(model: str, thinking: dict | None) -> None:
    assert mod("gemini").default_thinking(model) == thinking


def test_gemini_sends_the_system_prompt_apart_and_images_first() -> None:
    gemini = mod("gemini")
    frame = frames()[0]
    payload = gemini.build_payload(MESSAGES, [frame], 600, {"thinkingLevel": "minimal"})
    assert payload == {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(frame.jpeg).decode("ascii")}},
                    {"text": "click Save"},
                ],
            }
        ],
        "generationConfig": {
            "maxOutputTokens": 600,
            "temperature": 0.2,
            "thinkingConfig": {"thinkingLevel": "minimal"},
        },
        "systemInstruction": {"parts": [{"text": "You are Drishti."}]},
    }


def test_gemini_streams_its_text_and_skips_the_thoughts(monkeypatch: pytest.MonkeyPatch) -> None:
    gemini = mod("gemini")
    wire = Wire(
        event_stream(
            [
                {"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}]}}]},
                {"candidates": [{"content": {"parts": [{"text": "click "}]}}]},
                {
                    "candidates": [{"content": {"parts": [{"text": "Save\n"}]}}],
                    "usageMetadata": {"promptTokenCount": 900, "candidatesTokenCount": 6},
                },
            ]
        )
    )
    faked(monkeypatch, wire)
    provider = gemini.GeminiProvider("models/gemini-2.5-flash", "k", "https://generativelanguage.googleapis.com/v1beta")
    assert collect(provider) == ["click ", "Save\n"]
    assert (provider.timing.input_tokens, provider.timing.output_tokens) == (900, 6)
    assert provider.name == "gemini:gemini-2.5-flash"
    assert wire.url == (
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:streamGenerateContent?alt=sse"
    )
    assert wire.headers["x-goog-api-key"] == "k"
    assert provider.coordinate_space == "norm1000"


def test_gemini_retries_a_bad_request_once_without_the_thinking_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    gemini = mod("gemini")
    wire = Wire(
        httpx.Response(400, content=b'{"error": {"message": "thinkingConfig not supported"}}'),
        event_stream([{"candidates": [{"content": {"parts": [{"text": "ok\n"}]}}]}]),
    )
    faked(monkeypatch, wire)
    provider = gemini.GeminiProvider("gemini-3-flash", "k", "https://generativelanguage.googleapis.com/v1beta")
    assert collect(provider) == ["ok\n"]
    assert len(wire.requests) == 2
    assert "thinkingConfig" in json.loads(wire.requests[0].content)["generationConfig"]
    assert "thinkingConfig" not in json.loads(wire.requests[1].content)["generationConfig"]
    assert provider.thinking is None


def test_gemini_does_not_retry_once_it_has_said_anything(monkeypatch: pytest.MonkeyPatch) -> None:
    gemini = mod("gemini")
    body = sse([{"candidates": [{"content": {"parts": [{"text": "click"}]}}]}]) + sse(
        [{"error": {"status": "HTTP 400 from somewhere"}}]
    )
    wire = Wire(httpx.Response(200, content=body))
    faked(monkeypatch, wire)
    provider = gemini.GeminiProvider("gemini-3-flash", "k", "https://generativelanguage.googleapis.com/v1beta")
    # Only a status prefix from the HTTP layer triggers the retry; an SSE error
    # that happens to read like one does not, and the "Gemini error: " prefix is
    # what the caller sees.
    assert refusal(provider) == "Gemini error: HTTP 400 from somewhere"
    assert len(wire.requests) == 1


def test_gemini_refusals_are_whole_sentences(monkeypatch: pytest.MonkeyPatch) -> None:
    gemini = mod("gemini")
    faked(monkeypatch, Wire(event_stream([])))
    assert refusal(
        gemini.GeminiProvider("gemini-3-flash", None, "https://generativelanguage.googleapis.com/v1beta")
    ) == ("no Gemini API key (set GEMINI_API_KEY)")

    faked(monkeypatch, Wire(event_stream([{"error": {"status": "INVALID_ARGUMENT", "message": "bad model"}}])))
    assert refusal(gemini.GeminiProvider("gemini-3-flash", "k", "https://x/v1beta")) == (
        "Gemini error: INVALID_ARGUMENT: bad model"
    )

    faked(monkeypatch, Wire(event_stream([{"error": {"status": "UNAVAILABLE"}}])))
    assert refusal(gemini.GeminiProvider("gemini-3-flash", "k", "https://x/v1beta")) == "Gemini error: UNAVAILABLE"


# --------------------------------------------------------------- gemini computer use


def test_computer_use_quotes_arguments_the_grammar_can_read() -> None:
    cu = mod("gemini_computer_use")
    assert cu.quote_arg('say "hi"') == '"say \\"hi\\""'
    assert cu.quote_arg("a\\b") == '"a\\\\b"'
    assert cu.quote_arg("a\r\nb\rc") == '"a\\nb\\nc"'
    assert cu.quote_arg("a\tb") == '"a\\tb"'
    assert cu.format_say("  two   words \n") == 'say "two words"'
    assert cu.format_say("   ") == 'say "action noted"'


@pytest.mark.parametrize(
    ("value", "size", "pixels"),
    [
        (0, 1280, 0),
        (500, 1280, 640),
        (999, 1280, 1279),
        (999, 800, 799),
        (1500, 1280, 1279),
        (-5, 1280, 0),
        (500, 640, 320),
        (250, 800, 200),
    ],
)
def test_computer_use_maps_the_zero_to_999_grid_onto_pixels(value: int, size: int, pixels: int) -> None:
    """Both ends of the grid are on the screen: 0 is the first pixel and 999 the
    last, so a target in the far column or row can be hit."""
    assert mod("gemini_computer_use").denormalize_coord(value, size) == pixels


def test_computer_use_refuses_a_coordinate_it_cannot_use() -> None:
    cu = mod("gemini_computer_use")
    for value in (True, float("nan"), float("inf"), "12", None):
        with pytest.raises(ValueError):
            cu.denormalize_coord(value, 1280)  # type: ignore[arg-type]
    with pytest.raises(ValueError) as caught:
        cu.denormalize_coord(1, 0)
    assert str(caught.value) == "screenshot dimension must be positive, got 0"


def test_a_scroll_of_zero_is_a_scroll_of_nothing() -> None:
    cu = mod("gemini_computer_use")
    assert cu.denormalize_magnitude(0, 800) == 0
    assert cu.denormalize_magnitude(1, 800) == 1
    assert cu.denormalize_magnitude(1000, 800) == 800
    assert cu.denormalize_magnitude(-500, 800) == 400
    assert cu.denormalize_magnitude(2000, 800) == 800
    with pytest.raises(ValueError) as caught:
        cu.denormalize_magnitude(10, 0)
    assert str(caught.value) == "axis dimension must be positive, got 0"


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        (" ", "space"),
        ("Delete", "forwarddelete"),
        ("control_l", "control"),
        ("ctrl_r", "rightcontrol"),
        ("Arrow_Left", "left"),
        ("super_l", "cmd"),
        ("kp_enter", "return"),
        ("prior", "pageup"),
        ("bracketleft", "["),
        ("audio_mute", "mute"),
        ("return", "return"),
        ("", None),
        ("not-a-key", None),
    ],
)
def test_computer_use_key_names_become_our_grammar_keys(raw: str, key: str | None) -> None:
    assert mod("gemini_computer_use").normalize_gemini_key(raw) == key


def test_computer_use_key_names_of_the_wrong_type_are_refused() -> None:
    cu = mod("gemini_computer_use")
    assert cu.normalize_gemini_key(None) is None  # type: ignore[arg-type]
    assert cu.normalize_gemini_key(7) is None  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("name", "args", "lines"),
    [
        ("click", {"x": 500, "y": 500}, ["click 640 400"]),
        ("click_at", {"x": 0, "y": 0}, ["click 0 0"]),
        ("double_click", {"x": 250, "y": 250}, ["double 320 200"]),
        ("triple_click", {"x": 250, "y": 250}, ["click 320 200 left x3"]),
        ("right_click", {"x": 250, "y": 250}, ["click 320 200 right"]),
        ("middle_click", {"x": 250, "y": 250}, ["click 320 200 middle"]),
        ("move", {"x": 250, "y": 250}, ["move 320 200"]),
        ("hover_at", {"x": 250, "y": 250}, ["move 320 200"]),
        ("drag_and_drop", {"start_x": 0, "start_y": 0, "end_x": 999, "end_y": 999}, ["drag 0 0 1279 799"]),
        ("drag_and_drop", {"x": 0, "y": 0, "destination_x": 500, "destination_y": 500}, ["drag 0 0 640 400"]),
        ("scroll", {"x": 500, "y": 500, "direction": "down", "magnitude": 500}, ["scroll 640 400 0 400"]),
        ("scroll", {"x": 500, "y": 500, "direction": "up", "magnitude": 500}, ["scroll 640 400 0 -400"]),
        ("scroll", {"x": 500, "y": 500, "direction": "right", "magnitude": 500}, ["scroll 640 400 640 0"]),
        ("scroll", {"x": 500, "y": 500, "direction": "left", "magnitude": 500}, ["scroll 640 400 -640 0"]),
        ("scroll_document", {"direction": "down"}, ["scroll 640 400 0 240"]),
        ("press_key", {"key": "Return"}, ["press return"]),
        ("hotkey", {"keys": ["ctrl", "t"]}, ["press control+t"]),
        ("hotkey", {"keys": "ctrl+t"}, ["press control+t"]),
        ("key_down", {"key": "shift"}, ["hold shift"]),
        ("key_up", {"key": "shift"}, ["release shift"]),
        ("wait", {"seconds": 2}, ["wait 2000"]),
        ("wait", {"seconds": 60}, ["wait 10000"]),
        ("wait_5_seconds", {}, ["wait 5000"]),
        ("mouse_down", {"x": 250, "y": 250}, ["move 320 200", "hold mouse left"]),
        ("mouse_up", {}, ["release mouse"]),
        ("mouse_up", {"button": "weird"}, ["release mouse"]),
    ],
)
def test_computer_use_turns_an_action_into_command_lines(name: str, args: dict, lines: list[str]) -> None:
    assert mod("gemini_computer_use").action_to_lines(name, args, width=1280, height=800) == lines


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("click", {"y": 500}),
        ("click", {"x": "left", "y": 500}),
        ("drag_and_drop", {"x": 1, "y": 2}),
        ("press_key", {"key": "not-a-key"}),
        ("hotkey", {"keys": []}),
        ("hotkey", {"keys": ["ctrl", "not-a-key"]}),
        ("key_down", {}),
        ("key_up", {"key": 5}),
        ("wait", {"seconds": "soon"}),
        ("scroll", {"x": 500, "y": 500, "direction": "sideways"}),
        ("type", {}),
        ("long_press", {"x": 500, "y": 500}),
        ("navigate", {"url": "https://example.com"}),
        ("open_app", {"app_name": "Safari"}),
        ("teleport", {}),
    ],
)
def test_computer_use_never_drops_an_action_it_cannot_map(name: str, args: dict) -> None:
    """Anything unmapped becomes one `say` line, never silence."""
    cu = mod("gemini_computer_use")
    lines = cu.action_to_lines(name, args, width=1280, height=800)
    assert len(lines) == 1
    assert lines[0].startswith('say "')
    assert "Unsupported Gemini action" in lines[0]


def test_computer_use_text_carries_its_click_and_its_keys() -> None:
    cu = mod("gemini_computer_use")
    lines = cu.action_to_lines(
        "type_text_at",
        {"x": 500, "y": 500, "text": "hello", "clear_before_typing": True, "press_enter": True},
        width=1280,
        height=800,
    )
    assert lines == [
        "click 640 400",
        "press cmd+a" if local_platform() == "macos" else "press ctrl+a",
        "press delete",
        'type "hello"',
        "press return",
    ]
    long_text = "x" * 4500
    typed = cu.action_to_lines("type", {"text": long_text}, width=1280, height=800)
    assert [len(line) for line in typed] == [
        len('type "') + 2000 + 1,
        len('type "') + 2000 + 1,
        len('type "') + 500 + 1,
    ]


def test_computer_use_obeys_the_models_own_safety_verdict() -> None:
    cu = mod("gemini_computer_use")
    blocked = {"x": 500, "y": 500, "safety_decision": {"decision": "blocked", "explanation": "bank transfer"}}
    assert cu.action_to_lines("click", blocked, width=1280, height=800) == ['say "Blocked action click: bank transfer"']
    confirm = {"x": 500, "y": 500, "safety_decision": {"decision": "require_confirmation"}}
    assert cu.action_to_lines("click", confirm, width=1280, height=800) == ['say "Confirmation required for click"']
    assert cu.action_to_lines("click", confirm, width=1280, height=800, require_confirmation_blocks=False) == [
        "click 640 400"
    ]


@pytest.mark.parametrize("name", ["click", "triple_click", "scroll", "type", "press_key", "hotkey", "wait", "hold"])
def test_computer_use_lines_parse_in_our_grammar(name: str) -> None:
    from drishti.engine.commands import parse_line

    cu = mod("gemini_computer_use")
    cases = {
        "click": ("click", {"x": 500, "y": 500}),
        "triple_click": ("triple_click", {"x": 500, "y": 500}),
        "scroll": ("scroll", {"x": 500, "y": 500, "direction": "down", "magnitude": 100}),
        "type": ("type", {"text": "hello"}),
        "press_key": ("press_key", {"key": "return"}),
        "hotkey": ("hotkey", {"keys": ["ctrl", "t"]}),
        "wait": ("wait", {"seconds": 1}),
        "hold": ("mouse_down", {}),
    }
    action, args = cases[name]
    for line in cu.action_to_lines(action, args, width=1280, height=800):
        assert parse_line(line, width=1280, height=800) is not None, line


def test_computer_use_asks_for_the_tool_and_the_environment() -> None:
    cu = mod("gemini_computer_use")
    payload = cu.build_payload(
        MESSAGES,
        frames(),
        tools=[ToolSpec("open_url", "open a page", {"type": "object", "properties": {"url": {"type": "string"}}})],
        max_tokens=600,
        environment="ENVIRONMENT_BROWSER",
        excluded_predefined_functions=["drag_and_drop"],
        enable_prompt_injection_detection=True,
        thinking_level="low",
    )
    assert payload["tools"][0] == {
        "computerUse": {
            "environment": "ENVIRONMENT_BROWSER",
            "excludedPredefinedFunctions": ["drag_and_drop"],
            "enablePromptInjectionDetection": True,
        }
    }
    assert payload["tools"][1]["functionDeclarations"][0]["name"] == "open_url"
    assert payload["generationConfig"] == {"maxOutputTokens": 600, "thinkingConfig": {"thinkingLevel": "low"}}
    assert payload["systemInstruction"] == {"parts": [{"text": "You are Drishti."}]}
    assert payload["contents"][0]["parts"][0]["inlineData"]["mimeType"] == "image/jpeg"


def test_computer_use_with_no_turns_still_asks_something() -> None:
    cu = mod("gemini_computer_use")
    payload = cu.build_payload([Message("system", "s")], [], max_tokens=600)
    assert payload["contents"] == [
        {"role": "user", "parts": [{"text": "Inspect the screen and choose the next action."}]}
    ]
    assert payload["tools"] == [{"computerUse": {"environment": "ENVIRONMENT_DESKTOP"}}]
    assert "systemInstruction" in payload


def test_computer_use_streams_a_function_call_as_command_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    cu = mod("gemini_computer_use")
    wire = Wire(
        event_stream(
            [
                {
                    "candidates": [
                        {"content": {"parts": [{"functionCall": {"name": "click", "args": {"x": 500, "y": 500}}}]}}
                    ]
                },
                {
                    "candidates": [{"content": {"parts": [{"text": "Looking at the screen."}]}}],
                    "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 3},
                },
            ]
        )
    )
    faked(monkeypatch, wire)
    provider = cu.GeminiComputerUseProvider("gemini-4-neon", "k", "https://x/v1beta")
    assert collect(provider, images=frames(1280, 800)) == ["click 640 400\n", 'say "Looking at the screen."\n']
    assert (provider.timing.input_tokens, provider.timing.output_tokens) == (12, 3)
    assert provider.coordinate_space == "pixels"
    assert provider.name == "gemini-computer-use:gemini-4-neon"
    assert provider.thinking_level == "low"  # the model's auto setting, untouched by a stream


def test_computer_use_streams_prose_only_at_a_line_break(monkeypatch: pytest.MonkeyPatch) -> None:
    cu = mod("gemini_computer_use")
    wire = Wire(
        event_stream(
            [
                {"candidates": [{"content": {"parts": [{"text": "one"}]}}]},
                {"candidates": [{"content": {"parts": [{"text": " two\nthree"}]}}]},
            ]
        )
    )
    faked(monkeypatch, wire)
    provider = cu.GeminiComputerUseProvider("gemini-4-neon", "k", "https://x/v1beta")
    # Prose is buffered until the turn ends, then collapsed to one say line:
    # the line break inside a part does not flush it.
    assert collect(provider, images=frames(1280, 800)) == ['say "one two three"\n']


def test_computer_use_refusals_are_whole_sentences(monkeypatch: pytest.MonkeyPatch) -> None:
    cu = mod("gemini_computer_use")
    faked(monkeypatch, Wire(event_stream([])))
    assert refusal(cu.GeminiComputerUseProvider("gemini-4-neon", None, "https://x/v1beta")) == (
        "no Gemini API key (set GEMINI_API_KEY)"
    )
    faked(monkeypatch, Wire(event_stream([{"error": {"status": "PERMISSION_DENIED"}}])))
    assert refusal(cu.GeminiComputerUseProvider("gemini-4-neon", "k", "https://x/v1beta")) == (
        "Gemini Computer Use error: PERMISSION_DENIED"
    )


def test_computer_use_retries_a_bad_request_once_without_thinking(monkeypatch: pytest.MonkeyPatch) -> None:
    cu = mod("gemini_computer_use")
    wire = Wire(
        httpx.Response(400, content=b'{"error": {"message": "bad thinking"}}'),
        event_stream(
            [{"candidates": [{"content": {"parts": [{"functionCall": {"name": "click", "args": {"x": 0, "y": 0}}}]}}]}]
        ),
    )
    faked(monkeypatch, wire)
    provider = cu.GeminiComputerUseProvider("gemini-4-neon", "k", "https://x/v1beta", thinking_level="low")
    assert collect(provider, images=frames(1280, 800)) == ["click 0 0\n"]
    assert len(wire.requests) == 2
    assert "thinkingConfig" not in json.loads(wire.requests[1].content)["generationConfig"]
    assert provider.thinking_level is None


# --------------------------------------------------------------------- gemini live


class FakeWS:
    """A socket that answers from a script and keeps what was sent."""

    def __init__(self, incoming: Sequence[Any]) -> None:
        self.incoming = list(incoming)
        self.sent: list[dict] = []
        self.waited = False

    async def recv(self) -> Any:
        """The next message, as the socket would hand it over: JSON text."""
        if self.incoming:
            item = self.incoming.pop(0)
            if isinstance(item, BaseException):
                raise item
            if isinstance(item, (str, bytes, bytearray)):
                return item
            return json.dumps(item)
        self.waited = True
        await asyncio.Event().wait()  # nothing left: the caller's timeout decides
        raise AssertionError("unreachable")

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))


class FakeConnect:
    """Stands in for websockets' connect(): an async context manager per call."""

    def __init__(self, *sockets: FakeWS) -> None:
        self.sockets = list(sockets)
        self.calls: list[tuple[str, dict]] = []
        self.ws: FakeWS | None = None

    def __call__(self, url: str, **kwargs: Any) -> FakeConnect:
        self.calls.append((url, kwargs))
        self.ws = self.sockets[min(len(self.calls) - 1, len(self.sockets) - 1)]
        return self

    async def __aenter__(self) -> FakeWS:
        assert self.ws is not None
        return self.ws

    async def __aexit__(self, *exc: Any) -> bool:
        return False


class Clock:
    """A clock a test moves by hand."""

    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def live_session(monkeypatch: pytest.MonkeyPatch, ws: FakeWS, **kwargs: Any) -> tuple[Any, FakeConnect]:
    live = mod("gemini_live")
    connect = FakeConnect(ws)
    monkeypatch.setattr(live, "connect", connect)
    session = live.GeminiLiveSession(model="gemini-4-live", api_key="k", **kwargs)
    return session, connect


def test_the_live_socket_url_is_built_from_the_rest_base() -> None:
    live = mod("gemini_live")
    assert live.build_ws_url("https://generativelanguage.googleapis.com/v1beta") == (
        "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta."
        "GenerativeService.BidiGenerateContent"
    )
    assert live.build_ws_url("http://127.0.0.1:8080/v1alpha").startswith(
        "ws://127.0.0.1:8080/ws/google.ai.generativelanguage.v1alpha."
    )
    assert live.build_ws_url("") == (
        "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta."
        "GenerativeService.BidiGenerateContent"
    )
    ready = "wss://host/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key=x"
    assert live.build_ws_url(ready) == ready


def test_a_live_payload_that_is_not_an_object_is_refused() -> None:
    live = mod("gemini_live")
    assert live._decode_ws_message(b'{"a": 1}') == {"a": 1}
    with pytest.raises(mod("base").ProviderError) as caught:
        live._decode_ws_message(b"[1, 2]")
    assert str(caught.value) == "Gemini Live sent a non-object WebSocket payload"
    # A broken payload is not wrapped: the json error reaches the caller as it is.
    with pytest.raises(json.JSONDecodeError):
        live._decode_ws_message(b"not json")


def test_the_live_frame_rate_is_capped_at_one_per_second() -> None:
    live = mod("gemini_live")
    assert live.LiveSessionConfig().clamped_min_frame_interval() == 1.0
    assert live.LiveSessionConfig(max_fps=0.5).clamped_min_frame_interval() == 2.0
    assert live.LiveSessionConfig(max_fps=10).clamped_min_frame_interval() == 1.0
    assert live.LiveSessionConfig(max_fps=0).clamped_min_frame_interval() == 20.0


def test_the_live_setup_message_says_what_the_session_wants() -> None:
    live = mod("gemini_live")
    config = live.LiveSessionConfig(
        response_modalities=("AUDIO", "TEXT"),
        max_fps=0.5,
        compression_trigger_tokens=8000,
        compression_target_tokens=4000,
        thinking_level="LOW",
        media_resolution="MEDIA_RESOLUTION_LOW",
        input_audio_transcription=True,
        silence_duration_ms=700,
        prefix_padding_ms=100,
        turn_coverage="TURN_INCLUDES_ONLY_ACTIVITY",
        proactive_video=True,
    )
    message = live.build_setup_message(
        "gemini-4-live",
        config,
        system_instruction="You are Drishti.",
        tools=[ToolSpec("click", "click the screen", {"type": "object"})],
        max_tokens=300,
        resumption_handle="handle-1",
    )
    setup = message["setup"]
    assert setup["model"] == "models/gemini-4-live"
    assert setup["generationConfig"] == {
        "responseModalities": ["AUDIO", "TEXT"],
        "maxOutputTokens": 300,
        "mediaResolution": "MEDIA_RESOLUTION_LOW",
        "thinkingConfig": {"thinkingLevel": "LOW"},
    }
    assert setup["systemInstruction"] == {"parts": [{"text": "You are Drishti."}]}
    assert setup["tools"] == [
        {
            "functionDeclarations": [
                {
                    "name": "click",
                    "description": "click the screen",
                    "parameters": {"type": "object"},
                    "behavior": "NON_BLOCKING",
                }
            ]
        }
    ]
    assert setup["outputAudioTranscription"] == {}
    assert setup["inputAudioTranscription"] == {}
    assert setup["realtimeInputConfig"] == {
        "activityHandling": "START_OF_ACTIVITY_INTERRUPTS",
        "automaticActivityDetection": {"silenceDurationMs": 700, "prefixPaddingMs": 100},
        "turnCoverage": "TURN_INCLUDES_ONLY_ACTIVITY",
    }
    assert setup["contextWindowCompression"] == {"slidingWindow": {"targetTokens": "4000"}, "triggerTokens": "8000"}
    assert setup["sessionResumption"] == {"handle": "handle-1"}
    assert setup["proactivity"] == {"proactiveAudio": True, "proactiveVideo": True}


def test_a_resumption_handle_is_good_for_two_hours() -> None:
    live = mod("gemini_live")
    state = live.LiveSessionState()
    assert state.valid_handle(0.0) is None
    state.resumption_handle = "h"
    state.resumption_handle_at = 100.0
    assert state.valid_handle(100.0) == "h"
    assert state.valid_handle(100.0 + 7200 - 1) == "h"
    assert state.valid_handle(100.0 + 7200) is None


def test_a_live_session_sends_its_setup_and_waits_for_the_ack(monkeypatch: pytest.MonkeyPatch) -> None:
    ws = FakeWS([{"setupComplete": {}}])
    session, connect = live_session(monkeypatch, ws, system_instruction="hi")
    asyncio.run(session.connect())
    assert host_of(connect.calls[0][0]) == "generativelanguage.googleapis.com"
    assert connect.calls[0][1]["additional_headers"] == {"x-goog-api-key": "k"}
    assert ws.sent[0]["setup"]["model"] == "models/gemini-4-live"
    asyncio.run(session.close())


def test_a_live_setup_error_names_the_status(monkeypatch: pytest.MonkeyPatch) -> None:
    session, _ = live_session(monkeypatch, FakeWS([{"error": {"status": "INVALID_ARGUMENT"}}]))
    with pytest.raises(mod("base").ProviderError) as caught:
        asyncio.run(session.connect())
    assert str(caught.value) == "Gemini Live setup error: INVALID_ARGUMENT"


def test_a_closed_live_socket_reports_its_code(monkeypatch: pytest.MonkeyPatch) -> None:
    from websockets.exceptions import ConnectionClosed

    session, _ = live_session(monkeypatch, FakeWS([ConnectionClosed(None, None)]))
    with pytest.raises(mod("base").ProviderError) as caught:
        asyncio.run(session.connect())
    assert str(caught.value) == "Gemini Live WebSocket closed (code=1006)"


def test_the_live_frame_cap_drops_a_frame_inside_the_second(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock()
    ws = FakeWS([{"setupComplete": {}}])
    session, _ = live_session(monkeypatch, ws, clock=clock)
    asyncio.run(session.connect())
    frame = frames()[0]
    assert asyncio.run(session.send_frame(frame)) is True
    assert asyncio.run(session.send_frame(frame)) is False
    assert session.state.frames_sent == 1
    assert session.state.frames_dropped_rate_limit == 1
    clock.now = 1.0
    assert asyncio.run(session.send_frame(frame)) is True
    assert ws.sent[-1]["realtimeInput"]["video"]["mimeType"] == "image/jpeg"
    asyncio.run(session.close())


def test_a_frame_that_waits_takes_the_next_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock()
    ws = FakeWS([{"setupComplete": {}}])
    session, _ = live_session(monkeypatch, ws, clock=clock)
    asyncio.run(session.connect())

    async def sleep(seconds: float) -> None:
        clock.now += seconds

    monkeypatch.setattr(mod("gemini_live").asyncio, "sleep", sleep)
    frame = frames()[0]
    assert asyncio.run(session.send_frame(frame)) is True
    assert asyncio.run(session.send_frame(frame, wait=True)) is True
    assert session.state.frames_dropped_rate_limit == 0
    assert session.state.frames_sent == 2
    asyncio.run(session.close())


def test_live_audio_and_text_input_are_addressed_to_the_right_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    ws = FakeWS([{"setupComplete": {}}])
    session, _ = live_session(monkeypatch, ws)
    asyncio.run(session.connect())
    asyncio.run(session.send_audio(b""))
    assert len(ws.sent) == 1  # an empty chunk is not sent at all
    asyncio.run(session.send_audio(b"\x01\x02", sample_rate=8000))
    assert ws.sent[-1] == {"realtimeInput": {"audio": {"mimeType": "audio/pcm;rate=8000", "data": "AQI="}}}
    asyncio.run(session.send_audio_end())
    assert ws.sent[-1] == {"realtimeInput": {"audioStreamEnd": True}}
    asyncio.run(session.send_text("hello"))
    assert ws.sent[-1] == {"realtimeInput": {"text": "hello"}}
    asyncio.run(session.send_client_content(MESSAGES))
    assert ws.sent[-1] == {
        "clientContent": {"turns": [{"role": "user", "parts": [{"text": "click Save"}]}], "turnComplete": True}
    }
    asyncio.run(session.send_tool_response([{"id": "1", "name": "click", "response": {"ok": True}}]))
    assert ws.sent[-1]["toolResponse"]["functionResponses"][0]["id"] == "1"
    assert session.state.audio_bytes_sent == 2
    asyncio.run(session.close())


def test_live_barge_in_cancels_the_turn_and_tells_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    ws = FakeWS([{"setupComplete": {}}])
    interrupted: list[int] = []
    session, _ = live_session(monkeypatch, ws, on_interrupt=lambda: interrupted.append(1))
    asyncio.run(session.connect())
    asyncio.run(session.cancel())
    assert interrupted == [1]
    assert ws.sent[-1] == {"clientContent": {"turns": [], "turnComplete": False}}
    asyncio.run(session.close())


def test_live_barge_in_with_vad_off_uses_an_activity_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    live = mod("gemini_live")
    ws = FakeWS([{"setupComplete": {}}])
    session, _ = live_session(monkeypatch, ws, config=live.LiveSessionConfig(disable_automatic_vad=True))
    asyncio.run(session.connect())
    asyncio.run(session.cancel())
    assert ws.sent[-1] == {"realtimeInput": {"activityStart": {}}}
    asyncio.run(session.close())


def test_a_live_turn_yields_text_transcriptions_and_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    heard: list[bytes] = []
    said: list[str] = []
    ws = FakeWS(
        [
            {"setupComplete": {}},
            {"serverContent": {"modelTurn": {"parts": [{"text": "thinking", "thought": True}]}}},
            {"serverContent": {"modelTurn": {"parts": [{"text": "click "}, {"inlineData": {"data": "AQI="}}]}}},
            {"serverContent": {"outputTranscription": {"text": "Save"}}},
            {"serverContent": {"inputTranscription": {"text": "click save"}}},
            {
                "serverContent": {"turnComplete": True},
                "usageMetadata": {"promptTokenCount": 5, "responseTokenCount": 6},
            },
        ]
    )
    session, _ = live_session(monkeypatch, ws, on_audio=heard.append, on_input_transcription=said.append)
    asyncio.run(session.connect())
    timing = mod("base").StreamTiming()

    async def run() -> list[str]:
        return [text async for text in session.receive_turn(timing=timing)]

    assert asyncio.run(run()) == ["click ", "Save"]
    assert heard == [b"\x01\x02"]
    assert said == ["click save"]
    assert (timing.input_tokens, timing.output_tokens) == (5, 6)
    assert timing.done_at is not None
    asyncio.run(session.close())


def test_a_live_interruption_ends_the_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    interrupted: list[int] = []
    ws = FakeWS(
        [
            {"setupComplete": {}},
            {"serverContent": {"modelTurn": {"parts": [{"text": "click"}]}}},
            {"serverContent": {"interrupted": True}},
            {"serverContent": {"modelTurn": {"parts": [{"text": "never seen"}]}}},
        ]
    )
    session, _ = live_session(monkeypatch, ws, on_interrupt=lambda: interrupted.append(1))
    asyncio.run(session.connect())

    async def run() -> list[str]:
        return [text async for text in session.receive_turn()]

    assert asyncio.run(run()) == ["click"]
    assert (interrupted, session.state.interrupted_count) == ([1], 1)
    asyncio.run(session.close())


def test_a_silent_live_turn_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    live = mod("gemini_live")
    ws = FakeWS([{"setupComplete": {}}])
    session, _ = live_session(monkeypatch, ws, config=live.LiveSessionConfig(recv_timeout_s=0.05))
    asyncio.run(session.connect())

    async def run() -> list[str]:
        return [text async for text in session.receive_turn()]

    with pytest.raises(mod("base").ProviderError) as caught:
        asyncio.run(run())
    assert str(caught.value) == "Gemini Live receive timed out"
    asyncio.run(session.close())


def test_the_live_provider_runs_one_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    live = mod("gemini_live")
    ws = FakeWS(
        [
            {"setupComplete": {}},
            {"serverContent": {"modelTurn": {"parts": [{"text": "click "}]}}},
            {"serverContent": {"turnComplete": True}},
        ]
    )
    connect = FakeConnect(ws)
    monkeypatch.setattr(live, "connect", connect)
    provider = live.GeminiLiveProvider(model="", api_key="k")
    assert provider.name == "gemini-live:gemini-4-live"
    assert provider.supports_audio_in is True
    assert collect(provider, images=frames()) == ["click "]
    assert provider.timing.done_at is not None
    video = [m for m in ws.sent if "video" in m.get("realtimeInput", {})]
    assert len(video) == 1


def test_the_live_provider_asks_the_screen_a_question_when_given_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    live = mod("gemini_live")
    ws = FakeWS([{"setupComplete": {}}, {"serverContent": {"turnComplete": True}}])
    monkeypatch.setattr(live, "connect", FakeConnect(ws))
    provider = live.GeminiLiveProvider(model="gemini-4-live", api_key="k")

    async def run() -> list[str]:
        return [t async for t in provider.stream([Message("system", "You are Drishti.")])]

    assert asyncio.run(run()) == []
    assert ws.sent[-1] == {"realtimeInput": {"text": "Describe what is on screen and suggest the next step."}}


def test_the_live_provider_streams_microphone_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    live = mod("gemini_live")
    ws = FakeWS([{"setupComplete": {}}, {"serverContent": {"turnComplete": True}}])
    monkeypatch.setattr(live, "connect", FakeConnect(ws))
    provider = live.GeminiLiveProvider(model="gemini-4-live", api_key="k")

    async def audio() -> Any:
        yield b"\x01\x02"

    async def run() -> list[str]:
        return [t async for t in provider.stream(MESSAGES, audio=audio())]

    assert asyncio.run(run()) == []
    kinds = [next(iter(m)) for m in ws.sent]
    assert kinds == ["setup", "clientContent", "realtimeInput", "realtimeInput"]


def test_the_live_provider_refuses_without_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    live = mod("gemini_live")
    monkeypatch.setattr(live, "connect", FakeConnect(FakeWS([])))
    with pytest.raises(mod("base").ProviderError) as caught:
        collect(live.GeminiLiveProvider(model="gemini-4-live", api_key=None))
    assert str(caught.value) == "no Gemini API key (set GEMINI_API_KEY)"


def test_the_live_provider_reads_the_key_and_url_from_config() -> None:
    live = mod("gemini_live")

    class Config:
        def api_key(self, vendor: str) -> str | None:
            return "k" if vendor == "gemini" else None

        def base_url(self, vendor: str) -> str:
            return ""

    provider = live.create("", Config())
    assert (provider.model, provider._key, provider.base_url) == ("gemini-4-live", "k", live.DEFAULT_BASE_URL)


# --------------------------------------------------------------- openai-compatible


class StubConfig:
    """The parts of the real config a provider's create() reads."""

    def __init__(
        self,
        *,
        keys: dict[str, str] | None = None,
        urls: dict[str, str] | None = None,
        think: bool = False,
        effort: str = "",
    ) -> None:
        self.keys = keys or {}
        self.urls = urls or {}
        self.key_envs = {"openai-compatible": ["OPENAI_COMPATIBLE_API_KEY"], "openai": ["OPENAI_API_KEY"]}
        self.think = think
        self.reasoning_effort = effort

    def api_key(self, vendor: str) -> str | None:
        return self.keys.get(vendor)

    def base_url(self, vendor: str) -> str:
        return self.urls.get(vendor, "")

    def ollama_think(self, model: str) -> bool:
        return self.think


def test_the_chat_wire_body_carries_the_frames_as_data_urls() -> None:
    chat = mod("openai_compatible")
    frame = frames()[0]
    payload = chat.build_payload("m", MESSAGES, [frame], 600)
    assert payload == {
        "model": "m",
        "messages": [
            {"role": "system", "content": "You are Drishti."},
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": frame.data_url()}},
                    {"type": "text", "text": "click Save"},
                ],
            },
        ],
        "stream": True,
        "max_tokens": 600,
        "temperature": 0.2,
        "stream_options": {"include_usage": True},
    }


def test_the_chat_wire_body_adds_a_user_turn_for_the_frames() -> None:
    chat = mod("openai_compatible")
    payload = chat.build_payload("m", [*MESSAGES, Message("assistant", "ok")], frames(), 600)
    assert [m["role"] for m in payload["messages"]] == ["system", "user", "assistant", "user"]
    assert payload["messages"][-1]["content"][0]["type"] == "image_url"


def test_the_chat_headers_hold_the_key_only_when_there_is_one() -> None:
    chat = mod("openai_compatible")
    assert chat.OpenAICompatibleProvider("m", None, "http://x/v1").headers() == {"content-type": "application/json"}
    assert chat.OpenAICompatibleProvider("m", "k", "http://x/v1").headers() == {
        "content-type": "application/json",
        "authorization": "Bearer k",
    }


def test_thinking_is_turned_off_for_ollama_and_effort_is_passed_when_asked() -> None:
    chat = mod("openai_compatible")
    off = chat.OpenAICompatibleProvider("m", "k", "http://x/v1", think_off=True)
    assert off.payload(MESSAGES, (), 600)["reasoning_effort"] == "none"
    assert off.payload(MESSAGES, (), 600)["think"] is False
    effort = chat.OpenAICompatibleProvider("m", "k", "http://x/v1", reasoning_effort="high")
    assert effort.payload(MESSAGES, (), 600)["reasoning_effort"] == "high"
    assert "think" not in effort.payload(MESSAGES, (), 600)
    plain = chat.OpenAICompatibleProvider("m", "k", "http://x/v1")
    assert "reasoning_effort" not in plain.payload(MESSAGES, (), 600)


def test_ollama_is_recognised_by_name_and_by_its_port_on_this_machine() -> None:
    chat = mod("openai_compatible")
    assert chat.is_ollama("ollama", "https://anything/v1") is True
    assert chat.is_ollama("openai-compatible", "http://127.0.0.1:11434/v1") is True
    assert chat.is_ollama("openai-compatible", "http://localhost:11434/v1") is True
    assert chat.is_ollama("openai-compatible", "http://127.0.0.1:8000/v1") is False
    assert chat.is_ollama("openai-compatible", "http://example.com:11434/v1") is False
    assert chat.is_ollama("openai-compatible", "not a url") is False


def test_the_chat_create_falls_back_to_the_shared_key_and_reads_the_config() -> None:
    chat = mod("openai_compatible")
    config = StubConfig(
        keys={"openai-compatible": "shared-key"},
        urls={"ollama": "http://localhost:11434/v1"},
        effort="low",
    )
    provider = chat.create("qwen3-vl:8b", config, vendor="ollama")
    assert (provider.vendor, provider.model, provider._key) == ("ollama", "qwen3-vl:8b", "shared-key")
    assert provider.think_off is True
    # The effort is carried, but thinking-off wins in the body it builds.
    assert provider.reasoning_effort == "low"
    assert provider.payload(MESSAGES, (), 600)["reasoning_effort"] == "none"
    assert provider.name == "ollama:qwen3-vl:8b"


def test_a_chat_stream_yields_its_deltas_and_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = mod("openai_compatible")
    wire = Wire(
        event_stream(
            [
                {"choices": [{"delta": {"content": "click "}}]},
                {"choices": [{"delta": {}}]},
                {"choices": [{"delta": {"content": "Save\n"}}]},
                {"choices": [], "usage": {"prompt_tokens": 640, "completion_tokens": 7}},
            ]
        )
    )
    faked(monkeypatch, wire)
    provider = chat.OpenAICompatibleProvider("m", "k", "https://api.example.com/v1", vendor="custom")
    assert collect(provider, images=frames()) == ["click ", "Save\n"]
    assert (provider.timing.input_tokens, provider.timing.output_tokens) == (640, 7)
    assert wire.url == "https://api.example.com/v1/chat/completions"
    assert wire.headers["authorization"] == "Bearer k"


def test_a_chat_refusal_names_the_vendor_and_cuts_the_message(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = mod("openai_compatible")
    faked(monkeypatch, Wire(event_stream([{"error": {"message": "x" * 500}}])))
    provider = chat.OpenAICompatibleProvider("m", "k", "https://api.example.com/v1", vendor="openrouter")
    assert refusal(provider) == "openrouter error: " + "x" * 200

    faked(monkeypatch, Wire(event_stream([])))
    assert refusal(chat.OpenAICompatibleProvider("m", "k", "", vendor="lmstudio")) == "no base URL for lmstudio"


# ---------------------------------------------------------------- openai responses


def test_the_responses_body_sends_the_frames_inline() -> None:
    responses = mod("openai_responses")
    frame = frames()[0]
    assert responses.image_part(frame) == {
        "type": "input_image",
        "image_url": "data:image/jpeg;base64," + base64.b64encode(frame.jpeg).decode("ascii"),
    }
    items = responses.inputs(MESSAGES, [frame])
    assert items == [
        {"role": "system", "content": "You are Drishti."},
        {
            "role": "user",
            "content": [
                {"type": "input_text", "text": "click Save"},
                {
                    "type": "input_image",
                    "image_url": "data:image/jpeg;base64," + base64.b64encode(frame.jpeg).decode("ascii"),
                },
            ],
        },
    ]


def test_a_responses_stream_yields_text_and_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = mod("openai_responses")
    wire = Wire(
        event_stream(
            [
                {"type": "response.created"},
                {"type": "response.output_text.delta", "delta": "click "},
                {"type": "response.output_text.delta", "delta": "Save\n"},
                {"type": "response.completed", "response": {"usage": {"input_tokens": 3, "output_tokens": 4}}},
            ]
        )
    )
    faked(monkeypatch, wire)
    provider = responses.OpenAIResponses("gpt-6", api_key="k", base_url="https://api.example.com/v1/")
    assert collect(provider, images=frames(), tools=[ToolSpec("click", "click", {"type": "object"})]) == [
        "click ",
        "Save\n",
    ]
    assert (provider.timing.input_tokens, provider.timing.output_tokens) == (3, 4)
    assert provider.name == "openai:gpt-6"
    assert wire.url == "https://api.example.com/v1/responses"
    assert wire.headers["authorization"] == "Bearer k"
    assert wire.body["store"] is False
    assert wire.body["max_output_tokens"] == 600
    assert wire.body["tools"] == [
        {"type": "function", "name": "click", "description": "click", "parameters": {"type": "object"}}
    ]


def test_the_responses_wire_uses_the_one_pooled_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same pool as every other adapter: one client per base URL and loop,
    the shared timeout, and a local server that does not need NO_PROXY."""
    responses = mod("openai_responses")
    wire = Wire(event_stream([{"type": "response.completed", "response": {}}]))
    asked: list[str] = []

    def make(base_url: str = "") -> httpx.AsyncClient:
        asked.append(base_url)
        return REAL_CLIENT(transport=wire.transport())

    monkeypatch.setattr(mod("_http"), "client", make)
    provider = responses.OpenAIResponses("m", api_key="k", base_url="https://api.example.com/v1")
    assert collect(provider) == []
    assert asked == ["https://api.example.com/v1"]


def test_a_responses_stream_stops_at_done(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = mod("openai_responses")
    wire = Wire(
        event_stream(
            [
                {"type": "response.output_text.delta", "delta": "a"},
                "[DONE]",
                {"type": "response.output_text.delta", "delta": "b"},
            ]
        )
    )
    faked(monkeypatch, wire)
    provider = responses.OpenAIResponses("m", api_key="k")
    assert collect(provider) == ["a"]
    assert provider.timing.done_at is not None


def test_the_responses_refusals_are_whole_sentences(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = mod("openai_responses")
    faked(monkeypatch, Wire(event_stream([])))
    provider = responses.OpenAIResponses("m", api_key="k", base_url="https://api.example.com/v1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert refusal(responses.OpenAIResponses("m", base_url="https://api.example.com/v1")) == (
        "no OpenAI API key (set OPENAI_API_KEY)"
    )

    for events, expected in (
        (
            [{"type": "response.failed", "response": {"error": {"code": "server_error", "message": "boom"}}}],
            "OpenAI Responses: response.failed: boom (server_error)",
        ),
        ([{"type": "error", "error": {"type": "rate_limit"}}], "OpenAI Responses: error: rate_limit"),
        ([{"type": "response.incomplete"}], "OpenAI Responses: response.incomplete"),
        ([{"type": "response.output_text.delta", "delta": "a"}], "Responses stream ended prematurely"),
    ):
        faked(monkeypatch, Wire(event_stream(events)))
        assert refusal(provider) == expected, events


def test_a_responses_reply_that_is_not_a_stream_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = mod("openai_responses")
    wire = Wire(httpx.Response(200, content=b"hello", headers={"content-type": "text/plain; charset=utf-8"}))
    faked(monkeypatch, wire)
    provider = responses.OpenAIResponses("m", api_key="k", base_url="https://api.example.com/v1")
    assert refusal(provider) == "api.example.com sent no stream events (reply type text/plain)"


def test_a_responses_event_that_is_not_json_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = mod("openai_responses")
    wire = Wire(httpx.Response(200, content=b"data: {oops\n\n", headers={"content-type": "text/event-stream"}))
    faked(monkeypatch, wire)
    provider = responses.OpenAIResponses("m", api_key="k", base_url="https://api.example.com/v1")
    assert refusal(provider) == "api.example.com sent a reply that is not valid JSON"


def test_a_responses_http_error_names_the_host_and_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = mod("openai_responses")
    wire = Wire(httpx.Response(401, content=b'{"error": {"message": "Incorrect API key", "code": "invalid_api_key"}}'))
    faked(monkeypatch, wire)
    provider = responses.OpenAIResponses("m", api_key="k", base_url="https://api.example.com/v1")
    assert refusal(provider) == "HTTP 401 from api.example.com: Incorrect API key (invalid_api_key)"


def test_the_responses_create_reads_the_key_and_url_from_config() -> None:
    responses = mod("openai_responses")
    provider = responses.create("gpt-6", StubConfig(keys={"openai": "k"}, urls={"openai": ""}))
    assert (provider.api_key, provider.base_url) == ("k", "https://api.openai.com/v1")


# ---------------------------------------------------------------- openai realtime


def test_a_realtime_turn_sends_the_session_the_turns_and_the_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    realtime = mod("openai_realtime")
    ws = FakeWS(
        [
            {"type": "response.output_text.delta", "delta": "click "},
            {"type": "response.done", "response": {"status": "completed"}},
        ]
    )
    connect = FakeConnect(ws)
    monkeypatch.setattr(realtime, "connect", connect)
    provider = realtime.OpenAIRealtime("gpt-realtime", api_key="k", base_url="https://api.example.com/v1")
    assert provider.name == "openai-realtime:gpt-realtime"
    assert provider.supports_audio_in is True

    async def audio() -> Any:
        yield b"\x01\x02"

    assert collect(provider, images=frames(), audio=audio()) == ["click "]
    assert connect.calls[0][0] == "wss://api.example.com/v1/realtime?model=gpt-realtime"
    assert connect.calls[0][1]["additional_headers"] == {"Authorization": "Bearer k"}
    kinds = [m["type"] for m in ws.sent]
    assert kinds == [
        "session.update",
        "conversation.item.create",
        "conversation.item.create",
        "input_audio_buffer.append",
        "input_audio_buffer.commit",
        "response.create",
    ]
    session = ws.sent[0]["session"]
    assert session["type"] == "realtime"
    assert session["output_modalities"] == ["text"]
    assert session["max_output_tokens"] == 600
    assert session["instructions"] == "You are Drishti."
    assert session["audio"]["input"]["format"] == {"type": "audio/pcm", "rate": 24000}
    assert ws.sent[1]["item"]["content"] == [{"type": "input_text", "text": "click Save"}]
    assert ws.sent[2]["item"]["content"][0]["type"] == "input_image"
    assert provider.timing.done_at is not None


def test_a_realtime_error_names_the_code_and_a_bad_status_names_the_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    realtime = mod("openai_realtime")
    monkeypatch.setattr(realtime, "connect", FakeConnect(FakeWS([{"type": "error", "error": {"code": "bad_request"}}])))
    provider = realtime.OpenAIRealtime("m", api_key="k")
    assert refusal(provider) == "Realtime error: bad_request"

    monkeypatch.setattr(
        realtime, "connect", FakeConnect(FakeWS([{"type": "response.done", "response": {"status": "failed"}}]))
    )
    assert refusal(realtime.OpenAIRealtime("m", api_key="k")) == "Realtime response: failed"


def test_a_realtime_provider_without_a_key_refuses_with_a_sentence(monkeypatch: pytest.MonkeyPatch) -> None:
    realtime = mod("openai_realtime")
    monkeypatch.setattr(realtime, "connect", FakeConnect(FakeWS([])))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(mod("base").ProviderError) as caught:
        collect(realtime.OpenAIRealtime("m"))
    assert str(caught.value) == "no OpenAI API key (set OPENAI_API_KEY)"


# -------------------------------------------------------------------------- vercel


def test_a_tool_call_becomes_one_command_line_in_the_order_the_tool_declares() -> None:
    vercel = mod("vercel")
    assert vercel.tool_call_line("click", '{"x": 120, "y": 340}') == "click 120 340"
    spec = ToolSpec("click", "click", {"type": "object", "properties": {"y": {}, "x": {}}})
    assert vercel.tool_call_line("click", '{"x": 120, "y": 340}', [spec]) == "click 340 120"
    assert vercel.tool_call_line("run", '{"line": "click 1 2"}') == "click 1 2"
    assert vercel.tool_call_line("run", '{"command": "press return"}') == "press return"
    assert vercel.tool_call_line("type", '{"text": "hello there", "count": 1.0, "enter": true}') == (
        'type "hello there" 1 true'
    )
    assert vercel.tool_call_line("click", "not json") == "click"
    assert vercel.tool_call_line("click", '{"x": 1, "y": null}') == "click 1"


def test_a_vercel_request_declares_the_tools_when_there_are_some() -> None:
    vercel = mod("vercel")
    provider = vercel.VercelProvider("m", "k", "https://ai-gateway.vercel.sh/v1")
    tool = ToolSpec("click", "click the screen", {"type": "object", "properties": {"x": {"type": "number"}}})
    body = provider.request(MESSAGES, (), [tool], 600)
    assert body["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "click",
                "description": "click the screen",
                "parameters": {"type": "object", "properties": {"x": {"type": "number"}}},
            },
        }
    ]
    assert body["tool_choice"] == "auto"
    assert "tools" not in provider.request(MESSAGES, (), [], 600)


def test_a_vercel_stream_holds_a_tool_call_until_it_is_complete(monkeypatch: pytest.MonkeyPatch) -> None:
    vercel = mod("vercel")
    wire = Wire(
        event_stream(
            [
                {"choices": [{"delta": {"content": "thinking out loud "}}]},
                {
                    "choices": [
                        {"delta": {"tool_calls": [{"index": 0, "function": {"name": "click", "arguments": '{"x": 1'}}]}}
                    ]
                },
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": ', "y": 2}'}}]}}]},
                {"usage": {"prompt_tokens": 11, "completion_tokens": 2}},
            ]
        )
    )
    faked(monkeypatch, wire)
    provider = vercel.VercelProvider("m", "k", "https://ai-gateway.vercel.sh/v1")
    assert collect(provider, tools=[ToolSpec("click", "click")]) == ["thinking out loud ", "\nclick 1 2\n"]
    assert (provider.timing.input_tokens, provider.timing.output_tokens) == (11, 2)
    assert provider.name == "vercel:m"


def test_vercel_refusals_are_whole_sentences(monkeypatch: pytest.MonkeyPatch) -> None:
    vercel = mod("vercel")
    faked(monkeypatch, Wire(event_stream([])))
    assert refusal(vercel.VercelProvider("m", None, "https://ai-gateway.vercel.sh/v1")) == (
        f"no Vercel AI Gateway key (set {vercel.KEY_ENV})"
    )
    faked(monkeypatch, Wire(event_stream([{"error": {"message": "nope"}}])))
    assert refusal(vercel.VercelProvider("m", "k", "https://ai-gateway.vercel.sh/v1")) == "vercel error: nope"
    faked(monkeypatch, Wire(event_stream([])))
    assert refusal(vercel.VercelProvider("m", "k", "")) == "no base URL for vercel"


def test_the_vercel_create_reads_its_own_key_env_and_falls_back_to_its_url() -> None:
    vercel = mod("vercel")
    provider = vercel.create("m", StubConfig(keys={"vercel": "k"}, urls={"vercel": ""}))
    assert (provider._key, provider.base_url) == ("k", vercel.BASE_URL)


# ------------------------------------------------------------- openrouter / deepseek


def test_openrouter_says_who_it_is_and_asks_for_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    openrouter = mod("openrouter")
    provider = openrouter.OpenRouterProvider("qwen/qwen2.5-vl", "k", "https://openrouter.ai/api/v1")
    assert provider.headers() == {
        "content-type": "application/json",
        "authorization": "Bearer k",
        "x-title": "Drishti",
    }
    body = provider.payload(MESSAGES, (), 600)
    assert body["reasoning"] == {"enabled": False}
    assert body["usage"] == {"include": True}
    faked(monkeypatch, Wire(event_stream([])))
    assert refusal(openrouter.OpenRouterProvider("m", None, "https://openrouter.ai/api/v1")) == (
        "no OpenRouter API key (set OPENROUTER_API_KEY)"
    )


def test_openrouter_lists_the_public_models_without_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    openrouter = mod("openrouter")
    faked(monkeypatch, Wire(httpx.Response(200, json={"data": [{"id": "m"}]})))
    assert asyncio.run(openrouter.list_models()) == [{"id": "m"}]


def test_deepseek_turns_thinking_off_and_points_on_the_thousand_grid(monkeypatch: pytest.MonkeyPatch) -> None:
    deepseek = mod("deepseek")
    provider = deepseek.DeepSeekProvider("deepseek-flash", "k", "https://api.deepseek.com")
    assert provider.payload(MESSAGES, (), 600)["thinking"] == {"type": "disabled"}
    assert provider.coordinate_space == "norm1000"
    assert provider.name == "deepseek:deepseek-flash"
    faked(monkeypatch, Wire(event_stream([])))
    assert refusal(deepseek.DeepSeekProvider("m", None, "https://api.deepseek.com")) == (
        "no DeepSeek API key (set DEEPSEEK_API_KEY)"
    )


# ------------------------------------------------------------------------- chatgpt


class FakeCodex:
    """A codex app-server that answers JSON-RPC from a script.

    It records what the provider said (`sent`), keeps the provider's answers to
    Codex's own requests (`answers`), and replays `notifications` after
    turn/start, the way the real app-server does.
    """

    def __init__(
        self,
        *,
        signed_in: bool = True,
        thread: dict | None = None,
        notifications: Sequence[Any] = (),
        mcp: Any = None,
    ) -> None:
        self.queue: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []
        self.answers: list[dict] = []
        self.account = {"type": "chatgpt"} if signed_in else None
        self.thread = {"thread": {"id": "thread-1"}} if thread is None else thread
        self.notifications = list(notifications)
        self.mcp = {"data": []} if mcp is None else mcp
        self.stderr = ""

    async def send(self, msg: dict) -> None:
        self.sent.append(msg)
        if "method" not in msg:  # our answer to a request from Codex
            self.answers.append(msg)
            return
        if "id" not in msg:  # our own notification: `initialized`
            return
        result = {
            "initialize": {"ok": True},
            "account/read": {"account": self.account},
            "mcpServerStatus/list": self.mcp,
            "thread/start": self.thread,
            "turn/start": {"turn": {"id": "turn-1"}},
            "turn/interrupt": {},
        }.get(msg["method"], {})
        self.queue.put_nowait({"id": msg["id"], "result": result})
        if msg["method"] == "turn/start":
            for note in self.notifications:
                self.queue.put_nowait(note)

    async def recv(self) -> dict | None:
        return await self.queue.get()

    async def close(self) -> None:
        pass

    def stderr_tail(self) -> str:
        return self.stderr

    def asked(self, method: str) -> dict:
        return next(m for m in self.sent if m.get("method") == method)


@pytest.fixture
def chatgpt() -> Any:
    module = mod("chatgpt")
    yield module
    asyncio.run(module.close_all())


def codex_provider(chatgpt: Any, fake: FakeCodex, name: str, **kwargs: Any) -> Any:
    return chatgpt.ChatGPTProvider(
        kwargs.pop("model", ""),
        argv=["/fake/codex", "app-server", name],
        transport_factory=lambda argv, cwd: fake,
        **kwargs,
    )


def completed(stdout: str = "", code: int = 0, stderr: str = "") -> Any:
    import subprocess

    return subprocess.CompletedProcess(args=[], returncode=code, stdout=stdout, stderr=stderr)


def test_the_tool_arguments_become_clean_command_lines() -> None:
    chatgpt = mod("chatgpt")
    assert chatgpt.split_lines({"lines": ["click 1 2", "  press return  ", "", 5, "a\r\nb"]}) == [
        "click 1 2",
        "press return",
        "a",
        "b",
    ]
    assert chatgpt.split_lines("click 1 2") == ["click 1 2"]
    assert chatgpt.split_lines({"lines": "click 1 2"}) == ["click 1 2"]
    assert chatgpt.split_lines(None) == []
    assert chatgpt.split_lines({"lines": [f"{n}" for n in range(40)]}) == [str(n) for n in range(24)]
    assert chatgpt.split_lines({"lines": ["x" * 2500]}) == ["x" * 2000]


def test_the_turn_input_carries_the_preamble_the_turns_and_the_frames() -> None:
    chatgpt = mod("chatgpt")
    frame = frames()[0]
    instructions, items = chatgpt.build_input(MESSAGES, [frame])
    assert instructions == chatgpt.TOOL_PREAMBLE + "You are Drishti."
    assert items == [
        {"type": "image", "url": frame.data_url()},
        {"type": "text", "text": "click Save", "text_elements": []},
    ]
    _, many = chatgpt.build_input([Message("user", "one"), Message("assistant", "two"), Message("user", "three")], [])
    assert many[0]["text"] == "[user]\none\n\n[assistant]\ntwo\n\n[user]\nthree"
    _, empty = chatgpt.build_input([Message("system", "s")], [])
    assert empty[0]["text"] == "Look at the screen and choose the next commands."


def test_a_codex_that_cannot_be_locked_down_is_refused() -> None:
    chatgpt = mod("chatgpt")

    def run(argv: list[str]) -> Any:
        return completed("apps\nbrowser_use\n")

    with pytest.raises(mod("base").ProviderError) as caught:
        chatgpt.launch_argv("/fake/codex", run)
    assert str(caught.value) == (
        "this Codex CLI cannot turn off shell_tool, so Drishti will not run it. "
        "Update Codex (`codex --version`) and try again."
    )


def test_the_launch_line_disables_every_feature_and_every_mcp_server_it_found() -> None:
    chatgpt = mod("chatgpt")
    seen: list[list[str]] = []

    def run(argv: list[str]) -> Any:
        seen.append(argv)
        if argv[-2:] == ["features", "list"]:
            return completed("shell_tool\napps\ncomputer_use\n")
        if "mcp" in argv:
            return completed(json.dumps([{"name": "one"}, {"name": "two"}]))
        return completed()

    argv = chatgpt.launch_argv("/fake/codex", run)
    assert argv == [
        "/fake/codex",
        "app-server",
        "--disable",
        "shell_tool",
        "--disable",
        "apps",
        "--disable",
        "computer_use",
        "-c",
        'web_search="disabled"',
        "-c",
        "mcp_servers.one.enabled=false",
        "-c",
        "mcp_servers.two.enabled=false",
    ]
    assert chatgpt.disabled_mcp_servers(argv) == {"one", "two"}
    # The MCP list is read with the same flags the app-server will get.
    assert seen[1] == [
        "/fake/codex",
        "--disable",
        "shell_tool",
        "--disable",
        "apps",
        "--disable",
        "computer_use",
        "mcp",
        "list",
        "--json",
    ]


def test_an_mcp_server_that_cannot_be_named_stops_the_provider() -> None:
    chatgpt = mod("chatgpt")

    def run(argv: list[str]) -> Any:
        if argv[-2:] == ["features", "list"]:
            return completed("shell_tool\n")
        return completed(json.dumps([{"name": "bad name!"}]))

    with pytest.raises(mod("base").ProviderError) as caught:
        chatgpt.launch_argv("/fake/codex", run)
    assert str(caught.value) == (
        "cannot turn off the Codex MCP server 'bad name!' for Drishti; rename or disable it in ~/.codex/config.toml"
    )


def test_an_mcp_list_that_cannot_be_read_stops_the_provider() -> None:
    chatgpt = mod("chatgpt")

    def run(argv: list[str]) -> Any:
        if argv[-2:] == ["features", "list"]:
            return completed("shell_tool\n")
        return completed("not json")

    with pytest.raises(mod("base").ProviderError) as caught:
        chatgpt.launch_argv("/fake/codex", run)
    assert str(caught.value) == chatgpt.MCP_LIST_FAILED
    assert str(caught.value) == "could not list Codex MCP servers, so Drishti cannot turn them off"


def test_the_feature_and_server_lists_are_read_defensively() -> None:
    chatgpt = mod("chatgpt")
    assert chatgpt.available_features("/c", lambda argv: completed("shell_tool  on\n\napps off\n")) == {
        "shell_tool",
        "apps",
    }
    assert chatgpt.available_features("/c", lambda argv: completed("", code=1)) == set()
    assert chatgpt.available_features("/c", lambda argv: None) == set()
    assert chatgpt.mcp_server_names("/c", lambda argv: completed('[{"name": "a"}]')) == ["a"]
    assert chatgpt.mcp_server_names("/c", lambda argv: completed('[{"name": ""}]')) is None
    assert chatgpt.mcp_server_names("/c", lambda argv: completed("{}")) is None
    assert chatgpt.mcp_server_names("/c", lambda argv: completed("", code=2)) is None


class FakeRpc:
    """Answers mcpServerStatus/list from a script of pages."""

    def __init__(self, *pages: Any) -> None:
        self.pages = list(pages)
        self.calls: list[tuple[str, dict]] = []

    async def request(self, method: str, params: dict, timeout: float = 60) -> Any:
        self.calls.append((method, params))
        page = self.pages.pop(0)
        if isinstance(page, BaseException):
            raise page
        return page


def test_a_running_codex_that_still_has_a_server_on_is_refused() -> None:
    chatgpt = mod("chatgpt")
    asyncio.run(chatgpt.verify_no_mcp(FakeRpc({"data": [{"name": "one", "tools": []}]}), {"one"}))

    for page in (
        {"data": [{"name": "two", "tools": []}]},
        {"data": [{"name": "one", "tools": [{"name": "shell"}]}]},
    ):
        with pytest.raises(mod("base").ProviderError) as caught:
            asyncio.run(chatgpt.verify_no_mcp(FakeRpc(page), {"one"}))
        name = page["data"][0]["name"]
        assert str(caught.value) == (
            f"the Codex MCP server {name!r} is still on, so Drishti will not use this Codex. "
            "Disable it in ~/.codex/config.toml"
        )


def test_an_answer_about_the_servers_that_cannot_be_believed_is_refused() -> None:
    chatgpt = mod("chatgpt")
    with pytest.raises(mod("base").ProviderError) as caught:
        asyncio.run(chatgpt.verify_no_mcp(FakeRpc({"data": "none"}), set()))
    assert str(caught.value) == "could not confirm that Codex MCP servers are off (unexpected answer)"

    with pytest.raises(mod("base").ProviderError) as caught:
        asyncio.run(chatgpt.verify_no_mcp(FakeRpc(mod("base").ProviderError("boom")), set()))
    assert str(caught.value) == (
        "could not confirm that Codex MCP servers are off (boom), so Drishti will not use this Codex"
    )

    pages = [{"data": [], "nextCursor": "more"}] * 50
    with pytest.raises(mod("base").ProviderError) as caught:
        asyncio.run(chatgpt.verify_no_mcp(FakeRpc(*pages), set()))
    assert str(caught.value) == "could not confirm that Codex MCP servers are off (too many pages)"


def test_a_second_page_of_servers_is_asked_for_with_the_cursor() -> None:
    chatgpt = mod("chatgpt")
    rpc = FakeRpc({"data": [], "nextCursor": "c1"}, {"data": []})
    asyncio.run(chatgpt.verify_no_mcp(rpc, set()))
    assert [params for _, params in rpc.calls] == [
        {"detail": "toolsAndAuthOnly"},
        {"detail": "toolsAndAuthOnly", "cursor": "c1"},
    ]


def test_the_login_words_are_classified_and_never_printed() -> None:
    chatgpt = mod("chatgpt")
    assert chatgpt.login_status("/c", lambda argv: completed("Logged in with ChatGPT")) == "chatgpt"
    assert chatgpt.login_status("/c", lambda argv: completed("using an API key")) == "api-key"
    assert chatgpt.login_status("/c", lambda argv: completed("not logged in")) == "signed-out"
    assert chatgpt.login_status("/c", lambda argv: completed("whatever", code=1)) == "signed-out"
    assert chatgpt.login_status("/c", lambda argv: completed("something else")) == "unknown"
    assert chatgpt.login_status("/c", lambda argv: None) == "unknown"


@POSIX
def test_a_codex_file_is_only_trusted_when_nobody_else_can_replace_it(tmp_path: Path) -> None:
    chatgpt = mod("chatgpt")
    binary = tmp_path / "codex"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    assert chatgpt.trusted_executable(str(binary)) == str(binary)
    assert chatgpt.trusted_executable("codex") is None
    assert chatgpt.trusted_executable(str(tmp_path / "missing")) is None
    binary.chmod(0o644)
    assert chatgpt.trusted_executable(str(binary)) is None
    binary.chmod(0o757)
    assert chatgpt.trusted_executable(str(binary)) is None


def test_a_posix_system_without_uids_trusts_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows is answered from the file's ACL; a POSIX box with no uids has no
    way to answer, so it refuses instead of trusting everything."""
    chatgpt = mod("chatgpt")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delattr(os, "getuid", raising=False)
    assert chatgpt.ownership_issue() == (
        "Drishti will not run a Codex CLI here: this platform cannot tell who is allowed "
        "to replace the program. Choose another provider."
    )
    assert chatgpt.find_codex(None, env={}, home=Path("/nonexistent")) is None
    assert chatgpt.trusted_executable("/bin/sh") is None
    # With no binary to run, the refusal is the one a person reads.
    with pytest.raises(mod("base").ProviderError) as caught:
        collect(chatgpt.ChatGPTProvider("", codex_bin=None))
    assert str(caught.value).startswith("Drishti will not run a Codex CLI here")


def test_every_win32_call_is_declared_with_its_real_types(monkeypatch: pytest.MonkeyPatch) -> None:
    """An undeclared return is C int, and a guessed HANDLE is what failed on the
    runner: the pseudo-handle arrived as 32 bits and every call after it said
    ERROR_INVALID_HANDLE. So every function this path calls must carry both."""
    import ctypes

    chatgpt = mod("chatgpt")

    class Fn:
        def __init__(self) -> None:
            self.restype: Any = None
            self.argtypes: Any = None

        def __call__(self, *args: Any) -> int:
            return 1

    class Dll:
        def __init__(self, *names: str) -> None:
            for name in names:
                setattr(self, name, Fn())

    kernel = Dll("GetCurrentProcess", "CloseHandle", "LocalFree")
    advapi = Dll(
        "OpenProcessToken",
        "GetTokenInformation",
        "ConvertSidToStringSidW",
        "GetNamedSecurityInfoW",
        "GetAclInformation",
        "GetAce",
    )
    monkeypatch.setattr(chatgpt, "_WIN_DLL", lambda name, use_last_error=True: kernel if name == "kernel32" else advapi)
    monkeypatch.setattr(chatgpt, "_KERNEL32", None)
    monkeypatch.setattr(chatgpt, "_ADVAPI32", None)
    chatgpt._kernel32()
    chatgpt._advapi()
    for dll in (kernel, advapi):
        for name, value in vars(dll).items():
            assert value.restype is not None, f"{name} has no restype"
            assert value.argtypes is not None, f"{name} has no argtypes"
    assert kernel.GetCurrentProcess.restype is ctypes.c_void_p
    assert advapi.OpenProcessToken.argtypes[0] is ctypes.c_void_p
    assert advapi.GetAce.argtypes[2]._type_ is ctypes.c_void_p


def test_a_win32_call_that_says_no_names_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    chatgpt = mod("chatgpt")
    monkeypatch.setattr(chatgpt, "_last_error", lambda: 6)
    with pytest.raises(OSError) as caught:
        chatgpt._win_check(0, "GetAce")
    assert "GetAce failed" in str(caught.value)
    assert caught.value.errno == 6
    assert chatgpt._win_check(1, "GetAce") is None


def test_the_windows_check_fails_closed_where_it_cannot_run() -> None:
    """Off Windows the ACL API is not there; the answer is no, never an exception
    and never a yes, and the account of the refusal says why."""
    chatgpt = mod("chatgpt")
    assert chatgpt._windows_safe_owner(Path("/bin/sh")) is False
    assert "could not be made" in chatgpt.last_refusal()
    assert "could not be made" in chatgpt.acl_report("/bin/sh")


def test_the_owner_check_is_the_acl_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    chatgpt = mod("chatgpt")
    asked: list[str] = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(chatgpt, "_windows_safe_owner", lambda path: asked.append(str(path)) or True)
    assert chatgpt._safe_owner(Path("C:/Users/someone/bin/codex.exe")) is True
    assert asked == [str(Path("C:/Users/someone/bin/codex.exe"))]
    assert chatgpt.ownership_issue() is None


USER_SID = "S-1-5-21-1-2-3-1001"
ALLOWED = {"S-1-5-18", "S-1-5-32-544", USER_SID}


def test_the_trust_decision_accepts_an_owner_nobody_else_may_touch() -> None:
    judge = mod("chatgpt").judge_acl
    assert judge("S-1-5-18", [], ALLOWED)[0] is True
    assert judge(USER_SID, [(0, 0, 0x00000001, "S-1-1-0")], ALLOWED)[0] is True  # Everyone: read


def test_the_trust_decision_refuses_an_owner_outside_the_set() -> None:
    trusted, lines = mod("chatgpt").judge_acl("S-1-5-21-9-9-9-1002", [], ALLOWED)
    assert trusted is False
    assert "S-1-5-21-9-9-9-1002" in lines[0]


def test_the_trust_decision_names_the_entry_that_grants_a_stranger_write() -> None:
    trusted, lines = mod("chatgpt").judge_acl(USER_SID, [(0, 0, 0x00000002, "S-1-1-0")], ALLOWED)
    assert trusted is False
    assert "S-1-1-0" in lines[-1] and "write-data" in lines[-1]


def test_an_entry_inherited_for_children_only_does_not_count() -> None:
    """The runner's own temp folder carries CREATOR OWNER inherited for children
    only, which grants nothing on the file itself."""
    judge = mod("chatgpt").judge_acl
    assert judge(USER_SID, [(0, 0x08, 0x1F01FF, "S-1-3-0")], ALLOWED)[0] is True
    # And when it does apply to this object, it names the owner, who is trusted.
    assert judge(USER_SID, [(0, 0, 0x1F01FF, "S-1-3-0")], ALLOWED)[0] is True


def test_an_entry_inherited_for_the_other_kind_of_object_does_not_count() -> None:
    """A file does not inherit an entry marked for containers, nor a folder one
    marked for files: the flags say which objects the entry reaches."""
    judge = mod("chatgpt").judge_acl
    container_entry = (0, 0x02, 0x00000004, "S-1-5-11")  # Authenticated Users: append, containers only
    assert judge(USER_SID, [container_entry], ALLOWED, is_dir=False)[0] is True
    assert judge(USER_SID, [container_entry], ALLOWED, is_dir=True)[0] is False


def test_a_denial_grants_nothing_and_an_object_entry_is_not_read() -> None:
    judge = mod("chatgpt").judge_acl
    assert judge(USER_SID, [(1, 0, 0x00000002, "S-1-1-0")], ALLOWED)[0] is True
    assert judge(USER_SID, [(4, 0, 0x00000002, "")], ALLOWED)[0] is False


@WINDOWS
@pytest.mark.windows
def test_windows_trusts_a_program_only_this_user_can_replace(tmp_path: Path) -> None:
    chatgpt = mod("chatgpt")
    binary = tmp_path / "codex.exe"
    binary.write_bytes(b"MZ")
    assert chatgpt.trusted_executable(str(binary)) == str(binary), chatgpt.acl_report(binary)


@WINDOWS
@pytest.mark.windows
def test_windows_refuses_a_program_everyone_may_replace(tmp_path: Path) -> None:
    """The check is worth something: a program any account can overwrite is refused."""
    import subprocess

    chatgpt = mod("chatgpt")
    binary = tmp_path / "codex.exe"
    binary.write_bytes(b"MZ")
    subprocess.run(["icacls", str(binary), "/grant", "*S-1-1-0:(W)"], check=True, capture_output=True)
    assert chatgpt.trusted_executable(str(binary)) is None, chatgpt.acl_report(binary)
    assert "S-1-1-0" in chatgpt.acl_report(binary)


def test_the_codex_environment_keeps_what_it_needs_and_no_keys(tmp_path: Path) -> None:
    chatgpt = mod("chatgpt")
    binary = tmp_path / "codex"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    env = {
        "HOME": str(tmp_path),
        "LC_ALL": "C",
        "OPENAI_API_KEY": "sk-secret",
        "GEMINI_API_KEY": "g-secret",
        "PATH": str(tmp_path),
        "SOMETHING_ELSE": "x",
    }
    child = chatgpt.child_env(str(binary), env=env, home=tmp_path)
    assert child["HOME"] == str(tmp_path)
    assert child["LC_ALL"] == "C"
    assert "OPENAI_API_KEY" not in child
    assert "GEMINI_API_KEY" not in child
    assert "SOMETHING_ELSE" not in child
    # The folder Codex was found in comes first, so its own `#!/usr/bin/env node` resolves.
    assert child["PATH"], f"no trusted folder kept: {chatgpt.acl_report(tmp_path)}"
    assert child["PATH"].split(os.pathsep)[0] == str(tmp_path)


def test_the_path_folders_that_may_be_searched(tmp_path: Path) -> None:
    chatgpt = mod("chatgpt")
    keep = str(tmp_path)
    assert chatgpt._path_dirs({"PATH": os.pathsep.join(["", keep, "relative", "."])}) == [keep]
    assert chatgpt._path_dirs({}) == []


def test_the_codex_client_times_out_a_question_that_is_never_answered() -> None:
    chatgpt = mod("chatgpt")

    class Silent:
        async def send(self, msg: dict) -> None:
            pass

        async def recv(self) -> dict | None:
            await asyncio.Event().wait()
            return None

        async def close(self) -> None:
            pass

        def stderr_tail(self) -> str:
            return ""

    async def run() -> None:
        client = chatgpt.CodexClient(Silent())
        with pytest.raises(mod("base").ProviderError) as caught:
            await client.request("thread/start", {}, timeout=0.01)
        assert str(caught.value) == "the Codex CLI did not answer thread/start in 0 s"
        client.closed = True
        with pytest.raises(mod("base").ProviderError) as caught:
            await client.request("thread/start", {})
        # The sentence names the binary now: "start it" is only useful if the person
        # knows which one, and this fake transport was given none, so it says codex.
        assert str(caught.value) == "the Codex CLI at codex is not running"

    asyncio.run(run())


class Answering:
    """A JSON-RPC peer that answers every request with one canned body."""

    def __init__(self, body: dict) -> None:
        self.body = body
        self.queue: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []

    async def send(self, msg: dict) -> None:
        self.sent.append(msg)
        if "id" in msg:
            self.queue.put_nowait({"id": msg["id"], **self.body})

    async def recv(self) -> dict | None:
        return await self.queue.get()

    async def close(self) -> None:
        pass

    def stderr_tail(self) -> str:
        return ""


def test_the_codex_client_returns_the_result_or_the_error_it_was_given() -> None:
    chatgpt = mod("chatgpt")

    async def run(body: dict) -> Any:
        peer = Answering(body)
        client = chatgpt.CodexClient(peer)
        reader = asyncio.create_task(client._read_loop())
        try:
            return await client.request("thread/start", {"x": 1})
        finally:
            reader.cancel()

    assert asyncio.run(run({"result": {"thread": {"id": "t"}}})) == {"thread": {"id": "t"}}
    with pytest.raises(mod("base").ProviderError) as caught:
        asyncio.run(run({"error": {"message": "boom"}}))
    assert str(caught.value) == "Codex thread/start failed: boom"
    with pytest.raises(mod("base").ProviderError) as caught:
        asyncio.run(run({"error": {}}))
    assert str(caught.value) == "Codex thread/start failed: error"


def test_the_codex_client_routes_a_notice_to_its_thread_and_refuses_a_stranger() -> None:
    chatgpt = mod("chatgpt")

    async def run() -> tuple[dict, list[dict]]:
        peer = Answering({"result": None})
        client = chatgpt.CodexClient(peer)
        queue = client.subscribe("t9")
        reader = asyncio.create_task(client._read_loop())
        peer.queue.put_nowait({"method": "item/started", "params": {"threadId": "t9", "item": {"type": "plan"}}})
        note = await asyncio.wait_for(queue.get(), 1)
        peer.queue.put_nowait({"method": "item/tool/call", "id": 42, "params": {"threadId": "other"}})
        await asyncio.sleep(0.05)
        reader.cancel()
        return note, peer.sent

    note, sent = asyncio.run(run())
    assert note["params"]["item"]["type"] == "plan"
    assert {"id": 42, "error": {"code": -32601, "message": "not supported by Drishti"}} in sent


def test_a_codex_turn_hands_back_the_lines_the_model_asked_for(chatgpt: Any) -> None:
    fake = FakeCodex(
        notifications=[
            {
                "method": "item/tool/call",
                "id": 99,
                "params": {
                    "threadId": "thread-1",
                    "tool": chatgpt.TOOL_NAME,
                    "arguments": {"lines": ["click 1 2", "press return"]},
                },
            },
            {
                "method": "thread/tokenUsage/updated",
                "params": {"threadId": "thread-1", "tokenUsage": {"last": {"inputTokens": 5, "outputTokens": 6}}},
            },
            {"method": "turn/completed", "params": {"threadId": "thread-1", "turn": {"status": "completed"}}},
        ]
    )
    provider = codex_provider(chatgpt, fake, "happy", workdir=None)
    assert collect(provider) == ["click 1 2\n", "press return\n"]
    assert (provider.timing.input_tokens, provider.timing.output_tokens) == (5, 6)
    assert provider.timing.done_at is not None
    assert provider.name == "chatgpt:default"

    thread = fake.asked("thread/start")["params"]
    assert thread["sandbox"] == "read-only"
    assert thread["approvalPolicy"] == "never"
    assert thread["ephemeral"] is True
    # The tool description names the platform this brain is on, so the expectation
    # is the spec for this machine rather than the macOS default.
    assert thread["dynamicTools"] == [chatgpt.tool_spec(None)]
    assert thread["config"] == {"web_search": "disabled"}
    assert thread["serviceName"] == "drishti"
    assert thread["baseInstructions"].startswith(chatgpt.TOOL_PREAMBLE)
    assert "model" not in thread  # no model named: Codex's default

    turn = fake.asked("turn/start")["params"]
    assert turn["threadId"] == "thread-1"
    assert turn["effort"] == "low"
    assert turn["input"][0]["text"] == "click Save"

    reply = fake.answers[0]
    assert reply["result"]["success"] is True
    text = reply["result"]["contentItems"][0]["text"]
    assert reply["result"]["contentItems"][0]["type"] == "inputText"
    assert text.startswith("Drishti received 2 line(s).")


def test_a_codex_turn_that_wrote_prose_hands_it_back_as_text(chatgpt: Any) -> None:
    fake = FakeCodex(
        notifications=[
            {"method": "item/agentMessage/delta", "params": {"threadId": "thread-1", "delta": "click 1 2"}},
            {"method": "turn/completed", "params": {"threadId": "thread-1", "turn": {"status": "completed"}}},
        ]
    )
    assert collect(codex_provider(chatgpt, fake, "prose")) == ["click 1 2\n"]


def test_a_codex_turn_that_used_another_tool_is_stopped(chatgpt: Any) -> None:
    fake = FakeCodex(
        notifications=[
            {"method": "item/tool/call", "id": 7, "params": {"threadId": "thread-1", "tool": "shell"}},
        ]
    )
    provider = codex_provider(chatgpt, fake, "denied")
    assert refusal(provider) == "Codex asked for item/tool/call, which Drishti does not allow; the step was stopped"
    assert fake.answers[-1] == {"id": 7, "error": {"code": -32601, "message": "not supported by Drishti"}}


def test_a_codex_turn_that_started_a_forbidden_step_is_stopped(chatgpt: Any) -> None:
    for item, kind in (
        ({"type": "shellTool"}, "shellTool"),
        ({"type": "dynamicToolCall", "tool": "other"}, "dynamicToolCall"),
    ):
        fake = FakeCodex(notifications=[{"method": "item/started", "params": {"threadId": "thread-1", "item": item}}])
        assert refusal(codex_provider(chatgpt, fake, f"forbidden-{kind}")) == (
            f"Codex started a {kind} step, which Drishti does not allow; the step was stopped"
        )


def test_a_codex_approval_request_is_answered_with_a_refusal(chatgpt: Any) -> None:
    for method, decision in (
        ("item/commandExecution/requestApproval", "cancel"),
        ("item/fileChange/requestApproval", "cancel"),
        ("execCommandApproval", "abort"),
        ("applyPatchApproval", "abort"),
    ):
        fake = FakeCodex(notifications=[{"method": method, "id": 3, "params": {"threadId": "thread-1"}}])
        assert refusal(codex_provider(chatgpt, fake, f"approval-{method}")) == (
            f"Codex asked for {method}, which Drishti does not allow; the step was stopped"
        )
        assert fake.answers[-1] == {"id": 3, "result": {"decision": decision}}


def test_a_codex_turn_that_failed_says_why(chatgpt: Any) -> None:
    fake = FakeCodex(
        notifications=[
            {
                "method": "turn/completed",
                "params": {"threadId": "thread-1", "turn": {"status": "failed", "error": {"message": "boom"}}},
            },
        ]
    )
    assert refusal(codex_provider(chatgpt, fake, "failed")) == "Codex turn failed: boom"


def test_a_codex_error_notice_stops_the_turn_unless_it_will_retry(chatgpt: Any) -> None:
    fake = FakeCodex(
        notifications=[
            {"method": "error", "params": {"threadId": "thread-1", "willRetry": True, "error": {"message": "again"}}},
            {"method": "error", "params": {"threadId": "thread-1", "error": {"message": "nope"}}},
        ]
    )
    assert refusal(codex_provider(chatgpt, fake, "error")) == "Codex error: nope"


def test_a_codex_that_stops_mid_turn_says_so(chatgpt: Any) -> None:
    fake = FakeCodex(notifications=[None])
    # The binary is named, because "it stopped" without saying which process is a
    # sentence a person cannot act on.
    assert refusal(codex_provider(chatgpt, fake, "stopped")) == (
        "the Codex CLI at codex stopped mid-turn"
    )
    fake = FakeCodex(notifications=[None])
    fake.stderr = "last words"
    assert refusal(codex_provider(chatgpt, fake, "stopped-with-stderr")) == (
        "the Codex CLI at codex stopped mid-turn: last words"
    )


def test_a_codex_turn_that_never_finishes_times_out(chatgpt: Any) -> None:
    fake = FakeCodex(notifications=[])
    assert refusal(codex_provider(chatgpt, fake, "slow", turn_timeout_s=0.01)) == (
        "the Codex turn took longer than 0 s"
    )


def test_a_codex_that_is_not_signed_in_is_refused_before_any_thread(chatgpt: Any) -> None:
    fake = FakeCodex(signed_in=False)
    assert refusal(codex_provider(chatgpt, fake, "signed-out")) == (
        "the Codex CLI is not signed in. Run `codex login` in Terminal and choose Sign in with ChatGPT."
    )
    assert not any(m.get("method") == "thread/start" for m in fake.sent)


def test_a_thread_with_no_id_is_refused(chatgpt: Any) -> None:
    fake = FakeCodex(thread={"thread": {}})
    assert refusal(codex_provider(chatgpt, fake, "no-thread")) == "Codex thread/start returned no thread id"


def test_a_named_model_and_effort_reach_the_thread(chatgpt: Any) -> None:
    fake = FakeCodex(
        notifications=[
            {"method": "turn/completed", "params": {"threadId": "thread-1", "turn": {"status": "completed"}}}
        ]
    )
    provider = codex_provider(chatgpt, fake, "named", model="gpt-5-codex", effort="high")
    assert collect(provider) == []
    assert provider.name == "chatgpt:gpt-5-codex"
    assert fake.asked("thread/start")["params"]["model"] == "gpt-5-codex"
    assert fake.asked("turn/start")["params"]["effort"] == "high"


def test_the_chatgpt_create_puts_its_work_folder_under_our_name() -> None:

    class Config:
        data_dir = ""
        codex_effort = "medium"

    chatgpt = mod("chatgpt")
    provider = chatgpt.create("", Config())
    assert provider.workdir == str(Path.home() / ".drishti" / "chatgpt-workdir")
    assert provider.effort == "medium"

    class Configured:
        data_dir = "/tmp/drishti-data"
        codex_effort = "low"

    assert chatgpt.create("gpt-5", Configured()).workdir == str(Path("/tmp/drishti-data") / "chatgpt-workdir")
