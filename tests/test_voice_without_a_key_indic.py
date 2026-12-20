"""A machine that has the Telugu model hears Telugu, with no key and nothing set.

The client's own audio path is what found this. A FLEURS Telugu clip read through
the microphone's pump and sent as `Client.audio` frames to a real brain, on the
config a fresh install has, answered:

    No key for speech to text openai:gpt-4o-mini-transcribe. Two ways need no key:
    install a speech model on this machine (`drishti speech-model install parakeet:v3`) ...

and never listened, with the 186 MB Telugu model sitting on the disk. The recogniser
was not the problem: the same clip with `stt = swanada:te` came back word for word,
17 of 17 words. So the defect is the rule that decides who answers, and these tests
hold the fixed rule:

* the language named in the config decides - Telugu and Hindi go to the Indic tier
  the product ships for them, not to whisper-small, which was measured wrong there;
* a machine with no language set and no other local model uses the model the brain
  already prefetched, because answering with it beats refusing to listen;
* a keyed recogniser with a key is never replaced, and a language the Indic tier has
  no model for does not silently become Telugu.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from drishti.audio import local_speech, stt
from drishti.config import Config


def indic(installed: tuple[str, ...] = ("te",)) -> Any:
    """The Indic tier, as choose_spec sees it: two languages, some of them on disk."""
    return SimpleNamespace(WEIGHTS={"te": object(), "hi": object()}, installed=lambda language: language in installed)


def nothing_else(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(local_speech, "runtime_available", lambda: False)


def test_the_named_language_telugu_is_answered_by_the_telugu_model(monkeypatch: pytest.MonkeyPatch) -> None:
    nothing_else(monkeypatch)
    monkeypatch.setattr(stt, "_indic", lambda: indic())
    cfg = Config(stt_language="te")
    spec, note = stt.choose_spec(cfg)
    assert spec == "swanada:te", "the Telugu model is on the machine and was not used"
    assert "the speech model on this machine answers: swanada:te" in note
    # Named in the config, the tier keeps the microphone on this machine: live mode
    # streams audio to a cloud model, so it must be refused for an on-device one.
    assert stt.voice_stays_local(Config(stt="swanada:te")) is True


def test_hindi_gets_the_hindi_model_and_not_telugu(monkeypatch: pytest.MonkeyPatch) -> None:
    nothing_else(monkeypatch)
    monkeypatch.setattr(stt, "_indic", lambda: indic(installed=("te", "hi")))
    spec, _note = stt.choose_spec(Config(stt_language="hi"))
    assert spec == "swanada:hi"


def test_no_language_and_the_prefetched_telugu_model_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fresh install: no key, no language set, and the model the brain prefetched."""
    nothing_else(monkeypatch)
    monkeypatch.setattr(stt, "_indic", lambda: indic())
    spec, note = stt.choose_spec(Config())
    assert spec == "swanada:te"
    assert "swanada:te" in note


def test_a_language_the_indic_tier_cannot_hear_does_not_become_telugu(monkeypatch: pytest.MonkeyPatch) -> None:
    """English on a machine with only the Telugu model: refused, not mis-heard."""
    nothing_else(monkeypatch)
    monkeypatch.setattr(stt, "_indic", lambda: indic())
    spec, note = stt.choose_spec(Config(stt_language="en"))
    assert spec == "openai:gpt-4o-mini-transcribe"
    assert "No key for speech to text" in note


def test_the_telugu_model_wins_over_whisper_small_on_telugu(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both on the machine, the language named: the one measured right answers."""
    nothing_else(monkeypatch)
    monkeypatch.setattr(stt, "_indic", lambda: indic())
    monkeypatch.setattr(local_speech, "runtime_available", lambda: True)
    spec, _note = stt.choose_spec(Config(stt_language="te"), installed_models=("parakeet:v3",))
    assert spec == "swanada:te"


def test_a_key_is_never_replaced_by_a_model_on_the_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(stt, "_indic", lambda: indic())
    spec, note = stt.choose_spec(Config(stt_language="te"))
    assert spec == "openai:gpt-4o-mini-transcribe"
    assert note == ""
