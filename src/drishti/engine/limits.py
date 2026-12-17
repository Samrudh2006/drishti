"""Limits on desktop actions; a retry is still an attempted action."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .commands import MUTATING, Command

ACTION_LIMIT = 40
ACTION_WINDOW_S = 60.0
ACTION_LIMIT_ERROR = "action_rate_limited: too many desktop actions in one minute; no input sent"


@dataclass
class ActionRate:
    limit: int = ACTION_LIMIT
    window_s: float = ACTION_WINDOW_S
    used: deque[float] = field(default_factory=deque)

    def take(self, cmd: Command, now: float) -> bool:
        # Cleanup must always be able to lift held input. Guide marks, stop
        # events, and dry-run recordings are not desktop input attempts.
        if cmd.cleanup_input or (cmd.verb not in MUTATING and cmd.verb != "move"):
            return True
        while self.used and self.used[0] <= now - self.window_s:
            self.used.popleft()
        count = max(1, int(cmd.args.get("count", 1))) if cmd.verb == "click" else 1
        if len(self.used) + count > self.limit:
            return False
        self.used.extend([now] * count)
        return True


def session_action_rate(session: Any) -> ActionRate:
    """A new task or retry in the same session does not reset the rate cap."""
    current = getattr(session, "_action_rate", None)
    if isinstance(current, ActionRate):
        return current
    rate = ActionRate()
    session._action_rate = rate
    return rate
