"""Changing the selected text where it is, and only while it is still the selection.

A person selects a sentence in any app and says "make this formal". The trigger is
ours to recognise without a model; the transform itself is one model call on the
selection and nothing else; and the result replaces the selection rather than being
typed somewhere else.

Two things make that safe rather than frightening:

* **It acts on the selection and only the selection.** The text that goes to the model
  is the text that was read from the selection, and the text that comes back replaces
  exactly that. Nothing else on screen is touched, and nothing is typed into a field.
* **A selection that moved is refused, not overwritten.** The selection is read again
  after the model answers, immediately before the replacement. If it is not the same
  text - the person selected something else, the app redrew, focus moved - the
  transform is thrown away and the person is told, because replacing whatever happens
  to be selected now is the one outcome nobody asked for.

The phrases are the four languages Drishti answers, and the operations are the ones a
person asks for in a breath: formal, shorter, plainer, fixed, or translated.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Callable

# The operations, named the way the trace and the prompt name them.
FORMAL = "formal"
SHORTER = "shorter"
PLAINER = "plainer"
FIXED = "fixed"

OPERATIONS = (FORMAL, SHORTER, PLAINER, FIXED)

# What each operation asks the model to do, in one line. The model sees the selection
# and this instruction and nothing else: no screen, no history, no other text.
INSTRUCTIONS = {
    FORMAL: "Rewrite the text in a formal register. Keep the meaning and the language.",
    SHORTER: "Rewrite the text more briefly. Keep the meaning and the language.",
    PLAINER: "Rewrite the text in plain, simple words. Keep the meaning and the language.",
    FIXED: "Fix the spelling, grammar and punctuation. Change nothing else.",
}

LANGUAGES = {"english": "en", "telugu": "te", "hindi": "hi"}


@dataclass(frozen=True)
class Transform:
    """What was asked for: an operation, and a language when it is a translation."""

    op: str
    target: str = ""  # en | te | hi for a translation, empty otherwise

    @property
    def instruction(self) -> str:
        if self.op.startswith("translate:"):
            language = {"en": "English", "te": "Telugu", "hi": "Hindi"}[self.op.split(":", 1)[1]]
            return f"Translate the text into {language}. Keep the meaning; do not add or drop anything."
        return INSTRUCTIONS[self.op]


def translate(target: str) -> Transform:
    return Transform(f"translate:{target}", target)


# -- the phrases, in the four languages ---------------------------------------
# Each is an exact full match on the phrase, like the rest of the local grammar: a
# sentence that happens to contain "formal" is a request to the model, not to us.
_PHRASES: tuple[tuple[str, Transform | None], ...] = (
    # English
    (r"(?:make|make it|make this|rewrite (?:it|this)) (?:more )?formal(?:ly)?", Transform(FORMAL)),
    (r"(?:make|make it|make this) (?:more )?formal", Transform(FORMAL)),
    (r"shorten (?:it|this)(?: a bit)?", Transform(SHORTER)),
    (r"make (?:it|this) (?:shorter|brief|briefly)", Transform(SHORTER)),
    (r"(?:make|make it|make this) (?:simpler|plainer|plain)", Transform(PLAINER)),
    (r"fix (?:the )?(?:grammar|spelling|punctuation)(?: of (?:it|this))?", Transform(FIXED)),
    (r"fix (?:it|this)", Transform(FIXED)),
    # Tenglish, as he actually talks
    (r"(?:idi|idhi|deenni) formal(?: ga)? (?:chey|cheyandi|cheyyandi)", Transform(FORMAL)),
    (r"(?:idi|idhi|deenni) (?:short|chinna)(?: ga)? (?:chey|cheyandi|cheyyandi)", Transform(SHORTER)),
    (r"(?:idi|idhi|deenni) (?:simple|plain)(?: ga)? (?:chey|cheyandi|cheyyandi)", Transform(PLAINER)),
    (r"(?:idi|idhi|deenni) (?:grammar )?fix (?:chey|cheyandi|cheyyandi)", Transform(FIXED)),
    (
        r"(?:idi|idhi|deenni) (?:english|telugu|hindi)(?: lo| loki| lo ki)? (?:translate )?(?:chey|cheyandi|cheyyandi)",
        None,
    ),
    # Telugu script
    (r"(?:దీన్ని|దీనిని) (?:ఫార్మల్|అధికారికంగా)(?:\s*గా)? చేయండి", Transform(FORMAL)),
    (r"(?:దీన్ని|దీనిని) (?:చిన్నగా|సంక్షిప్తంగా) చేయండి", Transform(SHORTER)),
    (r"(?:దీన్ని|దీనిని) సులభంగా చేయండి", Transform(PLAINER)),
    (r"(?:దీన్ని|దీనిని) సరిచేయండి", Transform(FIXED)),
    (r"(?:దీన్ని|దీనిని) (?:ఆంగ్లం|తెలుగు|హిందీ)(?:లోకి)? అనువదించండి", None),
    # Hindi (Devanagari)
    (r"इसे औपचारिक बनाएं", Transform(FORMAL)),
    (r"इसे छोटा करें", Transform(SHORTER)),
    (r"इसे आसान बनाएं", Transform(PLAINER)),
    (r"इसे ठीक करें", Transform(FIXED)),
    (r"इसे (?:अंग्रेजी|तेलुगु|हिंदी) में अनुवाद करें", None),
)

# The language named in a translation phrase, per script and per romanized word.
_LANGUAGE_WORDS = {
    "english": "en",
    "telugu": "te",
    "hindi": "hi",
    "ఆంగ్లం": "en",
    "తెలుగు": "te",
    "హిందీ": "hi",
    "अंग्रेजी": "en",
    "तेलुगु": "te",
    "हिंदी": "hi",
}


def match_phrase(text: str) -> Transform | None:
    """The transform this phrase asks for, or None (it is not ours)."""
    if not isinstance(text, str):
        return None
    phrase = " ".join(text.strip().rstrip(" .!").split())
    low = phrase.lower()
    for pattern, transform in _PHRASES:
        if not re.fullmatch(pattern, low):
            continue
        if transform is not None:
            return transform
        for word, code in _LANGUAGE_WORDS.items():
            if word in low:
                return translate(code)
        return None
    return None


# -- the selection, and replacing it ------------------------------------------


@dataclass(frozen=True)
class Selection:
    """The text that was selected, and enough about where to tell it moved."""

    text: str
    app: str = ""
    window: str = ""

    def key(self) -> str:
        """A stable fingerprint of this selection: its text, where it was, how long."""
        digest = hashlib.sha256(self.text.encode("utf-8")).hexdigest()[:16]
        return f"{digest}:{len(self.text)}:{self.app}:{self.window}"


@dataclass(frozen=True)
class Result:
    """What happened, and the sentence the person reads."""

    ok: bool
    sentence: str = ""
    text: str = ""


def apply(
    selection: Selection,
    transform: Transform,
    *,
    rewrite: Callable[[str, str], str],
    read_selection: Callable[[], Selection | None],
    replace_selection: Callable[[str], bool],
) -> Result:
    """Rewrite the selection in place, or refuse because it is not the same selection.

    The order is the guarantee: the model answers first, and only then is the selection
    read again. A replacement is made only when that read is the same text in the same
    place, so a person who selected something else while the model was writing gets a
    refusal instead of their new selection overwritten.
    """
    if not selection.text.strip():
        return Result(False, "there is no selected text to change")
    try:
        rewritten = rewrite(selection.text, transform.instruction)
    except Exception as exc:  # a provider failure is a sentence, not a crash
        return Result(False, f"the rewrite failed ({type(exc).__name__}), so the selection was left alone")
    if not isinstance(rewritten, str) or not rewritten.strip():
        return Result(False, "the rewrite came back empty, so the selection was left alone")
    if rewritten.strip() == selection.text.strip():
        return Result(True, "the text already read that way, so nothing was replaced", selection.text)
    now = read_selection()
    if now is None:
        return Result(False, "the selection could not be read again, so it was left alone")
    if now.text != selection.text:
        return Result(
            False,
            "the selection changed while I was rewriting it, so I did not replace anything",
        )
    if not replace_selection(rewritten):
        return Result(False, "the app did not take the replacement, so the selection was left alone")
    return Result(True, f"replaced the selection with the {transform.op.replace(':', ' ')} version", rewritten)


def phrase_table() -> Any:
    """The phrases as a table of (pattern, transform), for a test to walk."""
    return _PHRASES
