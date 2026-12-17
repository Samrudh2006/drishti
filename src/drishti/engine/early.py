"""Which action kinds may start before the utterance ends.

Speech arrives in pieces, and starting on the first piece that looks complete is how
the product feels fast: the scroll happens while the person is still saying "and a
bit more". It is also how a sentence gets acted on before it is finished, so the list
of what may start early has to be short, defended, and ours.

The rule is about the action, not the words: a phrase may start early only when our
own grammar resolves it and what it resolves to is a kind on this list. That keeps
the decision out of the model's hands - a partial that would go to the model never
starts anything, because the model is the thing that needs the whole sentence.

Allowed early, and why:

    scroll, repeat   reversible, changes the view and nothing else
    open             launches an app, a folder or a page; nothing is destroyed
    a named shortcut find, reload, back, forward, a new tab, undo, zoom, tab switching

Refused early, always:

    type             it goes into whatever has focus, and the sentence may still be
                     naming the field
    click, a numbered control
                     a click can delete, send or buy, and "click 3" in a partial is
                     exactly what a person says before "...no, the other one"
    a raw key chord  press ctrl+q quits, press delete deletes: only the chords our own
                     grammar names for its shortcuts are allowed
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from drishti import instant

# The kinds that may start on a partial transcript. A kind not named here waits for
# the end of the utterance.
EARLY_KINDS = frozenset({"scroll", "repeat", "open"})

# The chords our grammar produces for its named shortcuts, by platform family. A
# `press` intent is allowed early only when its keys are one of these: anything else
# is a chord the model wrote, and a chord can quit or delete.
_MOD = ("cmd", "control")
EARLY_CHORDS = frozenset(
    {
        *((mod, key) for mod in _MOD for key in ("f", "r", "t", "z", "[", "]", "=", "-")),
        ("control", "tab"),
        ("control", "shift", "tab"),
    }
)

# Why a kind waits, in the words the trace records.
WHY = {
    "type": "typing goes into whatever has focus, so it waits for the whole sentence",
    "click": "a click can delete, send or buy, so it waits for the whole sentence",
    "element": "a numbered control can delete, send or buy, so it waits for the whole sentence",
    "press": "that key chord is not one of the shortcuts that may start early",
    "transform": "a transform needs the whole request, and the selection it acts on",
}


@dataclass(frozen=True)
class Verdict:
    """Whether a partial may start now, and the sentence that says why not."""

    ok: bool
    kind: str = ""
    why: str = ""


def may_start_early(text: str, *, platform: str | None = None, app: str | None = None) -> Verdict:
    """Whether this partial transcript may start its action now.

    `text` is what the recogniser has so far. It is read by the same grammar the
    finished sentence would be, so a partial that our own table does not resolve is
    refused: it would go to the model, and the model needs the rest of the sentence.
    """
    if not isinstance(text, str) or not text.strip():
        return Verdict(False, "", "there is nothing to act on yet")
    intent = instant.match(text, platform=platform, app=app)
    if intent is None:
        return Verdict(False, "", "that is not one of the local commands, so it waits for the whole sentence")
    kind = intent.kind
    if kind in EARLY_KINDS:
        return Verdict(True, kind)
    if kind == "press":
        keys = tuple(str(key).lower() for key in intent.keys)
        if keys in EARLY_CHORDS:
            return Verdict(True, kind)
        return Verdict(False, kind, WHY["press"])
    return Verdict(False, kind, WHY.get(kind, "that kind waits for the whole sentence"))


def gate(platform: str | None = None, app: str | None = None) -> Any:
    """`may_start_early` with the session's platform and app already filled in."""

    def check(text: str) -> tuple[bool, str]:
        verdict = may_start_early(text, platform=platform, app=app)
        return verdict.ok, verdict.why

    return check
