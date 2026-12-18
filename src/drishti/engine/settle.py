"""Wait until the screen has stopped moving, and say what changed while it did.

A screen reacts to an action over time: a window opens, a list fills, a spinner
spins and stops. The frame taken the instant the input was acknowledged is the middle
of that, and a model shown the middle of it decides against a picture that never
existed. A fixed sleep is the other wrong answer: it is long enough to be felt on a
fast screen and short enough to be wrong on a slow one.

So this reads until two reads agree, with a floor and a cap. The floor keeps a screen
that has not started reacting yet from being declared settled; the cap keeps a screen
that never stops moving - a video, a spinner - from holding the turn. What it hands
back is the value it settled on, how many reads and how long it took, and the
difference between the first read and the settled one, so the caller can tell the
model what it is now looking at instead of leaving it to guess.

Nothing here reads a screen, sleeps for a living, or decides anything: the caller
passes a reader and a clock, which is what makes it testable without a desktop.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

# A screen that has not changed in this long has started to settle, but not settled:
# the floor is the shortest a wait may be, so one still frame at the start of a redraw
# cannot pass for a stable screen.
FLOOR_MS = 80
# The cap is the caller's response window by default: the same bound the loop already
# waits inside, so this cannot outlast the turn it belongs to.
CAP_MS = 1500
INTERVAL_MS = 25
# How long a turn may wait for the screen to stop moving. A few hundred milliseconds
# covers an ordinary redraw and is not felt; a screen still producing big changes after
# that is a video or a live desktop, and the turn goes on with the last frame rather
# than spending its whole response window watching pixels.
SETTLE_CAP_MS = 400

STABLE = "stable"
CAP = "cap"
NOTHING = "nothing"


@dataclass(frozen=True)
class Settled:
    """What the wait saw, and what changed while it was watching."""

    value: Any
    first: Any
    reads: int
    waited_ms: float
    reason: str  # stable | cap | nothing
    # The reads were the same value twice in a row. False when the cap ended the wait
    # first, which means the screen was still moving when the turn gave up on it.
    stable: bool
    # The second reader, when the caller passed one: whether its own two reads agreed,
    # and how many times it could be compared at all. A screen whose pixels have stopped
    # can still be filling its controls in, and the second reader is how the wait knows.
    also_stable: bool = True
    also_reads: int = 0

    @property
    def changed(self) -> bool:
        """Whether the settled value differs from the first read at all."""
        return self.value is not self.first and self.value != self.first


def settle(
    read: Callable[[], Any],
    *,
    also: Callable[[], Any] | None = None,
    same: Callable[[Any, Any], bool] | None = None,
    same_also: Callable[[Any, Any], bool] | None = None,
    floor_ms: int = FLOOR_MS,
    cap_ms: int = CAP_MS,
    interval_ms: int = INTERVAL_MS,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], float] = time.monotonic,
) -> Settled:
    """Read until two reads agree, or until the cap runs out.

    `read` returns whatever the caller compares - a frame, an element table's text, a
    window list. `same` says whether two reads agree; the default is equality, which
    is what a frame that carries its own sequence number wants.

    `also` is a second reader the caller wants agreement on before the wait is called
    over. Pixels can sit still while a window is still filling its controls in, so a
    wait that watches only the frame settles on a screen that has not finished
    arriving. Two reads of both, agreeing, are what "stopped moving" means when a
    second reader is given. A None from the second reader is silence about it rather
    than disagreement - a client with no such tree has nothing to wait for.
    """
    agree = same or (lambda a, b: a is b or a == b)
    agree_also = same_also or (lambda a, b: a is b or a == b)
    started = now()
    first = read()
    previous = first
    reads = 1
    first_also = also() if also is not None else None
    previous_also = first_also
    also_reads = 0
    floor_s = max(0.0, floor_ms / 1000.0)
    cap_s = max(0.0, cap_ms / 1000.0)
    interval_s = max(0.001, interval_ms / 1000.0)
    if first is None:
        return Settled(None, None, reads, 0.0, NOTHING, False)
    while True:
        elapsed = now() - started
        if elapsed >= cap_s:
            return Settled(
                previous, first, reads, elapsed * 1000.0, CAP, False, also_stable=False, also_reads=also_reads
            )
        sleep(min(interval_s, max(0.0, cap_s - elapsed)))
        current = read()
        reads += 1
        if current is None:
            # A read that came back empty is not agreement: the capture dropped a
            # frame, and the last real one is what the caller gets.
            continue
        if also is not None:
            current_also = also()
            if current_also is not None and previous_also is not None:
                also_reads += 1
                if not agree_also(current_also, previous_also):
                    # The pixels agreed and the tree is still arriving. Keep reading:
                    # this is the screen a person is still waiting for.
                    previous = current
                    previous_also = current_also
                    continue
            if current_also is not None:
                previous_also = current_also
        elapsed = now() - started
        if elapsed >= floor_s and agree(current, previous):
            return Settled(current, first, reads, elapsed * 1000.0, STABLE, True, also_reads=also_reads)
        previous = current


def settled_after(settled: Settled) -> str:
    """One sentence for the trace: how long the wait was and whether it settled."""
    if settled.reason == NOTHING:
        return "no screen to read, so nothing was waited for"
    took = f"{settled.waited_ms:.0f} ms over {settled.reads} read{'s' if settled.reads != 1 else ''}"
    if settled.stable:
        return f"the screen settled after {took}"
    if not settled.also_stable and settled.also_reads:
        # The pixels stopped and the controls were still arriving: naming which one
        # did not settle is the difference between a slow app and a live desktop.
        return f"the screen stopped moving but its controls were still filling in after {took}"
    return f"the screen was still changing after {took}, so I used the last frame"
