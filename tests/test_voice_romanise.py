"""Tests for the romanisation layer: the spelling rules, the loanword hand-off, and
the one bug this module had on its first pass.

The first version lowercased ITRANS before replacing its vowels, and ITRANS writes the
short e as "è" - so the e was deleted and "chey" came out as "chy". test_short_e_survives
is that bug, written down so it cannot come back.
"""
from __future__ import annotations

import pytest

from drishti.voice import romanise


def test_short_e_survives():
    assert romanise.romanise("చెయ్")[0] == "chey"
    assert romanise.romanise("ఎలా")[0] == "ela"


def test_long_vowels_lose_their_macrons():
    assert romanise.romanise("ఎలా")[0] == "ela"          # ā -> a
    assert romanise.romanise("అర్థమై")[0] == "arthamai"


def test_anusvara_is_n_before_a_stop_and_m_elsewhere():
    assert romanise.romanise("ఉందో")[0] == "undo"        # Md -> nd
    assert romanise.romanise("ఉంటుంది")[0] == "untundi"  # MT -> nt
    assert romanise.romanise("అంబ")[0] == "amba"         # Mb stays m


def test_loanwords_come_back_as_english():
    text, stats = romanise.romanise("ఫైల్ డౌన్‌లోడ్ చెయ్")
    assert "file" in text and "download" in text
    assert stats["loanword_hits"] == 2


def test_a_word_the_table_has_not_seen_is_not_guessed():
    # The loanword rule: only a token in the table is rewritten. వెండు ("window" as the
    # model hears it) is deliberately absent, so it must romanise, not become "window".
    text, _ = romanise.romanise("వెండు")
    assert text != "window"
    assert text.isascii()


def test_latin_words_pass_through_untouched():
    text, stats = romanise.romanise("notepad open chey")
    assert text == "notepad open chey"
    assert stats["transliterated"] == 0


def test_no_telugu_character_survives():
    text, _ = romanise.romanise("స్క్రీన్ లో ఏం ఉంది చెప్పు")
    assert all(ord(ch) < 0x0C00 or ord(ch) > 0x0C7F for ch in text)
    assert text.split() == ["screen", "lo", "em", "undi", "cheppu"]


def test_round_trip_is_identity_on_a_clean_token():
    for token in ("నోట్ప్యాడ్", "ఉంటుంది", "చెప్పు"):
        assert romanise.roundtrip(token) == token


def test_a_malformed_token_is_normalised_not_dropped():
    # A doubled vowel sign, as the recogniser sometimes emits: the round trip differs,
    # but the token still comes out as readable Latin rather than nothing.
    text, _ = romanise.romanise("స్కూల్కిి")
    assert text.strip() != ""


def test_empty_input_is_empty_output():
    assert romanise.romanise("")[0] == ""
    assert romanise.romanise("   ")[0] == ""


@pytest.mark.parametrize("telugu,expected", [
    ("నోట్ప్యాడ్ ఓపెన్ చెయ్", "notpyad open chey"),
    # "button" is not in the shipped loanword table, so బటన్ romanises rather than
    # being guessed at - the rule doing its job, and a one-line table addition for
    # whoever grows it. "notpyad" is the same story for "notepad".
    ("సేవ్ బటన్ క్లిక్ చెయ్", "save batan click chey"),
])
def test_whole_sentences(telugu, expected):
    assert romanise.romanise(telugu)[0] == expected
