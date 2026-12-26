"""What Return does, decided rather than guessed.

A `press return` the model chooses on its own is a guess that a form will submit, and a
form that submits is a send, a search, a purchase or a login attempt nobody asked for.
So the guess is gated: Return is pressed only when the element that has focus says the
field owns its own submit. When it does not, the line is not pressed and the planner is
told which control to click instead - the task still finishes, by the route the control
offers, rather than being abandoned because a field did not declare itself.

The user's own words are not a guess. When the task says Enter or Return, that is the
instruction and it is honoured, and the reason is recorded so a trace shows which of the
two happened.

This is our rule, not a port of an upstream one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# A combo box is a text field with a list: a browser's URL bar and search box, and also
# an autocomplete field in a login form. It submits on Return, so it counts - but only for
# the element our own type line just wrote into, and never on a screen that also shows a
# credential field, because that shape is a form that could sign in or pay.
COMBO_ROLES = frozenset({"AXComboBox", "combobox"})

# Roles whose element submits its own form when Return is pressed in it. A search field
# is the clear case; the rest are the spellings the macOS and Rust clients report.
SUBMIT_ROLES = frozenset(
    {
        "AXSearchField",
        # A browser's search box and URL bar are combo boxes, and Return in one runs the
        # search. This is the shape the engine's own search fixtures carry, so a rule
        # that refused it would refuse the product's commonest task.
        "AXComboBox",
        "combobox",
        "AXTextField-submit",  # a text field the client marked as submitting
        "search",
        "searchbox",
        "searchfield",
    }
)

# The user's own instruction naming the key: the word used as a key, which is a verb in
# front of it ("press return", "hit enter", "then return") or the word "key" after it.
# "return the book to the library" is not a keypress, and "submit the form" asks for the
# outcome rather than the key - both stay gated. A false negative costs one extra line,
# because the fallback names the control; a false positive sends a form.
_EXPLICIT = re.compile(
    r"(?:\b(?:press|hit|type|then|and|use|send)\s+(?:the\s+)?(?:return|enter)\b)"
    r"|(?:\b(?:return|enter)\s+key\b)",
    re.IGNORECASE,
)

PRESS = "press"
NAME_THE_CONTROL = "name_the_control"
EXPLICIT = "explicit"


@dataclass(frozen=True)
class Decision:
    """What to do with one `press return`, and the sentence that goes with it."""

    action: str  # PRESS | NAME_THE_CONTROL | EXPLICIT
    reason: str


def says_return(words: str) -> bool:
    """Did the user's own instruction name the key?"""
    return bool(_EXPLICIT.search(words or ""))


def decides(role: str | None, *, explicit: bool, secure_field: bool = False) -> Decision:
    """Whether a Return press goes out, and why.

    `role` is the role of the element that has focus, or None when nothing can be named.
    A role that cannot be named is not a submit: the guess is refused, and the planner
    is told to click the control that submits.

    `secure_field` says whether the screen this turn was shown carries a password or
    one-time-code field. A combo box there is an autocomplete in a form that signs in or
    pays, so it does not count as its own submit and the Return is refused.
    """
    if explicit:
        return Decision(EXPLICIT, "the task asked for Return, so Return is pressed")
    if role and role in COMBO_ROLES and secure_field:
        return Decision(
            NAME_THE_CONTROL,
            f"Return was not pressed: {role} is a combo box and the screen also shows a password or "
            "one-time-code field, so this is a form that could sign in or pay. Click the button that "
            "submits the field instead.",
        )
    if role and role in SUBMIT_ROLES:
        return Decision(PRESS, f"{role} submits its own form, so Return is pressed")
    where = f"{role} does not submit" if role else "nothing with focus can be named"
    return Decision(
        NAME_THE_CONTROL,
        f"Return was not pressed: {where}. Click the Search or Submit button instead, "
        "or focus the field first - Return is only pressed where the field owns its submit.",
    )
