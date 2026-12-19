"""What a person is told when the screen could not be read.

A read that did not answer is not a screen with nothing on it, and the difference is the
whole point of the read fix. "I could not find Save" is a claim about a screen we never
saw: it tells him the control is missing when the truth is that we do not know what was
there. So this says what happened, what it means for him, and what he can do next.

Three parts, the same shape as every other failure in the tree: a title, one true
sentence, a way back.
"""

from __future__ import annotations

__all__ = ["SENTENCE", "TITLE", "WAY_BACK", "for_unread"]

TITLE = "Could not read the screen"
SENTENCE = "I could not read what was on the screen, so I stopped instead of guessing."
WAY_BACK = "Ask me again, or bring the window you want to the front first."


def for_unread(refused_line: str | None = None) -> str:
    """The sentence for an unread screen, naming the line that was not attempted.

    `refused_line` is the command that was stopped because the table could not be
    checked against a real one. He needs to know nothing happened rather than wonder
    whether half of it did, so the line is named and said to have been left alone.

    Degraded and timed out read the same here. He does not care which of our deadlines
    fired; that difference belongs in the log, where it is already written.
    """
    parts = [TITLE, SENTENCE]
    if refused_line:
        parts.append(f"I did not run: {refused_line}")
    parts.append(WAY_BACK)
    return "\n".join(parts)
