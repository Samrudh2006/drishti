"""Every detected language has to answer, including the ones with no weights.

The failure these guard was measured on a real English recording through the
shipped code: `Router.transcribe()` asked `downloads.ready("en")`, which reached
`swanada.installed("en")`, which did `WEIGHTS["en"]` and raised KeyError. The
streaming transcriber catches backend exceptions by design, so the utterance
produced no transcript and no error - the person was told "I did not catch that"
and nothing said why.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti.voice import swanada
from drishti.voice.chain import Router
from drishti.voice.models import Downloads

# Half a second of 16 kHz PCM: enough for the chain's word-rate check to have a
# duration to judge, short enough that no test waits on anything.
PCM = b"\x00\x00" * 8000
ENGLISH = "Open the settings window and close this one"
TELUGU = "ఈ ఫైల్ ను డౌన్లోడ్ చేసి డెస్క్టాప్ కు మూవ్ చేయి"


def test_english_is_routed_and_transcribed_with_the_shipped_registry() -> None:
    """No weights for English, a fetcher present, an English utterance: text, no raise."""
    calls: list[str] = []
    downloads = Downloads(say=lambda line: None, stream=lambda remote: iter(()))
    router = Router(
        {
            "swanada": lambda pcm, rate, lang: calls.append("swanada") or TELUGU,
            "whisper": lambda pcm, rate, lang: calls.append("whisper") or ENGLISH,
        },
        detector=lambda pcm, rate: ("en", 0.98),
        downloads=downloads,
    )
    routed = router.transcribe(PCM)  # KeyError: 'en' before the fix
    assert routed.tier == "whisper", routed.tier
    assert routed.text == ENGLISH
    assert calls == ["whisper"], calls


def test_a_language_with_no_weights_says_nothing_about_a_model() -> None:
    """English has no model to fetch, so the person must not be told one is coming."""
    said: list[str] = []
    downloads = Downloads(say=said.append, stream=None)
    router = Router(
        {"whisper": lambda pcm, rate, lang: ENGLISH},
        detector=lambda pcm, rate: ("en", 0.98),
        downloads=downloads,
    )
    routed = router.transcribe(PCM)
    assert routed.text == ENGLISH, "the utterance produced nothing"
    assert said == [], f"a language with no model was announced: {said}"


def test_telugu_without_a_fetcher_says_its_sentence_once_and_still_transcribes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No model, no downloader: one true sentence, and the words still arrive."""
    monkeypatch.setattr(swanada, "models_root", lambda: tmp_path)
    said: list[str] = []
    downloads = Downloads(say=said.append, stream=None)
    router = Router(
        {"whisper": lambda pcm, rate, lang: TELUGU},
        detector=lambda pcm, rate: ("te", 0.95),
        downloads=downloads,
    )
    first = router.transcribe(PCM)
    second = router.transcribe(PCM)
    assert first.text and second.text, "the fallback tier produced nothing"
    assert said == [swanada.unwired_line("te")], said
