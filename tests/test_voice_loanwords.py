"""Loanwords: replaced only when the table knows them, never guessed.

Measured coverage on 20 synthesised developer sentences through the shipped te
model: 16 of 20 loanwords come back in Latin, and the four that do not are the ones
whose transcription is a plausible Telugu word of its own (ఫొందు, వెండు, సర్) or a
word the capture cut in half. Those stay in Telugu script on purpose.
"""

from __future__ import annotations

from drishti.voice.loanwords import SPELLINGS, restore


def test_a_known_spelling_becomes_latin_and_nothing_else_moves() -> None:
    said = "ఈ ఫైల్ ను డౌన్లోడ్ చేసి డెస్ టప్ కు మూవ్ చేయం"
    out, replaced = restore(said)
    assert out == "ఈ file ను download చేసి desktop కు move చేయం", out
    assert replaced == ["file", "download", "desktop", "move"], replaced


def test_a_two_token_spelling_is_one_word() -> None:
    out, _ = restore("ఈ ఫైల్ ను డౌన్ లోడ్ చేయండి")
    assert out == "ఈ file ను download చేయండి", out


def test_a_telugu_word_that_looks_like_a_loanword_is_not_rewritten() -> None:
    """సర్ came out of "search" once; it is also a Telugu word, so it is not in the table."""
    out, replaced = restore("ఇది సర్ చేయండి")
    assert out == "ఇది సర్ చేయండి", out
    assert replaced == []
    assert ("సర్",) not in SPELLINGS


def test_an_invisible_joiner_does_not_hide_a_known_word() -> None:
    out, _ = restore("డౌన్\u200cలోడ్ చేయండి")
    assert out == "download చేయండి", out


def test_the_chain_backend_puts_the_loanwords_back() -> None:
    from drishti.voice.chain import ChainBackend

    class Routerish:
        def transcribe(self, pcm, rate):
            from drishti.voice.chain import Routed

            return Routed(text="ఈ ఫైల్ ను డౌన్లోడ్ చేయి", tier="swanada", language="te",
                          detected="te", confidence=0.9)

    backend = ChainBackend(Routerish())  # type: ignore[arg-type]
    assert backend.transcribe(b"\x00\x00" * 8000) == "ఈ file ను download చేయి"
    assert backend.last_loanwords == ["file", "download"]


def test_prefetch_asks_for_telugu_and_skips_a_metered_connection(monkeypatch) -> None:
    from drishti.session_build import _prefetch

    asked: list[str] = []

    class Fake:
        def request(self, language: str) -> str:
            asked.append(language)
            return "downloading"

    monkeypatch.delenv("DRISHTI_METERED", raising=False)
    monkeypatch.delenv("DRISHTI_PREFETCH", raising=False)
    _prefetch(Fake())
    assert asked == ["te"], asked
    asked.clear()
    monkeypatch.setenv("DRISHTI_METERED", "1")
    _prefetch(Fake())
    assert asked == [], "a metered connection was fetched from anyway"
    asked.clear()
    monkeypatch.setenv("DRISHTI_METERED", "0")
    monkeypatch.setenv("DRISHTI_PREFETCH", "")
    _prefetch(Fake())
    assert asked == [], "prefetch ran with the language switched off"
