"""How long a read-back waits for the thing it is checking to arrive.

Three places read a fact back after an action and then judge it: the actor's typing
read-back, the selection replacement, and the by-name click check. Each of them polls
inside this window, because the fact they are checking - the edit control holding the
last characters, the document holding the paste, the pointer sitting where the click
aimed - is applied by Windows or by the target app on its own thread, after the call that
asked for it has returned. Read once, each of them occasionally answered the opposite of
the truth: a typed line refused its own last characters, a replacement that happened was
reported as missing, a click that landed was reported as a miss.

Why 1.5 seconds and not 0.3: the success path returns as soon as the read matches, so
this window is only ever spent when something genuinely did not happen, and then the
answer is a refusal the person needs to see rather than a moment saved. A shorter window
still races on a loaded runner, which is where the drafting run lost its last four
characters. One number, here, so the client has one verification window and anybody can
say what it is.

Nothing here decides anything: a caller polls with these numbers and then judges with the
predicate it already had, unchanged. A partial result is still a failure.
"""

from __future__ import annotations

# How long a read-back may wait for the fact to arrive.
DEADLINE_S = 1.5
# How often it looks while it waits. Short enough that the ordinary case costs one read
# and a match, long enough not to spin the CPU for the whole window.
STEP_S = 0.05


MATCH = "match"
EMPTY = "empty"
DIFFERS = "differs"
UNREADABLE = "unreadable"
TYPING_UNREADABLE = "I sent the text but could not read the field back, so I did not type it again."


def typing_observation(shown: str | None, expected: str = "") -> dict[str, str]:
    """The typing acknowledgement for a match or an unreadable field."""
    if shown is None:
        return {"read_back": UNREADABLE, "note": TYPING_UNREADABLE}
    # A clipped observation must not be treated as a complete field value. The
    # comparison at the client already used the whole value for this match.
    result = {"read_back": MATCH}
    if expected in shown[:200]:
        result["text"] = shown[:200]
    return result
