"""Voice with no key: a recogniser on this machine, or a sentence naming both routes.

The headline interaction is "hold the keys and say what you want". With the named
recogniser keyed and no key, the run used to end before recording anything, while the
local recognisers in this tree were never offered. These tests hold the new order:
a speech model this brain runs itself when one is installed, the named recogniser
when its key is there, and a refusal that names both keyless routes when neither is.
"""

from __future__ import annotations

import pytest

from types import SimpleNamespace

from drishti.audio import local_speech, stt
from drishti.config import Config


def _no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    # A machine with no Indic model either: this file is about the refusal, and the
    # answer must not change because the developer running it has fetched 186 MB.
    monkeypatch.setattr(stt, "_indic", lambda: SimpleNamespace(WEIGHTS={}, installed=lambda _language: False))


def test_a_keyed_recogniser_with_a_key_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    spec, note = stt.choose_spec(Config())
    assert spec == "openai:gpt-4o-mini-transcribe"
    assert note == ""


def test_no_key_and_no_local_model_names_both_keyless_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_key(monkeypatch)
    monkeypatch.setattr(local_speech, "runtime_available", lambda: False)
    spec, note = stt.choose_spec(Config())
    assert spec == "openai:gpt-4o-mini-transcribe", "a recogniser that cannot answer was replaced by nothing"
    assert "No key for speech to text openai:gpt-4o-mini-transcribe" in note
    assert "drishti speech-model install parakeet:v3" in note
    assert "whisper-local" in note
    assert "typing still works" in note


def test_no_key_and_an_installed_speech_model_uses_it(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_key(monkeypatch)
    monkeypatch.setattr(local_speech, "runtime_available", lambda: True)
    monkeypatch.setattr(local_speech, "installed", lambda spec: spec == "parakeet:v3")
    spec, note = stt.choose_spec(Config())
    assert spec == "parakeet:v3"
    assert "the speech model on this machine answers: parakeet:v3" in note
    # And the app is told the voice stays on this machine, because it now does.
    assert stt.voice_stays_local(Config()) is True


def test_a_local_recogniser_named_in_config_is_used_as_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_key(monkeypatch)
    cfg = Config()
    cfg.stt = "whisper-local"
    assert stt.choose_spec(cfg) == ("whisper-local", "")
    assert stt.voice_stays_local(cfg) is True


def test_the_terminal_refuses_with_the_sentence_and_names_the_routes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`drishti run --voice` with no key still refuses - a live microphone would
    otherwise fail on every utterance - but the refusal names both keyless routes."""
    import asyncio

    from drishti import cli

    _no_key(monkeypatch)
    monkeypatch.setattr(local_speech, "runtime_available", lambda: False)
    cfg = Config()
    args = cli.build_parser().parse_args(["run", "--text", "hi", "--voice"])
    with pytest.raises(SystemExit) as caught:
        asyncio.run(cli._voice_start(args, cfg, None, None, lambda line: None))
    said = str(caught.value)
    assert "speech-model install" in said
    assert "whisper-local" in said
    assert "Nothing was recorded" in said
