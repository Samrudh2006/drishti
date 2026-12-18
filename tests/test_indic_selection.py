"""Selecting the on-device Indic tier by name, which nothing could do before.

The tier was reachable from `speech-model status|install` and from the router's own
tier order, and not from `--stt`, so a packaged build with the recogniser installed
and ready answered "unknown STT 'swanada:te'" to the one command a person would use.
"""

from __future__ import annotations

import asyncio
import types

import pytest

from drishti.audio import stt
from drishti.config import Config


def test_swanada_te_resolves_to_the_local_indic_tier() -> None:
    made = stt.make_stt("swanada:te", Config())
    assert isinstance(made, stt.IndicTranscription)
    assert made.name == "swanada:te"
    assert made.language == "te"


def test_swanada_hi_resolves_too() -> None:
    made = stt.make_stt("swanada:hi", Config())
    assert isinstance(made, stt.IndicTranscription)
    assert made.language == "hi"


def test_an_indic_language_the_tier_does_not_have_is_refused_in_words() -> None:
    with pytest.raises(ValueError, match=r"unknown STT 'swanada:xx'"):
        stt.make_stt("swanada:xx", Config())


def test_a_swanada_run_reaches_the_tier_and_not_the_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one that matters: the tier is called with the audio, in its language.

    A test that only asked whether the spec resolves would have passed on a build
    where the tier was never called - which is the shape of the gap this closes.
    """
    called: list[tuple[int, str]] = []

    class FakeTier:
        def __call__(self, pcm: bytes, rate: int, language: str = "") -> str:
            called.append((rate, language))
            return "నమస్తే"

    fake_module = types.SimpleNamespace(
        WEIGHTS=("te", "hi"), tier=staticmethod(lambda: FakeTier())
    )
    monkeypatch.setattr(stt, "_indic", lambda: fake_module)
    made = stt.make_stt("swanada:te", Config())
    heard = asyncio.run(made.transcribe(b"\x00\x00" * 160, 16000))
    assert heard == "నమస్తే"
    assert called == [(16000, "te")]
