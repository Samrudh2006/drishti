"""Did the text that went into the field match the text the person asked for?

A `done` is only worth something if the effect it claims is the effect that happened.
The client's ack says a line ran; it does not say the field now holds what was asked
for. A model that typed invented text instead of the requested sentence got a `done`
because a step counted, which makes every other `done` untrustworthy.

So the loop compares: the literal the person gave, the text that was typed, and what
the field shows afterwards when the client can read it back. When the person gave no
literal - "type the draft" - there is nothing to compare and nothing is refused: a
check that fires on absence would break the product for the ordinary case.
"""

from __future__ import annotations

import re

__all__ = ["normalise", "requested_text", "typed_as_asked"]

_QUOTED = re.compile(r'"([^"]+)"|\'([^\']+)\'')
# Words that mean the request names a thing rather than giving the text to type.
_NAMES_A_THING = {"the", "a", "an", "this", "that", "these", "those", "my", "your", "our", "it", "some"}

_TYPED_AFTER = re.compile(r"\b(?:type|enter|write)\s+(.+?)(?:\s+(?:into|in|on)\b|$)", re.IGNORECASE)


def normalise(text: str) -> str:
    """Whitespace collapsed and case folded: what a person means by "the same text"."""
    return " ".join((text or "").split()).casefold()


# Words that say "this next part is the text itself, not a description of it".
_FORCED = re.compile(r"\b(?:type|enter|write)\s+(?:exactly|literally)\s+(.+)$", re.IGNORECASE)
# "into the box" names a destination; "in" does not, because "in" turns up inside
# the text itself ("the notes are in the drive").
_INTO = re.compile(r"\s+into\s+.*$", re.IGNORECASE)
_COLON = re.compile(r":\s*(.+)$")


def requested_text(task: str) -> str | None:
    """The literal text the person asked to be typed, or None when they gave none.

    Quoted text wins, because quoting is how a person says "exactly this". Otherwise
    the words after type/enter/write up to a preposition are taken, which is the
    ordinary way of asking. None means there is nothing to compare against.
    """
    found = _QUOTED.search(task or "")
    if found is not None:
        literal = found.group(1) or found.group(2) or ""
        return literal.strip() or None
    # "type exactly X" and "type literally X" are the person saying "this is the
    # text": the first word is part of it even when it is a determiner, because
    # "type exactly the password" means the password's text, not the word "the".
    forced = _FORCED.search(task or "")
    if forced is not None:
        literal = _INTO.sub("", forced.group(1).strip()).strip()
        return literal or None
    # A colon hands over what follows it, unless what follows is itself a
    # description ("type the draft: the notes are in the drive").
    colon = _COLON.search(task or "")
    if colon is not None and _TYPED_AFTER.search(task or "") is not None:
        literal = _INTO.sub("", colon.group(1).strip()).strip()
        first = literal.split(" ", 1)[0].lower()
        if literal and first not in _NAMES_A_THING:
            return literal
    after = _TYPED_AFTER.search(task or "")
    if after is not None:
        literal = after.group(1).strip()
        # "type the draft" names a thing, it does not give text: a determiner means
        # there is nothing literal to compare against, so nothing is refused.
        first = literal.split(" ", 1)[0].lower()
        if first in _NAMES_A_THING:
            return None
        return literal or None
    return None


def typed_as_asked(requested: str | None, typed: str | None, shown: str | None = None) -> bool:
    """Whether what was typed is what was asked for, and what the field shows agrees.

    No requested literal means no claim to check, so this is True: refusing on an
    absence would turn every "type the draft" into a failure.
    """
    if requested is None:
        return True
    if typed is None:
        return False
    want = normalise(requested)
    if normalise(typed) != want:
        return False
    return shown is None or want in normalise(shown)
