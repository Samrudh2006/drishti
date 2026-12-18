"""Telugu script to the romanised Telugu people actually type, so a Tenglish
transcript reads as Tenglish.

The recogniser writes Telugu in Telugu script. A person typing the same sentence on a
phone writes it in Latin: "notepad open chey", not "నోట్ప్యాడ్ ఓపెన్ చెయ్". The planner
reads the transcript, so a transcript in the wrong script is a transcript it has to
guess at. This module is the layer that turns one into the other.

Two steps, both reversible and both measured:

1. Transliteration with ITRANS (indic-transliteration), which is a lossless mapping
   from Telugu script to a Latin scheme. Lossless matters: a layer that loses
   information cannot be checked against the audio it came from.
2. Casualisation, which is a table and not a model: ITRANS writes "cēy", people type
   "chey"; ITRANS writes "uṇḍi", people type "undi". Every rule below is a spelling
   convention, listed so it can be argued with.

Latin words already in the transcript (the English half of Tenglish) are passed through
untouched. The loanword table in `drishti/voice/loanwords.py` is applied first when it
is importable, because those words were heard in Telugu script but belong in English.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Callable, cast

TELUGU = (0x0C00, 0x0C7F)

# ITRANS -> the spelling a person types. Order matters: longer sequences first.
# The scheme writes short e as "è", long ā as "A", retroflex as "T"/"D", and the
# anusvara as "M"; a straight lowercase would turn "è" into nothing, which is how the
# first version of this table lost the vowel in "ela" and "chey".
CASUAL = [
    ("è", "e"), ("ò", "o"), ("ê", "e"), ("ô", "o"),
    ("ā", "a"), ("ī", "i"), ("ū", "u"), ("ē", "e"), ("ō", "o"),
    ("ś", "sh"), ("ṣ", "sh"), ("ñ", "n"), ("ṅ", "n"),
    ("ṛ", "ru"), ("ṝ", "ru"),
    ("ṇ", "n"), ("ṭ", "t"), ("ḍ", "d"), ("ḥ", "h"), ("~", "n"),
    ("ai", "ai"), ("au", "au"),
]
# The anusvara is "n" before a stop and "m" elsewhere: ఉందో is "undo", not "umdo".
ANUSVARA = [("Md", "nd"), ("MT", "nt"), ("Mg", "ng"), ("Mk", "nk"), ("Mb", "mb"),
            ("Mp", "mp"), ("Mc", "nch"), ("Mj", "nj"), ("M", "m")]


DEVANAGARI = (0x0900, 0x097F)


def _is_telugu(token: str) -> bool:
    return any(TELUGU[0] <= ord(ch) <= TELUGU[1] for ch in token)


def _is_devanagari(token: str) -> bool:
    return any(DEVANAGARI[0] <= ord(ch) <= DEVANAGARI[1] for ch in token)


def _casual(latin: str) -> str:
    out = unicodedata.normalize("NFC", latin)
    for old, new in ANUSVARA:
        out = out.replace(old, new)
    out = out.lower()
    for old, new in CASUAL:
        out = out.replace(old, new)
    out = re.sub(r"[^a-z]", "", out)
    return out


def _restore() -> Callable[[str], tuple[str, list[str]]] | None:
    """The shipped loanword restorer, when it is importable.

    It is used rather than reimplemented: `drishti/voice/loanwords.py` already holds the
    table, the longest-phrase-first matching and the zero-width-joiner cleaning, and a
    second copy here would drift from it.
    """
    try:
        from drishti.voice.loanwords import restore

        return cast("Callable[[str], tuple[str, list[str]]]", restore)
    except Exception:
        try:
            import loanwords  # type: ignore[import-not-found]  # a copy beside this file, for measurement outside the tree

            return cast("Callable[[str], tuple[str, list[str]]]", loanwords.restore)
        except Exception:
            return None


def romanise(text: str, *, loanwords: bool = True) -> tuple[str, dict[str, int]]:
    """Return (romanised text, stats). Stats are what the caller can report honestly."""
    from indic_transliteration import sanscript  # type: ignore[import-untyped]
    from indic_transliteration.sanscript import transliterate  # type: ignore[import-untyped]

    restorer = _restore() if loanwords else None
    if restorer is not None:
        text, replaced = restorer(text)
    else:
        replaced = []
    tokens = text.split()
    out: list[str] = []
    stats: dict[str, int] = dict(tokens=len(tokens), latin_kept=0, loanword_hits=len(replaced),
                                transliterated=0, untouched=0)

    for token in tokens:
        core = token.strip(".,!?;:")
        tail = token[len(core):]
        if not core:
            out.append(token)
            stats["untouched"] += 1
        elif _is_telugu(core):
            latin = transliterate(core, sanscript.TELUGU, sanscript.ITRANS)
            casual = _casual(latin)
            out.append((casual or core) + tail)
            stats["transliterated"] += 1
        elif any("a" <= ch.lower() <= "z" for ch in core):
            out.append(token)
            stats["latin_kept"] += 1
        else:
            out.append(token)
            stats["untouched"] += 1
    return " ".join(out), stats


def to_latin(text: str) -> str:
    """Any of the two scripts he speaks, as the casual Latin a person would type.

    `romanise` is about a Telugu transcript and is Telugu-only on purpose. This is
    the same mapping for a single word in either script, which is what a comparison
    against a Latin title needs: he says "కేసరియా" or "केसरिया" and the player shows
    "Kesariya".
    """
    from indic_transliteration import sanscript
    from indic_transliteration.sanscript import transliterate

    out: list[str] = []
    for token in (text or "").split():
        if _is_telugu(token):
            out.append(_casual(transliterate(token, sanscript.TELUGU, sanscript.ITRANS)))
        elif _is_devanagari(token):
            out.append(_casual(transliterate(token, sanscript.DEVANAGARI, sanscript.ITRANS)))
        else:
            out.append(token)
    return " ".join(out)


def roundtrip(token: str) -> str:
    """Telugu -> ITRANS -> Telugu, to show the transliteration step loses nothing."""
    from indic_transliteration import sanscript
    from indic_transliteration.sanscript import transliterate

    twice: str = transliterate(
        transliterate(token, sanscript.TELUGU, sanscript.ITRANS), sanscript.ITRANS, sanscript.TELUGU
    )
    return twice
