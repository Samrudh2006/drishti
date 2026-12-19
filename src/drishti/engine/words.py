"""Where one word ends and the next begins, in a name somebody typed as one word.

Apps name their controls the way programmers name variables: "DeleteAccount", "cvvInput",
"otp_code", "card-number". A word list is written with spaces, and a regular expression
that looks for a whole word ("delete", "cvv") does not see it inside one of those, so the
gate reads a button that deletes an account as an ordinary one.

So a name is read the way a person reads it: at the capital letters and at the separators.
Nothing is dropped and nothing is reordered, so a name that is one word stays one word
("cardigan" is not "card"); this only decides where the spaces would have been.

Two callers, two needs, so there are two functions: a risk word only needs the capitals
split (`split_camel`), while a field name is matched against patterns that already treat
"_" and "-" as separators, so those become spaces too (`as_words`).
"""

from __future__ import annotations

import re

__all__ = ["as_words", "split_camel"]

# A capital letter starts a word after a lower-case letter or a digit ("payNow",
# "otp2Code"), and after a run of capitals when a lower-case letter follows them
# ("HTTPServer" -> "HTTP Server", not "H T T P Server").
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
# The separators a programmer puts between words in a name.
_SEPARATORS = re.compile(r"[_\-.]+")


def split_camel(text: str) -> str:
    """`text` with a space where a capital letter starts a new word."""
    return _CAMEL.sub(" ", text or "")


def as_words(text: str) -> str:
    """`text` as the words it is made of: capitals split, separators to spaces."""
    return " ".join(_SEPARATORS.sub(" ", split_camel(text or "")).split())
