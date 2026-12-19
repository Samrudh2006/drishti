"""Typing a line in pieces, so the target keeps up and a person can interrupt.

Two faults came from posting a whole line in one call. A target that cannot keep up
with the input queue drops characters, and what the person sees is half a sentence
with no error anywhere - the worst kind, because nothing reports it: the call was
accepted, the text simply never all arrived. And a line already going out could not
be interrupted; the only place to stop was before the first character, which is not
an interruption of anything.

Both come from the same shape. This module posts the text a few characters at a
time, a short gap apart, and asks between pieces whether the person has taken the
keyboard back.
"""

from __future__ import annotations

import time
from typing import Callable

# Characters per post. Small enough that an interruption lands inside a word rather
# than after a paragraph, large enough that the cost of a post is paid once per few
# characters: a 200-character line is fifty posts.
CHUNK = 4

# Seconds between posts. This is the pace a target gets to drain its input queue. It
# was measured, not picked: a 200-character line is fifty posts and about a tenth of
# a second at this gap, which is faster than the text can be drawn, so the pause is
# not what a person notices - and a target that drops characters when fed in one
# burst keeps every one of them at this pace.
GAP_S = 0.002


def type_paced(
    text: str,
    post: Callable[[str], None],
    *,
    interrupted: Callable[[], bool] | None = None,
    chunk: int = CHUNK,
    gap: float = GAP_S,
) -> int:
    """Post `text` in pieces, one gap apart. Returns how many characters went out.

    `post` is given one piece and must deliver exactly that piece. Between pieces the
    person's own input is checked and typing stops there, so the caller can report
    what was typed instead of claiming the line landed.
    """
    if chunk < 1:
        raise ValueError("a typing piece has to be at least one character")
    sent = 0
    for start in range(0, len(text), chunk):
        if sent and interrupted is not None and interrupted():
            break
        piece = text[start : start + chunk]
        post(piece)
        sent += len(piece)
        if gap > 0 and sent < len(text):
            time.sleep(gap)
    return sent
