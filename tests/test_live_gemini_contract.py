"""The Gemini live backend: what it bills, what it refuses, and what it says when
there is no session.

The usage numbers decide what a live run costs, and the refusals are the only
thing between a missing key and a run that streams a screen to nobody.
"""

from __future__ import annotations

import asyncio

import pytest

from drishti.engine.live import gemini
from drishti.engine.provider.base import ProviderError


def backend(**kwargs: object) -> gemini.GeminiLiveBackend:
    base: dict[str, object] = {"api_key": "test-key"}
    base.update(kwargs)
    return gemini.GeminiLiveBackend(**base)  # type: ignore[arg-type]


def test_no_key_is_a_sentence_naming_the_variable() -> None:
    with pytest.raises(ProviderError) as caught:
        gemini.GeminiLiveBackend(api_key=None)
    assert "GEMINI_API_KEY" in str(caught.value)


def test_a_models_prefix_is_stripped_and_the_rate_is_one_frame_a_second() -> None:
    live = backend(model="models/gemini-4-live")
    assert live.model == "gemini-4-live"
    assert live.name == "gemini-live:gemini-4-live"
    assert live.max_fps == 1.0
    assert live.audio_rate == 16_000
    assert live.prefers_crops is False


def test_before_a_session_there_is_no_reconnect_and_no_idle_time() -> None:
    live = backend()
    assert live.reconnects == 0
    assert live.idle_s == 0.0


def test_audio_before_a_session_is_refused_rather_than_dropped() -> None:
    live = backend()
    with pytest.raises(ProviderError) as caught:
        asyncio.run(live.send_audio(b"\x00\x00" * 160, 16_000))
    assert "not connected" in str(caught.value)


def test_usage_counts_each_modality_separately() -> None:
    usage = gemini.usage_from(
        {
            "promptTokensDetails": [
                {"modality": "AUDIO", "tokenCount": 100},
                {"modality": "VIDEO", "tokenCount": 700},
                {"modality": "TEXT", "tokenCount": 30},
            ],
            "responseTokensDetails": [
                {"modality": "AUDIO", "tokenCount": 40},
                {"modality": "TEXT", "tokenCount": 5},
            ],
            "thoughtsTokenCount": 9,
        }
    )
    assert (usage.in_audio, usage.in_image, usage.in_text) == (100, 700, 30)
    assert (usage.out_audio, usage.out_text) == (40, 14)


def test_usage_falls_back_to_the_totals_when_the_breakdown_is_absent() -> None:
    usage = gemini.usage_from({"promptTokenCount": 500, "responseTokenCount": 12})
    assert (usage.in_audio, usage.in_image, usage.in_text) == (0, 0, 500)
    assert (usage.out_audio, usage.out_text) == (0, 12)


def test_usage_of_an_empty_reply_is_zero_and_not_an_error() -> None:
    usage = gemini.usage_from({})
    assert (usage.in_text, usage.out_text, usage.in_audio, usage.out_audio) == (0, 0, 0, 0)
