"""Cyrillic and Greek letters drawn like Latin ones, and the one table that knows them.

"Ѕеnd" (Cyrillic Ѕ and е) reads as Send to anyone looking at the screen. A word list
cannot hold every spoofed spelling, so a second reading of the text takes those letters
as the Latin ones they imitate, and the same word list is asked again.

Two readers use this, and they must not disagree: the risk gate (`decide/local.py`) so a
control named with a lookalike cannot slip past a risk word, and the name ladder
(`structure/ladder.py`) so a control named with a lookalike is still found when a person
says the word they see.

The table is applied to a copy only, and only after case folding, so Russian and Greek
words still match as themselves: "Стоп" keeps its т and п, which have no Latin twin here,
and does not become "stop".
"""

from __future__ import annotations

__all__ = ["LOOKALIKES", "fold_lookalikes"]

# Keyed by the case-folded form: the table is applied after casefold, so these are the
# lowercase letters a reader would see.
LOOKALIKES = str.maketrans(
    {
        "а": "a",
        "в": "b",
        "е": "e",
        "ё": "e",
        "з": "3",
        "і": "i",
        "ї": "i",
        "ј": "j",
        "к": "k",
        "м": "m",
        "н": "h",
        "о": "o",
        "р": "p",
        "с": "c",
        "т": "t",
        "у": "y",
        "х": "x",
        "ѕ": "s",
        "ԁ": "d",
        "ԛ": "q",
        "ԝ": "w",
        "һ": "h",
        "ӏ": "l",
        "α": "a",
        "β": "b",
        "ε": "e",
        "η": "n",
        "ι": "i",
        "κ": "k",
        "ν": "v",
        "ο": "o",
        "ρ": "p",
        "τ": "t",
        "υ": "u",
        "χ": "x",
        "ϲ": "c",
        "ϳ": "j",
    }
)


def fold_lookalikes(text: str) -> str:
    """`text` with Cyrillic and Greek letters read as the Latin ones they imitate."""
    return text.translate(LOOKALIKES)
