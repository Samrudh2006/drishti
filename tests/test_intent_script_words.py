"""The tokenizer keeps script words, which is the bug the language chain waits on.

`_words()` used to be `re.findall(r"[a-z']+", text.lower())`, so a sentence written in
Telugu or Hindi script yielded zero words: every list in the module was consulted with
nothing, and every script command came back uncertain at 0.25. The lists were never the
problem; nothing reached them. These two tests are that bug, one script each.
"""

from __future__ import annotations

import pytest

from drishti import intent


@pytest.mark.parametrize(
    "said,word",
    [
        ("స్క్రీన్ షాట్ తీసుకో", "తీసుకో"),
        ("ఓపెన్ చెయ్యి", "చెయ్యి"),
        ("स्क्रीनशॉट लो", "लो"),
        ("फ़ाइल भेजो", "भेजो"),
    ],
)
def test_a_script_word_reaches_the_word_list(said: str, word: str) -> None:
    assert word in intent._words(said), intent._words(said)


def test_latin_words_are_unchanged() -> None:
    assert intent._words("Screenshot teesko, please!") == ["screenshot", "teesko", "please"]
