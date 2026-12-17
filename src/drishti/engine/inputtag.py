"""Telling our own input apart from the person's, so a takeover is the person's.

Every input this product posts goes through the same OS queue as the person's own
typing. A detector that watches that queue and stops the run on "a key the agent did
not plan" will therefore see our own keys, and a run that pauses on human input pauses
on itself. That is the bug this closes: each batch we post carries a signature, and a
detector that sees the signature knows the input was ours.

The rule has one exception, and it is the one that matters: a person typing *during*
one of our batches is still a takeover. Their events do not carry the signature, so
they are not ours however close they arrive to ours. The signature marks the input we
posted, never a time window in which all input is ignored.

The value is the `dwExtraInfo` a Windows hook reads back on `SendInput`; on the other
platforms the same value rides the event source field. It is a constant of the build,
not a secret: it only has to be unlikely to collide with another program's.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

# The signature every input event this product posts carries. `DRSH` plus a version
# byte: readable in a debugger, and not a value another tool would pick by accident.
SIGNATURE = 0x44525348
VERSION = 1

OURS = "ours"
PERSON = "person"
UNKNOWN = "unknown"


def marked(event: Any) -> bool:
    """Whether this input event was posted by us.

    `event` is whatever the backend posts or the hook reports: an `OSEvent` with
    `extra`, or a raw integer `dwExtraInfo`. A value that is not ours - including a
    missing one - is not evidence either way, and `source` decides.
    """
    extra = getattr(event, "extra", event)
    return isinstance(extra, int) and (extra & 0xFFFFFFFF) == SIGNATURE


def source(event: Any) -> str:
    """Who sent this event: us, the person, or something we cannot name."""
    if marked(event):
        return OURS
    extra = getattr(event, "extra", event)
    if extra in (None, 0):
        return PERSON
    return UNKNOWN


@dataclass(frozen=True)
class Takeover:
    """What a batch of input events says about the person taking over."""

    person_events: int
    our_events: int
    unknown_events: int

    @property
    def taken(self) -> bool:
        """The person typed or moved during our batch.

        Only the person's own events count. Ours are the run's own input, and an event
        we cannot attribute is not counted either: stopping a run on a mystery is how a
        detector that cannot see its own input ends up stopping every run.
        """
        return self.person_events > 0

    def sentence(self) -> str:
        if not self.taken:
            return ""
        return "you took over, so I stopped"


def read(events: Iterable[Any]) -> Takeover:
    """Count a batch of input events by who sent them."""
    counts = {OURS: 0, PERSON: 0, UNKNOWN: 0}
    for event in events:
        counts[source(event)] += 1
    return Takeover(counts[PERSON], counts[OURS], counts[UNKNOWN])
