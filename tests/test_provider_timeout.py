"""The read timeout belongs to the config, not to a constant in the HTTP layer.

Measured on a real laptop (7.81 GB RAM, Intel UHD graphics, no dedicated VRAM, so 100%
CPU; Ollama 0.40.25, qwen3-vl:2b at 2.0 GB): a one-token text warmup took 45.26 s, and
the first planning call never finished. The run died at 60.824 s with "localhost stopped
answering", with `model_call_timeout_s` set to 300.0 and `model_first_token_s` to 300.0,
and again at 60.939 s with the default config. Two configs, the same wall at ~60.8 s:
the ceiling was `_http.DEFAULT_TIMEOUT`'s 60 s read, which nothing connected to the
config, while the adapter enforced its own configured deadline above it and never got
the chance to fire.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.engine.provider import _http


class Slow:
    """A real local server that answers after `seconds`, so a read timeout can fire.

    A MockTransport cannot test this: timeouts are enforced by the connection, and a
    mock hands back a response without one.
    """

    def __init__(self, seconds: float) -> None:
        import http.server
        import threading

        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - the name http.server calls
                import json as _json
                import time as _time

                _time.sleep(outer.seconds)
                body = _json.dumps({"ok": True}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        self.seconds = seconds
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture(autouse=True)
def restore_timeout() -> Any:
    before = _http.READ_TIMEOUT_S
    yield
    _http.set_read_timeout(before)


def test_the_configured_read_timeout_is_the_one_in_the_request() -> None:
    _http.set_read_timeout(300.0)
    assert _http.timeout_now().read == 300.0
    _http.set_read_timeout(12.5)
    assert _http.timeout_now().read == 12.5


def test_a_missing_or_nonsense_value_leaves_the_default() -> None:
    _http.set_read_timeout(300.0)
    for value in (None, 0, -1, "soon"):
        _http.set_read_timeout(value)  # type: ignore[arg-type]
        assert _http.READ_TIMEOUT_S == 300.0, value


def test_an_absurdly_small_timeout_fires_and_a_configured_large_one_does_not() -> None:
    """The value that fires is the one set here, not a constant under it."""
    server = Slow(0.3)
    try:

        async def call() -> dict[str, Any]:
            return await _http.post_json(
                f"{server.url}/v1/chat/completions",
                headers={},
                payload={},
                base_url=server.url,
                provider="ollama",
                model="qwen3-vl:2b",
            )

        _http.set_read_timeout(0.05)
        with pytest.raises(_http.ProviderError) as caught:
            asyncio.run(call())
        # The same sentence the real run printed at 60.824 s. It is a read timeout, and
        # the number that produced it is the one set above.
        assert "stopped answering" in str(caught.value).lower(), caught.value

        _http.set_read_timeout(5.0)
        assert asyncio.run(call()) == {"ok": True}
    finally:
        server.close()
        asyncio.run(_http.aclose_all())


def test_building_a_provider_hands_the_config_timeout_to_the_http_layer() -> None:
    """The one door every adapter comes through must carry the number.

    Without this the setting is read, validated, and never reaches the request: the
    adapter enforces its own deadline above a connection that dies at 60 s.
    """
    from drishti.config import Config
    from drishti.engine.provider import get_provider

    _http.set_read_timeout(1.0)
    config = Config()
    config.model_call_timeout_s = 300.0
    get_provider("fake:test", config)
    assert _http.READ_TIMEOUT_S == 300.0, "the config's timeout never reached the HTTP layer"


def test_the_ollama_adapter_reads_with_the_configured_timeout() -> None:
    """The adapter a local install actually runs had the same hole as the shared one.

    It streamed through the pooled client with no timeout of its own, so it took the
    hardcoded 60 s read: exactly the run that died at 60.824 s on the laptop, with
    `ollama:qwen3-vl:2b` and `model_call_timeout_s = 300`.
    """
    from drishti.config import Config
    from drishti.engine.provider import get_provider
    from drishti.engine.provider.base import Message

    server = Slow(0.3)
    try:
        _http.set_read_timeout(5.0)
        config = Config()
        config.model_call_timeout_s = 5.0
        provider = get_provider("ollama:test-model", config)
        provider.root = server.url  # type: ignore[attr-defined]

        async def first_line() -> str:
            stream = provider.stream([Message(role="user", content="hi")])
            async for chunk in stream:
                return chunk
            return ""

        # A 5 s read waits for the 0.3 s answer. The server's body is not the ollama
        # shape, so the adapter refuses it - the point is WHICH sentence comes back:
        # with 5 s it is the adapter's own complaint, with 0.05 s it is the timeout.
        _http.set_read_timeout(5.0)
        with pytest.raises(_http.ProviderError) as patient:
            asyncio.run(first_line())
        assert "did not answer" not in str(patient.value), patient.value

        _http.set_read_timeout(0.05)
        with pytest.raises(_http.ProviderError) as hurried:
            asyncio.run(first_line())
        # This adapter's own sentence for a read that never came back.
        assert "did not answer" in str(hurried.value), hurried.value
    finally:
        server.close()
        asyncio.run(_http.aclose_all())
