"""What a person is told when the screen could not be read.

A read that did not answer is not a screen with nothing on it, and the difference is the
whole point of the read fix. "I could not find Save" is a claim about a screen we never
saw: it tells him the control is missing when the truth is that we do not know what was
there. So this says what happened, what it means for him, and what he can do next.

The words are the `unreadable_window` row of `drishti.failures`, which is the one table
every named failure lives in. This module stays as the raise site - the plan path and the
action path both import `for_unread` from here - so the sentence has one home and two
callers rather than two homes and a copy in each.
"""

from __future__ import annotations

from drishti.failures import row as failure_row
from drishti.failures import say as failure_say

__all__ = ["SENTENCE", "TITLE", "WAY_BACK", "for_unread"]

_ROW = failure_row("unreadable_window")

TITLE = _ROW.title
SENTENCE = _ROW.sentence
WAY_BACK = _ROW.fix


def for_unread(refused_line: str | None = None) -> str:
    """The sentence for an unread screen, naming the line that was not attempted.

    `refused_line` is the command that was stopped because the table could not be
    checked against a real one. He needs to know nothing happened rather than wonder
    whether half of it did, so the line is named and said to have been left alone.

    Degraded and timed out read the same here. He does not care which of our deadlines
    fired; that difference belongs in the log, where it is already written.
    """
    return failure_say("unreadable_window", left_alone=refused_line or "")
