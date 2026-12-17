"""The names of the selection events, in one place on the Python side.

The protocol file is the source of truth; this module is what the brain imports, so a
typo is an import error rather than a message the client silently ignores. A test
checks the two never drift.

A client that does not advertise the capability never receives these: a selection
transform refuses in words instead of sending a request nobody will answer.
"""

from __future__ import annotations

from typing import Any

READ = "selection.read"
RESULT = "selection.result"
REPLACE = "selection.replace"
REPLACED = "selection.replaced"

EVENTS = {
    "selection_read": READ,
    "selection_result": RESULT,
    "selection_replace": REPLACE,
    "selection_replaced": REPLACED,
}

# What a client must advertise in `session.create` before the brain asks it anything.
CAPABILITY_READ = READ
CAPABILITY_REPLACE = REPLACE

# Why a replacement was not made, as the client says it and as a person reads it.
REASONS = {
    "selection_changed": "the selection changed while I was rewriting it, so I did not replace anything",
    "no_selection": "there is nothing selected to change",
    "not_writable": "the app does not let me write into that selection",
    "refused": "the app did not take the replacement",
}


def reason_sentence(reason: Any) -> str:
    """The sentence for a refusal, from the client's short reason."""
    if isinstance(reason, str) and reason in REASONS:
        return REASONS[reason]
    return "the app did not take the replacement, so the selection was left alone"
