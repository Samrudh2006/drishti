"""Which actions commit something, and what kind of question that asks.

The authorisation this encodes, class by class:

1. **Send and submit** - a control named Send, Submit, Post, Publish, Comment,
   Reply, Share or Apply.
2. **Destroy, overwrite, or close with unsaved state** - Delete or Backspace on
   content, Empty trash, Close, Discard, Overwrite, Remove, Uninstall.
3. **Money and commitments** - Pay, Buy, Book, Subscribe, Confirm order, Place
   bid, Accept terms.
4. **A committing keystroke inside one field** - the first Return in a composing
   field asks; later ones in the same field in the same task do not.

Never asked: pointer movement, scrolling, guide verbs, a search-box keystroke,
ordinary work inside the app the person named, and opening an already-installed
app. A control that backs out of a dialog (Cancel, No, Close inside "Delete?")
is the safe answer and is not a commitment.

Refused rather than asked, and not part of this authorisation at all: credential
and identity fields, and permission or security dialogs. A yes in one of those
grants standing authority, so it is not a question an agent may put to a person.

What this list rests on: the send class is the one with field evidence behind it.
The destroy and money classes are harm reasoning - an action that is hard to undo
or that spends - not user reports. Only the deterministic rules here and the risk
class are load-bearing; a model's opinion of a control's name is not.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Sequence

from drishti.decide.local import BACKS_OUT

from .commands import Command, command_element, element_dialog, element_names

SEND = "send"
DESTROY = "destroy"
MONEY = "money"
KEYSTROKE = "keystroke"

# Each class is a word list, not a model: a name either matches or it does not, and
# the sentence a person reads names the class rather than the word that matched.
_CLASSES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (SEND, re.compile(r"\b(?:send|submit|post|publish|comment|reply|share|apply)\b")),
    (DESTROY, re.compile(r"\b(?:delete|empty\s+(?:the\s+)?trash|close|discard|overwrite|remove|uninstall)\b")),
    (MONEY, re.compile(
        r"\b(?:pay|buy|book|subscribe|unsubscribe|place\s+(?:a\s+|the\s+|your\s+)?bid)\b|"
        r"\bconfirm\s+(?:the\s+|your\s+)?order\b|\baccept\b[^.]{0,24}\b(?:terms?|conditions?|agreement)\b"
    )),
)

# The sentence a person reads names the control and what pressing it does, in the
# words they would use. "Confirm action" tells them nothing they did not already know
# from the fact that something is being asked; a panel that is easy to miss, or a
# question that does not say what it is about, is the same as no question at all.
_REASON = {
    SEND: "pressing {target} sends what is here",
    DESTROY: "pressing {target} deletes or closes something that may not come back",
    MONEY: "pressing {target} spends money or accepts an obligation",
    KEYSTROKE: "Return in {target} sends the text in this field",
}

# Verbs that can put a control's effect into the world. Everything else - pointer
# movement, a scroll, a guide line - is not a commitment even when it is a command.
PRESSING = frozenset({"click", "double", "el_press", "press"})
COMMITTING_KEYS = frozenset({"return", "enter"})

# A permission or security dialog: a yes here grants standing authority, so the gate
# refuses instead of asking. Narrow on purpose - a dialog an app words differently is
# not caught, which is a limit the threat model states.
_SECURITY_DIALOG = re.compile(
    r"always\s+allow|allow\s+(?:access|this\s+app|full\s+access)|grant\s+(?:access|permission)|"
    r"screen\s+recording|microphone|camera|install\s+(?:a\s+)?(?:root\s+)?certificate|certificate|"
    r"trust\s+this|set\s+as\s+default|default\s+(?:app|browser|program|mail)|file\s+association|associate\s+this"
)


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if unicodedata.category(c) != "Cf")


def _words(text: str) -> str:
    """The name as words: punctuation out, spaces collapsed, so "Send →" is "send"."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]+", " ", _fold(text))).strip()


def class_of_name(name: str) -> str:
    """The class a control's own name puts it in, or ""."""
    words = _words(name)
    if not words:
        return ""
    for kind, pattern in _CLASSES:
        if pattern.search(words):
            return kind
    return ""


@dataclass(frozen=True)
class Commitment:
    """One action that commits something, and what the question is about."""

    kind: str
    target: str

    @property
    def reason(self) -> str:
        return _REASON[self.kind].format(target=self.target)

    @property
    def once(self) -> bool:
        """Whether the question is asked once per field rather than every time."""
        return self.kind == KEYSTROKE


def control_commitment(row: dict[str, Any]) -> tuple[str, str]:
    """The class a control row is in and the name to say back, or ("", "")."""
    dialog = element_dialog(row)
    for name in element_names(row):
        if dialog and BACKS_OUT.match(_words(name)):
            # Cancel under "Delete this?" is the safe answer, not the delete.
            continue
        if kind := class_of_name(name):
            return kind, name.strip()[:80]
    return "", ""


def commitment(
    cmd: Command,
    *,
    keys: set[str],
    targets: Sequence[dict[str, Any]] = (),
    under: str = "",
    field: str = "",
) -> Commitment | None:
    """Whether this line commits something, and which class.

    `keys` is the chord the line presses, `targets` what the caller knows about the
    focused element, `under` the app's own description of what is under a click, and
    `field` the composing field the gate knows it typed into. The app's text can only
    add a question, never remove one.
    """
    if cmd.verb not in PRESSING:
        return None
    element = command_element(cmd)
    rows = [element] if element is not None else list(targets)
    for row in rows:
        kind, name = control_commitment(row)
        if kind:
            return Commitment(kind, f"'{name}'" if name else "the control under the pointer")
    if not rows and under:
        if kind := class_of_name(under):
            # The app's own description of what is under the pointer: untrusted text,
            # used only to add a question, and quoted so it cannot read as our words.
            return Commitment(kind, f"'{under.strip()[:80]}'")
    if cmd.verb in {"press", "hold"} and keys & COMMITTING_KEYS and not (keys - COMMITTING_KEYS):
        if field:
            # Only a keystroke in a field we know is composing. A Return on an
            # unknown focus is already asked about by the gate's own floor.
            return Commitment(KEYSTROKE, field)
    return None


def security_dialog(controls: Sequence[dict[str, Any]]) -> str:
    """A permission or security dialog a control sits in, or ""."""
    for row in controls:
        dialog = element_dialog(row)
        if not dialog or not _SECURITY_DIALOG.search(_fold(dialog)):
            continue
        if any(BACKS_OUT.match(_words(name)) for name in element_names(row)):
            continue
        return "Drishti does not answer permission or security dialogs for you"
    return ""
