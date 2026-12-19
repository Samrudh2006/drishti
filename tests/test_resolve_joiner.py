"""A joiner is part of what the screen shows and never part of what a person says.

Tesseract reads a Telugu word ending in a virama correctly and the word carries U+200C, a
zero-width non-joiner. Two lanes found the same consequence from opposite sides: one found
that the reader dropped the whole word, the other that shipping the packs would read every
screen as blank because of it.

The decision these tests hold: **the label keeps the joiner, and the comparison ignores it**.
The reader stores what the screen renders - stripping it there loses information nothing can
recover - and `resolve.words` ignores format characters so the label and the query are
compared on their normalised forms. Both sides go through the same function, which is what
makes one change enough.
"""

from __future__ import annotations

from drishti.engine.live import resolve

ZWNJ = "\u200c"
ZWJ = "\u200d"

# A Telugu word with a virama: the joiner sits inside the word, where a conjunct would form.
TELUGU = "నమస్కారం"


def test_a_joiner_does_not_split_a_word() -> None:
    assert resolve.words(f"{TELUGU}{ZWNJ}") == [TELUGU]
    assert resolve.words(f"{TELUGU}{ZWJ}") == [TELUGU]


def test_a_joiner_inside_a_word_is_ignored_not_a_separator() -> None:
    inside = f"{TELUGU[:4]}{ZWNJ}{TELUGU[4:]}"
    assert resolve.words(inside) == resolve.words(TELUGU) == [TELUGU]


def test_a_label_carrying_a_joiner_matches_a_query_without_one() -> None:
    label = f"{TELUGU}{ZWNJ}"
    assert set(resolve.words(label)) & set(resolve.words(TELUGU))


def test_the_normalisation_is_only_format_characters() -> None:
    """A space still separates, a combining mark still joins its letter."""
    assert resolve.words(f"{TELUGU} ఇంటి") == [TELUGU, "ఇంటి"]
    assert resolve.words("నమస్కారం") == [TELUGU]


def test_one_word_in_is_one_word_out_and_that_is_the_bug() -> None:
    """The assertion that fails on the old behaviour, kept so the bug is visible.

    `words()` ended a token on any character that was neither alphanumeric nor a combining
    mark, and U+200C is category Cf - neither. So a Telugu word with a joiner inside it came
    back as **two** fragments, and a query for the word matched neither of them. This test
    asserts the count, not the contents, because the count is what was wrong.
    """
    inside = f"{TELUGU[:4]}{ZWNJ}{TELUGU[4:]}"
    assert len(resolve.words(inside)) == 1, "a joiner inside a word split it into fragments"
    assert len(resolve.words(TELUGU)) == 1
