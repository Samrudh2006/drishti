"""A provider: work a program does better than a pointer.

The screen is the right route when there is no API. When there is one, driving a
window at one frame a second to do what a request does in milliseconds is slow, it is
lossy, and it breaks when a button moves. A provider is the other route: it takes a
structured request, does it, and answers with what happened.

Two rules every provider keeps:

* it verifies, or it refuses. A provider that reports success it did not observe is
  worse than one that does not exist, because the person stops checking;
* it names what failed, in one sentence, with the thing it could not find. "Nothing
  happened" is the answer this module exists to prevent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class Answer:
    """What a provider did, in the shape the brain reports."""

    ok: bool
    said: str
    data: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def refused(cls, said: str) -> "Answer":
        return cls(False, said)


class Provider(Protocol):
    """What a provider is: a name, and one way in."""

    name: str

    def serve(self, request: dict[str, Any]) -> Answer: ...
