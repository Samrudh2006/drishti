"""Priming the transcriber for speech that mixes Telugu and English.

The shipped recogniser is a cloud model that returns text and nothing else, so
the only lever for a code-mixed sentence is the prompt the API accepts. It is sent
only when it is configured: an empty setting sends nothing, so a user who never
touches it sees exactly the behaviour upstream has.
"""

from __future__ import annotations


import pytest
from typing import Any

from drishti.audio.stt import make_stt
from drishti.config import Config

SPEC = "openai:gpt-4o-mini-transcribe"


@pytest.fixture(autouse=True)
def _a_key_in_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key for the duration of one test, and gone afterwards.

    This was `os.environ[key_env] = "sk-test"` inside a helper with no teardown, so every
    test after it in the same process saw a key it never asked for: run first,
    `tests/test_client_setup.py` failed 7 tests in that process and passed 45 alone. A
    check that reads something the run did not intend to give it.
    """
    key_env = (Config().key_envs.get("openai") or ["OPENAI_API_KEY"])[0]
    monkeypatch.setenv(key_env, "sk-test")


def _config(**kwargs: Any) -> Config:
    """A config with a key in the environment, which is the only place keys live."""
    return Config(stt=SPEC, **kwargs)


def test_a_configured_prompt_is_sent_with_the_audio() -> None:
    form = make_stt(SPEC, _config(stt_prompt="Telugu and English mixed")).form()
    assert form["prompt"] == "Telugu and English mixed"
    assert form["model"] == "gpt-4o-mini-transcribe"


def test_without_a_prompt_nothing_extra_is_sent() -> None:
    form = make_stt(SPEC, _config()).form()
    assert "prompt" not in form
    assert form == {"model": "gpt-4o-mini-transcribe", "response_format": "json"}


def test_the_language_still_goes_only_when_it_is_set() -> None:
    assert "language" not in make_stt(SPEC, _config()).form()
    assert make_stt(SPEC, _config(stt_language="te")).form()["language"] == "te"


def test_the_prompt_and_the_language_travel_together() -> None:
    form = make_stt(SPEC, _config(stt_language="te", stt_prompt="open chey, close chey")).form()
    assert form["language"] == "te"
    assert form["prompt"] == "open chey, close chey"
