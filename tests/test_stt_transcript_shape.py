"""A successful transcription that says nothing usable, and what a person is told.

The speech call used to index the response directly. A proxy's error page, a captive
portal, a server answering a different API, or a body that is a list all arrived as a
200 and left a library exception - "Expecting value: line 1 column 1", "list object has
no attribute get" - which names no provider and tells nobody what to do.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from drishti.audio import stt


def response(body: bytes, status: int = 200) -> httpx.Response:
    return httpx.Response(status, content=body)


def test_a_transcript_object_is_read_and_stripped() -> None:
    assert stt.transcript_text(response(b'{"text": "  hello there  "}'), who="openai:whisper") == "hello there"


def test_no_text_field_is_silence_not_a_crash() -> None:
    assert stt.transcript_text(response(b"{}"), who="openai:whisper") == ""


def test_a_body_that_is_not_json_names_the_provider_and_the_status() -> None:
    with pytest.raises(RuntimeError) as caught:
        stt.transcript_text(response(b"<html>sign in</html>"), who="openai:whisper")
    message = str(caught.value)
    assert "openai:whisper" in message
    assert "not JSON" in message
    assert "no words were heard" in message


def test_a_body_that_is_a_list_is_named_as_a_list() -> None:
    with pytest.raises(RuntimeError) as caught:
        stt.transcript_text(response(b'[{"text": "hi"}]'), who="deepseek:asr")
    assert "list" in str(caught.value)
    assert "deepseek:asr" in str(caught.value)


def test_a_text_field_that_is_not_text_is_named() -> None:
    with pytest.raises(RuntimeError) as caught:
        stt.transcript_text(response(b'{"text": 42}'), who="openai:whisper")
    assert "int" in str(caught.value)


def test_gemini_reads_its_own_shape_and_names_itself_when_it_cannot(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Gemini path had the same fault with a different body shape."""

    def wire(body: bytes) -> None:
        def build(base_url: str = "") -> httpx.AsyncClient:
            return httpx.AsyncClient(transport=httpx.MockTransport(lambda request: response(body)))

        monkeypatch.setattr(stt, "client", build)

    backend = stt.make_stt("gemini:gemini-3-flash", _config())
    wire(b'{"candidates": [{"content": {"parts": [{"text": "hello"}]}}]}')
    assert asyncio.run(backend.transcribe(b"\x00\x00" * 8000, 16000)) == "hello"

    wire(b"<html>nope</html>")
    with pytest.raises(RuntimeError) as caught:
        asyncio.run(backend.transcribe(b"\x00\x00" * 8000, 16000))
    assert "gemini:gemini-3-flash" in str(caught.value)
    assert "not JSON" in str(caught.value)


def _config() -> object:
    """The smallest config the speech factory needs: a key for Gemini and nothing else."""
    from types import SimpleNamespace

    return SimpleNamespace(
        api_key=lambda vendor: "test-key",
        base_url=lambda vendor: "https://generativelanguage.googleapis.com/v1beta",
        get=lambda name, default=None: default,
    )
