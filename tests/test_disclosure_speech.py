"""Speech: the microphone going in, and the sentence coming out.

Two fields, two directions, and the rule a person most needs: the microphone is
recorded only while the hold key is down or Live mode is on. An on-device recogniser
is named as this machine, and an unset voice is not a line at all.
"""

from __future__ import annotations

from drishti.config import Config
from drishti.disclosure import ROLES, on_this_machine, services, text, unclaimed


def test_every_speech_field_has_a_role() -> None:
    assert unclaimed("speech") == []


def test_a_speech_field_that_loses_its_role_fails_here(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import drishti.disclosure as disclosure

    monkeypatch.delitem(disclosure.ROLES, "stt")
    assert disclosure.unclaimed("speech") == ["stt"]


def test_speech_to_text_receives_the_microphone_audio() -> None:
    assert ROLES["stt"] == ("speech to text", "your microphone audio, until you stop talking")


def test_the_voice_receives_the_sentence_it_says() -> None:
    assert ROLES["status_tts"] == ("voice", "the sentence it says out loud")


def test_an_on_device_recogniser_stays_on_this_machine_and_says_so() -> None:
    config = Config()
    config.stt = "whisper-local"
    assert on_this_machine(config.stt) is True
    body = text(config)
    assert "speech to text -> this machine" in body, body


def test_an_unset_voice_is_not_a_line() -> None:
    config = Config()
    config.status_tts = None
    assert all("none" not in service.line() for service in services(config))
    assert "voice ->" not in text(config)


def test_the_microphone_rule_is_in_the_words() -> None:
    assert "Your microphone is recorded only while you hold the key" in text(Config())
