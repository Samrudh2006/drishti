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
HINDI = "इस विंडो को बंद करके सेटिंग्स खोलो"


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


# ---------------------------------------------------------------- holding the language
#
# Measured: a Telugu sentence re-captured through a rough channel was detected as
# Hindi at 0.378, and the router sent it to the Hindi model, which answered in
# Devanagari. A Telugu speaker reads that as the product being broken in Telugu.

LOW = ("hi", 0.378)


def _router(**kwargs):
    """A router whose tiers record which language they were asked for."""
    calls: list[tuple[str, str]] = []

    def swanada_tier(pcm, rate, language):
        calls.append(("swanada", language))
        return TELUGU if language == "te" else HINDI

    def whisper_tier(pcm, rate, language):
        calls.append(("whisper", language))
        return ENGLISH

    router = Router({"swanada": swanada_tier, "whisper": whisper_tier},
                    detector=lambda pcm, rate: LOW, **kwargs)
    return router, calls


def test_a_low_confidence_detection_does_not_move_the_session() -> None:
    router, calls = _router(preferred_language="te")
    first = router.transcribe(PCM)  # nothing held, 0.378 is not believed
    assert (first.language, first.tier) == ("te", "swanada"), first
    assert first.held is True
    second = router.transcribe(PCM)
    assert (second.language, second.tier) == ("te", "swanada"), second
    assert calls == [("swanada", "te"), ("swanada", "te")]


def test_the_first_utterance_uses_the_preferred_language_when_detection_is_unsure() -> None:
    router, _ = _router(preferred_language="te")
    routed = router.transcribe(PCM)
    assert routed.detected == "hi" and routed.confidence == 0.378
    assert routed.language == "te"
    assert "preferred" in routed.reason


def test_one_confident_english_sighting_does_not_switch_but_two_do() -> None:
    answers = [("te", 0.95), ("en", 0.95), ("en", 0.95)]
    calls: list[tuple[str, str]] = []

    def swanada_tier(pcm, rate, language):
        calls.append(("swanada", language))
        return TELUGU if language == "te" else HINDI

    def whisper_tier(pcm, rate, language):
        calls.append(("whisper", language))
        return ENGLISH

    router = Router({"swanada": swanada_tier, "whisper": whisper_tier},
                    detector=lambda pcm, rate: answers.pop(0))
    router.transcribe(PCM)                      # te, held
    held = router.transcribe(PCM)               # one English sighting: held
    switched = router.transcribe(PCM)           # second: switch
    assert held.language == "te" and held.tier == "swanada", held
    assert "one confident sighting" in held.reason, held.reason
    assert switched.language == "en" and switched.tier == "whisper", switched


def test_without_the_hold_a_low_confidence_detection_flips_the_language() -> None:
    """The behaviour the fix replaces, pinned so the reason for it stays visible."""
    router, calls = _router(min_confidence=0.0, switch_confidence=0.0, switch_streak=1)
    routed = router.transcribe(PCM)
    assert routed.language == "hi", routed
    assert calls == [("swanada", "hi")], calls


def test_a_very_confident_sighting_switches_at_once() -> None:
    """A person who really changes language should not have to say it twice."""
    answers = [("te", 0.97), ("en", 0.98)]

    def swanada_tier(pcm, rate, language):
        return TELUGU if language == "te" else HINDI

    router = Router({"swanada": swanada_tier, "whisper": lambda pcm, rate, language: ENGLISH},
                    detector=lambda pcm, rate: answers.pop(0))
    router.transcribe(PCM)
    switched = router.transcribe(PCM)
    assert switched.language == "en" and switched.tier == "whisper", switched
    assert "switched at" in switched.reason, switched.reason


# ---------------------------------------------------------------- the shipped order
#
# Measured 18 Dec 2026 on 30 FLEURS Telugu sentences (evals/stt/RESULTS.md):
# whisper-small WER 0.87-0.96 at RTF 7-8 and answering in Arabic/Devanagari,
# Swanada Telugu WER 0.102 at RTF 0.08. The order below is what the measurement
# bought: Telugu goes to the tier that can hear it, and the other two languages
# keep the tier they shipped with.


def test_telugu_takes_the_indic_tier_first() -> None:
    router = Router({"swanada": lambda pcm, rate, lang: TELUGU,
                     "whisper": lambda pcm, rate, lang: ENGLISH},
                    detector=lambda pcm, rate: ("te", 0.92))
    assert router.order("te") == ("swanada", "whisper")
    routed = router.transcribe(PCM)
    assert (routed.language, routed.tier) == ("te", "swanada"), routed


def test_hindi_takes_the_indic_tier_first_too() -> None:
    """Measured on 18 Dec 2026, 30 Hindi clips: whisper-small WER 0.3755, Swanada
    Hindi 0.0693 on the same audio (evals/stt/RESULTS.md)."""
    router = Router({}, detector=lambda pcm, rate: ("", 0.0))
    assert router.order("hi") == ("swanada", "whisper")


@pytest.mark.parametrize("language", ["en", "fr", ""])
def test_english_and_unknown_languages_keep_whisper_first(language: str) -> None:
    """English is left on the path it shipped with, and a language nobody
    detected falls to the model that covers 99 of them."""
    router = Router({}, detector=lambda pcm, rate: ("", 0.0))
    assert router.order(language) == ("whisper", "swanada")


def test_the_shipped_session_wires_a_fetcher_for_the_indic_model(monkeypatch) -> None:
    """Without this the tier answers "this build cannot download it" forever.

    Measured on the shipped path before the fix: `Downloads(say=...)` was built
    with no `stream`, so `request("te")` set FAILED and said the unwired line,
    and every Telugu utterance went to whisper, which cannot hear it.
    """
    from drishti.session_build import _chain_backend

    monkeypatch.setenv("DRISHTI_PREFETCH", "")

    class Whisper:
        def transcribe(self, pcm, rate, final=True, language=""):
            return ""

    backend = _chain_backend(Whisper(), say=lambda line: None)
    assert backend.router.downloads.stream is not None


def test_the_cli_offers_the_indic_models() -> None:
    """A model nobody can install before the first utterance is a first-utterance wait."""
    from drishti import cli

    args = cli.build_parser().parse_args(["speech-model", "status", "swanada:te"])
    assert args.model == "swanada:te" and args.action == "status"


def test_the_chain_is_on_by_default_and_the_opt_out_is_one_value() -> None:
    from drishti.session_build import chain_enabled

    assert chain_enabled({}) is True
    assert chain_enabled({"DRISHTI_STT_CHAIN": "1"}) is True
    assert chain_enabled({"DRISHTI_STT_CHAIN": "0"}) is False
