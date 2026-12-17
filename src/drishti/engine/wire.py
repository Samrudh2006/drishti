"""The client's command protocol, as our engine has to speak it.

The client does not just run a line: it acknowledges one. Every line the brain sends
carries an id (`c_000000000001`), the client posts the input and answers with that id,
and a line whose frame was already stale when it was sent is refused rather than
clicking at a place that has moved. A stop pressed by the user is checked again after
the last await, before anything is posted.

This module is that contract, small and testable, so our engine can speak it instead of
the session having to bolt it on. It is the piece that was missing between "our loop
agrees with theirs" and "our loop can take a live session".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .frameage import age_ms

# The client's id shape. Kept exactly as the vendored session writes it, because the
# client parses it.
ID_TEMPLATE = "c_{:012d}"


def command_id(serial: int) -> str:
    return ID_TEMPLATE.format(max(1, int(serial)))


@dataclass
class CommandIds:
    """Hands out one id per line, in order, never repeating one."""

    serial: int = 0

    def next(self) -> str:
        self.serial += 1
        return command_id(self.serial)


@dataclass(frozen=True)
class Ack:
    """What the client said about one line."""

    cmd_id: str
    ok: bool
    error: str = ""


@dataclass
class Wire:
    """Posts lines to the client: id first, stop check, staleness, then the sink."""

    sink: Any
    stopping: Callable[[], bool] = lambda: False
    stale_after_ms: int = 2000
    ids: CommandIds = field(default_factory=CommandIds)
    posted: list[str] = field(default_factory=list)
    awaiting: set[str] = field(default_factory=set)
    # The session clock, when the caller has one. With it, a frame handed to `post`
    # is aged from its own capture time and the staleness rule applies by itself; a
    # caller that measures the age itself still passes `frame_age_ms` and this is
    # not consulted. Without it the age is 0, which is the old behaviour.
    now: Callable[[], float] | None = None

    def post(self, decision: Any, frame: Any = None, *, frame_age_ms: int | None = None) -> tuple[bool, str]:
        """Send one line. Returns (sent, reason). Never sends after a stop."""
        if self.stopping():
            return False, "stopped by the user"
        if frame_age_ms is None:
            frame_age_ms = 0
            if frame is not None and self.now is not None:
                age = age_ms(frame, self.now())
                frame_age_ms = int(age) if age is not None else 0
        if frame_age_ms > self.stale_after_ms:
            # The screen moved after this frame was read: the coordinates in the line
            # belong to the old screen.
            return False, f"the frame is {frame_age_ms} ms old, so the target may have moved"
        cmd_id = self.ids.next()
        self.posted.append(cmd_id)
        self.awaiting.add(cmd_id)
        if hasattr(self.sink, "s"):
            try:
                self.sink.s.cmd_id = cmd_id
            except (AttributeError, TypeError):
                pass
        if hasattr(decision, "cmd_id"):
            try:
                object.__setattr__(decision, "cmd_id", cmd_id)
            except (AttributeError, TypeError):
                pass
        return True, cmd_id

    def resolve(self, ack: Ack) -> bool:
        """The client answered. True when it was a line we were waiting for."""
        if ack.cmd_id not in self.awaiting:
            return False
        self.awaiting.discard(ack.cmd_id)
        return ack.ok

    def unanswered(self) -> list[str]:
        return sorted(self.awaiting)


def post_all(wire: Wire, decisions: list[Any], *, frame_age_ms: int | None = None) -> list[tuple[bool, str]]:
    """Post a turn's lines in order, stopping at the first refusal."""
    results: list[tuple[bool, str]] = []
    for decision in decisions:
        sent, reason = wire.post(decision, frame_age_ms=frame_age_ms)
        results.append((sent, reason))
        if not sent:
            break
    return results
