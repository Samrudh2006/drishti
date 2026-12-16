"""The path he actually uses: audio bytes in, a task out, through the real client.

The shipped recogniser is a cloud transcription model, so this test puts a real
HTTP endpoint in its place - a local one that answers the transcription API and
records exactly what was sent - and drives the real session over the real
protocol. No network, no model, no mock of our own code: the chain under test is
the chain that ships.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from websockets.asyncio.server import serve

from drishti.harness import Harness
from vendored.config import DEFAULT_BASE_URLS, Config
from vendored.server import Hub


class Endpoint:
    """A transcription endpoint that answers with a fixed transcript and remembers the request."""

    def __init__(self, text: str = "open chrome", status: int = 200) -> None:
        self.text = text
        self.status = status
        self.bodies: list[bytes] = []
        self.paths: list[str] = []

    def fields(self, index: int = -1) -> dict[str, str]:
        """The multipart form fields of one request, as a dict."""
        body = self.bodies[index]
        out: dict[str, str] = {}
        for match in re.finditer(rb'name="([^"]+)"\r\n\r\n(.*?)\r\n--', body, re.DOTALL):
            out[match.group(1).decode()] = match.group(2).decode("utf-8", "replace")
        return out


def serve_endpoint(endpoint: Endpoint) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - http.server's name
            length = int(self.headers.get("content-length") or 0)
            endpoint.bodies.append(self.rfile.read(length))
            endpoint.paths.append(self.path)
            payload = json.dumps({"text": endpoint.text}).encode()
            self.send_response(endpoint.status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def speech(ms: int = 400, rate: int = 24000) -> bytes:
    """A tone loud enough to count as speech, as 16-bit little-endian PCM."""
    count = int(rate * ms / 1000)
    return b"".join(struct.pack("<h", int(4000 * math.sin(2 * math.pi * 220 * i / rate))) for i in range(count))


def brain(tmp_path: Path, base_url: str, **extra: Any) -> Hub:
    urls = dict(DEFAULT_BASE_URLS)
    urls["openai"] = base_url
    config = Config(
        provider="fake:demo",
        decider="fake",
        data_dir=str(tmp_path),
        stt="openai:gpt-4o-mini-transcribe",
        base_urls=urls,
        **extra,
    )
    return Hub(config)


def drive(hub: Hub, tmp_path: Path, pcm: bytes | None) -> Any:
    async def run() -> Any:
        async with serve(hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
            port = server.sockets[0].getsockname()[1]
            harness = Harness(f"ws://127.0.0.1:{port}/v1/session", mode="dry-run")
            await harness.open()
            try:
                await harness.frame()
                if pcm is not None:
                    await harness.audio(pcm)
                    await harness.audio_end()
                await harness.pump(
                    seconds=15.0,
                    stop_when=lambda r: bool(r.tasks) or bool(r.errors),
                )
            finally:
                await harness.close()
            return harness.result

    return asyncio.run(run())


def test_audio_becomes_a_task_through_the_real_transcription_client(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    endpoint = Endpoint("open chrome")
    server, url = serve_endpoint(endpoint)
    try:
        hub = brain(tmp_path, url, stt_language="te", stt_prompt="open chey, close chey")
        result = drive(hub, tmp_path, speech())
        assert endpoint.bodies, "nothing was sent to the transcription endpoint"
        assert endpoint.paths[0].endswith("/audio/transcriptions"), endpoint.paths
        fields = endpoint.fields()
        assert fields.get("model") == "gpt-4o-mini-transcribe", fields
        assert fields.get("language") == "te", fields
        assert fields.get("prompt") == "open chey, close chey", fields
        titles = [str(task.get("title")) for task in result.tasks]
        assert any("open chrome" in title for title in titles), f"the transcript did not become a task: {result.states}"
    finally:
        server.shutdown()


def test_a_transcription_failure_reaches_the_user(tmp_path: Path, monkeypatch: Any) -> None:
    """A recogniser that fails must say so, not leave an empty plan behind."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    endpoint = Endpoint(status=500)
    server, url = serve_endpoint(endpoint)
    try:
        result = drive(brain(tmp_path, url), tmp_path, speech())
        assert result.errors, f"a failed transcription produced no error at all: {result.states}"
        message = " ".join(str(item.get("message", "")) for item in result.errors)
        assert message.strip(), result.errors
        assert not result.tasks, f"a failed transcription still started a task: {result.states}"
    finally:
        server.shutdown()


def test_silence_never_reaches_the_service(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    endpoint = Endpoint()
    server, url = serve_endpoint(endpoint)
    try:
        result = drive(brain(tmp_path, url), tmp_path, b"\x00\x00" * 24000)
        assert endpoint.bodies == [], "silence was sent to a cloud transcription service"
        assert any("speech" in str(item.get("message", "")).lower() for item in result.errors), result.errors
    finally:
        server.shutdown()
