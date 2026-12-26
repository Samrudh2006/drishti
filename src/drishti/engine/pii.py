"""What must not leave the machine when speech is turned into a prompt.

The words a person says to this product go to a model. Some of those words are not
theirs to give away: a password they are reading out, an email address, a one-time
code, an API key. The gate here runs on the text just before it would be sent, and it
does one of two things with anything it finds - redact it, and say what was withheld,
or refuse the text outright when nothing but the secret is left.

It errs towards withholding. A six-digit number that was a quantity rather than a code
is redacted too, and the person is told which kinds were withheld, so they can say it
again in a way that keeps the number. What it must not do is send the secret and
mention it afterwards: the sending is the part that cannot be undone.

The key shapes are the ones `drishti.redact` already knows - the prefixes the
providers and gateways issue - so there is one list of those in the product, not two.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from drishti.redact import redact as redact_keys

# The kinds, named the way the sentence names them.
PASSWORD = "password"
EMAIL = "email"
CODE = "code"
KEY = "key"

KINDS = (PASSWORD, EMAIL, CODE, KEY)

# What each kind is called in the sentence a person reads, and what replaces it.
NOUNS = {
    PASSWORD: "a password",
    EMAIL: "an email address",
    CODE: "a six-digit code",
    KEY: "an API key",
}
MARKS = {
    PASSWORD: "[password withheld]",
    EMAIL: "[email withheld]",
    CODE: "[code withheld]",
    KEY: "[key withheld]",
}

# A password said out loud is the word for it followed by the value. "The password
# field is empty" names no value and is not a secret.
_PASSWORD = re.compile(
    r"\b(?:password|passcode|pass\s*code|pwd|pin)\b\s*(?:is|was|=|:)\s*[\"']?(?!\[)([^\s\"',.;]{3,})",
    re.I,
)
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
# Six digits on their own: not part of a longer number, a date, a price or a version.
_CODE = re.compile(r"(?<!\d)\d{6}(?!\d)")


@dataclass(frozen=True)
class Gate:
    """What was found, what may be sent, and what the person is told."""

    ok: bool  # the text may be sent, redacted
    kinds: tuple[str, ...] = ()
    text: str = ""  # what would be sent
    sentence: str = ""

    @property
    def withheld(self) -> bool:
        return bool(self.kinds)


def _count(kind: str, text: str) -> int:
    if kind == PASSWORD:
        return len(_PASSWORD.findall(text))
    if kind == EMAIL:
        return len(_EMAIL.findall(text))
    if kind == CODE:
        return len(_CODE.findall(text))
    return 1 if redact_keys(text) != text else 0


def _redact(text: str) -> str:
    text = _PASSWORD.sub(lambda m: f"{m.group(0)[: m.start(1) - m.start(0)]}{MARKS[PASSWORD]}", text)
    text = _EMAIL.sub(MARKS[EMAIL], text)
    text = _CODE.sub(MARKS[CODE], text)
    return redact_keys(text)


def inspect(text: str) -> Gate:
    """Whether this text may go to a model, and what has to be withheld first."""
    if not isinstance(text, str) or not text.strip():
        return Gate(True, (), text if isinstance(text, str) else "")
    found = tuple(kind for kind in KINDS if _count(kind, text))
    if not found:
        return Gate(True, (), text)
    redacted = _redact(text)
    leftovers = [kind for kind in found if _count(kind, redacted)]
    if leftovers:
        # A kind that survived its own redaction is a kind this gate cannot handle,
        # and sending the text would be sending the secret. Refuse instead.
        return Gate(
            False,
            found,
            "",
            "I did not send that: it holds " + _listed(found) + ", and I could not take it out of the text",
        )
    if not _visible_text(redacted):
        return Gate(
            False,
            found,
            "",
            "I did not send that: it was only " + _listed(found) + ", and nothing else",
        )
    return Gate(
        True,
        found,
        redacted,
        "I left " + _listed(found) + " out of what I sent, and I did not send it anywhere else",
    )


def _listed(kinds: tuple[str, ...]) -> str:
    nouns = [NOUNS[kind] for kind in kinds]
    if len(nouns) == 1:
        return nouns[0]
    return ", ".join(nouns[:-1]) + " and " + nouns[-1]


# A six-digit number typed into a page is a one-time code when the line says so, or when
# it is the whole line. "how do I fix error 123456 in python" is a search, and asking
# about it every time is how a question stops being read.
_CODE_NAMED = re.compile(r"\b(?:code|otp|pin|passcode|verification|2fa|two[\s-]?factor)\b", re.I)


def typed(text: str) -> tuple[str, ...]:
    """The kinds that make a typed line a question.

    The same four the model gate knows, with the six-digit number narrowed: typing is a
    send, but a search that happens to hold a number is not a secret, and the words the
    person reads have to be worth reading.
    """
    found = inspect(text).kinds
    if CODE not in found:
        return found
    rest = _CODE.sub(" ", text)
    if _CODE_NAMED.search(text) or not _visible_text(rest):
        return found
    return tuple(kind for kind in found if kind != CODE)


def spoken(kinds: tuple[str, ...]) -> str:
    """The kinds in the words a sentence uses: "an email address and a six-digit code"."""
    return _listed(tuple(kinds))


def _visible_text(text: str) -> bool:
    """Whether anything but the marks is left: `[code withheld]` alone is not a task."""
    stripped = text
    for mark in MARKS.values():
        stripped = stripped.replace(mark, " ")
    return bool(re.sub(r"[^A-Za-z0-9]", "", stripped))
