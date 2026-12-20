"""Speech to text: the spec to a backend, and the refusals around it.

The interesting part of this module is not the HTTP call, it is which backend a
spec picks, what it does with a language code, and the checks that stop audio
leaving the machine when the user asked for it to stay.

The module is named once, so pointing STT at our module runs the same tests.
"""

from __future__ import annotations

import importlib
import io
import os
import wave
from typing import Any

import pytest

STT = os.environ.get("DRISHTI_STT_MODULE", "drishti.audio.stt")


def stt() -> Any:
    return importlib.import_module(STT)


def config(**over: Any) -> Any:
    from drishti.config import Config

    return Config(**over)


# ------------------------------------------------------------------ language


@pytest.mark.parametrize(
    ("code", "base"),
    [
        ("es", "es"),
        ("ES", "es"),
        (" pt-BR ", "pt"),
        ("pt_BR", "pt"),
        ("zh-Hans-CN", "zh"),
        ("", ""),
        (None, ""),
        ("auto", ""),
        ("detect", ""),
        ("AUTO", ""),
    ],
)
def test_a_language_code_is_reduced_to_its_base(code: str | None, base: str) -> None:
    assert stt().normalize_language(code) == base


@pytest.mark.parametrize("code", ["english", "e", "xx1", "12", "es!"])
def test_something_that_is_not_a_language_code_is_refused(code: str) -> None:
    with pytest.raises(ValueError) as caught:
        stt().normalize_language(code)
    assert "use an ISO 639-1 code such as es, fr or pt-BR, or auto" in str(caught.value)


def test_a_language_has_a_name_for_the_planner() -> None:
    assert stt().language_name("es") == "Spanish"
    assert stt().language_name("pt-BR") == "Portuguese"
    assert stt().language_name("te") == "Telugu"
    assert stt().language_name("hi") == "Hindi"
    assert stt().language_name("xx") == "xx", "a code with no name is still passed through as itself"
    assert stt().language_name("") == ""


# -------------------------------------------------------------------- audio


def test_pcm_becomes_a_playable_wav() -> None:
    pcm = b"\x00\x01" * 800
    data = stt().pcm_to_wav(pcm, 16000)
    with wave.open(io.BytesIO(data), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000)
        assert w.readframes(w.getnframes()) == pcm


def test_the_length_of_sixteen_bit_mono_audio() -> None:
    assert stt().pcm_seconds(b"\x00\x00" * 16000, 16000) == 1.0
    assert stt().pcm_seconds(b"", 16000) == 0.0
    assert stt().pcm_seconds(b"\x00\x00", 0) == 0.0


def test_audio_that_is_too_long_says_how_long_it_was() -> None:
    error = stt().AudioTooLong("DeepSeek", 120.4, 120.0)
    assert str(error) == ("DeepSeek speech-to-text takes at most 120 s at a time; this was 121 s, so nothing was sent")
    assert (error.vendor_label, error.seconds, error.limit_s) == ("DeepSeek", 120.4, 120.0)


# --------------------------------------------------------------------- keys


def test_a_missing_key_says_which_vendor_in_the_users_words() -> None:
    error = stt().MissingSTTKey("openai:gpt-4o-mini-transcribe")
    assert str(error) == "no API key for STT openai:gpt-4o-mini-transcribe"
    assert error.vendor_label == "OpenAI"


def test_a_vendor_with_no_friendly_name_is_named_as_it_is() -> None:
    assert stt().MissingSTTKey("mystery:m").vendor_label == "mystery"


def test_a_backend_that_would_refuse_every_utterance_can_be_spotted_first() -> None:
    class Keyless:
        key_missing = False

    class Missing:
        key_missing = True

    assert stt().missing_key(Missing()) is True
    assert stt().missing_key(Keyless()) is False
    assert stt().missing_key(object()) is False
    assert stt().missing_key(None) is False


# ------------------------------------------------------------ staying local


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:8178/v1", "http://127.0.0.1:8178/v1/", "https://127.0.0.1:8178/v1", "http://[::1]:8178/v1"],
)
def test_a_loopback_speech_url_is_kept_without_its_trailing_slash(url: str) -> None:
    assert stt().loopback_url(url) == url.rstrip("/")


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://localhost:8178/v1", "must listen on 127.0.0.1 (this Mac only), got host 'localhost'"),
        ("http://10.0.0.5:8178/v1", "must listen on 127.0.0.1"),
        ("ftp://127.0.0.1/v1", "must be http://127.0.0.1:PORT/v1"),
        ("http://user:pw@127.0.0.1:8178/v1", "must not carry a user name or password"),
    ],
)
def test_audio_never_goes_off_the_machine(url: str, message: str) -> None:
    with pytest.raises(stt().LocalURLError) as caught:
        stt().loopback_url(url)
    assert message in str(caught.value)


def test_a_name_is_not_trusted_where_an_address_is_required() -> None:
    """localhost could be pointed anywhere in a hosts file; only a literal
    address counts as this machine."""
    with pytest.raises(stt().LocalURLError):
        stt().loopback_url("http://localhost:8178/v1")


def test_which_speech_setups_keep_the_audio_on_this_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    # The answer follows the recogniser that will answer, so a machine that has fetched
    # the 186 MB Telugu model would answer "local" for a keyless config here. That is
    # the rule (tests/test_voice_without_a_key_indic.py holds it); this test is about
    # the configured vendor, so it says there is no Indic model on this machine.
    from types import SimpleNamespace

    monkeypatch.setattr(stt(), "_indic", lambda: SimpleNamespace(WEIGHTS={}, installed=lambda _language: False))
    assert stt().voice_stays_local(config(stt="whisper-local")) is True
    assert stt().voice_stays_local(config(stt="whisper-local:small")) is True
    assert stt().voice_stays_local(config(stt="parakeet:v3")) is True
    assert stt().voice_stays_local(config(stt="openai:gpt-4o-mini-transcribe")) is False
    assert stt().voice_stays_local(config(stt="gemini:gemini-3-flash")) is False


# ------------------------------------------------------------- which backend


def test_a_scripted_backend_reads_back_what_it_was_given() -> None:
    backend = stt().make_stt("fake:hello there world", config())
    assert backend.name == "fake"
    import asyncio

    assert asyncio.run(backend.transcribe(b"\x00\x00" * 8000, 16000)) == "hello", "0.5 s of audio, one word"
    assert backend.calls == 1


def test_a_fake_backend_grows_with_the_audio_like_a_recogniser() -> None:
    import asyncio

    backend = stt().make_stt("fake:one two three four", config())
    short = asyncio.run(backend.transcribe(b"\x00\x00" * 1600, 16000))  # 0.1 s
    long = asyncio.run(backend.transcribe(b"\x00\x00" * 16000, 16000))  # 1 s
    assert short == "one"
    assert long == "one two three"


def test_the_openai_vendors_take_their_key_and_base_url_from_the_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123456")
    backend = stt().make_stt("openai:gpt-4o-mini-transcribe", config(stt_language="es", stt_prompt="Drishti, ok"))
    assert (backend.name, backend.language, backend.prompt) == ("openai:gpt-4o-mini-transcribe", "es", "Drishti, ok")
    assert backend.key_missing is False
    assert backend._key == "sk-test-123456"


def test_a_vendor_with_no_key_says_so_before_it_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    backend = stt().make_stt("openai:gpt-4o-mini-transcribe", config())
    assert stt().missing_key(backend) is True


def test_the_local_whisper_backend_reads_the_url_it_was_given() -> None:
    backend = stt().make_stt("whisper-local", config())
    assert backend.name == "whisper-local:whisper-1"
    assert backend.base_url == "http://127.0.0.1:8178/v1"


def test_deepseek_speaks_its_own_endpoint() -> None:
    backend = stt().make_stt("deepseek:asr", config())
    assert backend.name == "deepseek:asr"
    assert backend.MAX_SECONDS == 120.0


def test_a_spec_nobody_recognises_is_refused() -> None:
    with pytest.raises(ValueError) as caught:
        stt().make_stt("nobody:model", config())
    assert str(caught.value) == "unknown STT 'nobody:model'"


def test_the_vendors_that_run_without_a_key_are_named() -> None:
    assert stt().KEYLESS_VENDORS == {"openai-compatible"}
    assert stt().LOCAL_VENDOR == "whisper-local"
    assert stt().LOCAL_RATE == 16000
    assert stt().LOCAL_DEFAULT_MODEL == "whisper-1"
    assert stt().VENDOR_LABELS["gemini"] == "Gemini"
