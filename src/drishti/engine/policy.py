"""Two client-visible rules our engine has to keep: Guide mode, and drawing limits.

Both are refusals, and both are the kind that must happen *before* the client sees the
line - a Guide session that acts has already acted, and a drawing past its limit has
already put ink on the screen.

**Guide mode** teaches: it shows where something is and never acts. Acting lines are
refused here with a reason, so the client never receives them.

**Drawing limits** keep one turn from becoming a thousand mouse moves: at most N strokes
and at most M move points in a stroke, counted per turn. Past the limit the line is
refused, and the next turn can finish the drawing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# In Guide mode these are allowed: showing, not doing. Everything else is refused.
GUIDE_VERBS = frozenset({"point", "say", "done", "note", "task", "wait", "inspect", "answer", "label", "step", "box", "circle", "ellipse", "arrow", "clear", "erase"})

# The number the prompt tells the model, and the number enforced here, are the same one:
# `engine/commands.py` holds it, the prompt section is built from it, and this module
# enforces it. They were 6 and 12, so a model told six strokes could send twelve and the
# guard never fired on the seventh.
MAX_STROKES_PER_TURN = 6
MAX_POINTS_PER_STROKE = 60

# The shapes that are a stroke of their own; a `move` while the mouse is held is a
# point on the stroke being drawn.
_STROKE_VERBS = frozenset({"drag", "circle", "ellipse", "arrow", "box"})


def guide_refusal(decision: Any, *, mode: str) -> str:
    """Why Guide mode refuses this line, or '' when it may be shown."""
    if (mode or "") != "guide":
        return ""
    verb = getattr(decision, "verb", "")
    target = getattr(decision, "target", "")
    if verb in GUIDE_VERBS:
        return ""
    if verb == "ink" and target in GUIDE_VERBS:
        return ""
    return (
        f"Guide mode shows and does not act, so {verb or 'that line'} was not sent. "
        "Switch to Background or Drive to let it act."
    )


@dataclass
class StrokeBudget:
    """How much drawing one turn may do, counted as it goes."""

    max_strokes: int = MAX_STROKES_PER_TURN
    max_points: int = MAX_POINTS_PER_STROKE
    strokes: int = 0
    points: int = 0
    refused: int = 0
    reasons: list[str] = field(default_factory=list)

    def reset(self) -> None:
        self.strokes = 0
        self.points = 0
        self.reasons = []

    def check(self, decision: Any) -> str:
        """Count this line, or say why it is past the limit. '' means it may run."""
        verb = getattr(decision, "verb", "")
        if verb in _STROKE_VERBS or (verb == "ink" and getattr(decision, "target", "") in _STROKE_VERBS):
            self.strokes += 1
            self.points = 0
            if self.strokes > self.max_strokes:
                self.refused += 1
                self.reasons.append(f"more than {self.max_strokes} strokes in one turn")
                return self.reasons[-1]
            return ""
        if verb == "move":
            self.points += 1
            if self.points > self.max_points:
                self.refused += 1
                self.reasons.append(f"more than {self.max_points} points in one stroke")
                return self.reasons[-1]
        return ""

    @property
    def used(self) -> tuple[int, int]:
        return self.strokes, self.points
