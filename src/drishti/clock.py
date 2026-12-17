"""The session clock, and the six clocks one action is measured by.

One action - a command the model wrote and the machine carried out - is timed at
eight marks, and the gaps between them say where the time went (all in ms):

  observation   the frame the model saw -> the request that carried it
  transport     request sent -> response headers back
  inference     headers -> the first token of this command's line
  dispatch      the line is complete -> the input is posted (or mapped, in dry-run);
                this is where the safety gate and any risk decision are paid for
  app_response  the input is posted -> the first frame that changed afterwards
  feedback      that changed frame -> the next request that includes it

plus `line` (first token of the line -> its newline, which is the model writing the
command itself) and `total` (frame seen -> input posted, which is what a person
waiting on the task actually feels).

Every clock is a gap between two marks, so they are written as a table rather than as
eight near-identical expressions: a clock that is added or reordered later is one line
here, and a missing mark is a missing clock rather than a zero.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

# The six clocks the scorecard reads, in the order it prints them.
CLOCKS = ("observation", "transport", "inference", "dispatch", "app_response", "feedback")

# Which two marks each clock is the gap between. `inference` starts at the headers
# when they arrived, and at the request when they did not - see `_inference_from`.
_SPANS: tuple[tuple[str, str, str], ...] = (
    ("observation", "frame_t", "request_t"),
    ("transport", "request_t", "headers_t"),
    ("inference", "_inference_from", "line_start_t"),
    ("dispatch", "line_done_t", "dispatched_t"),
    ("app_response", "dispatched_t", "app_response_t"),
    ("feedback", "app_response_t", "feedback_t"),
    ("line", "line_start_t", "line_done_t"),
    ("total", "frame_t", "dispatched_t"),
)

# How each clock is named on the one-line report.
_LABELS: tuple[tuple[str, str], ...] = (
    ("observation", "obs"),
    ("transport", "net"),
    ("inference", "inf"),
    ("line", "line"),
    ("dispatch", "disp"),
    ("app_response", "app"),
    ("feedback", "fb"),
    ("total", "total"),
)


class SessionClock:
    """Seconds since the session started, on the monotonic clock.

    Monotonic, because a wall clock can jump and a timing that goes backwards is
    worse than no timing. The wall time at the start is kept so a session time can
    still be turned into the clock a person reads.
    """

    def __init__(self) -> None:
        self.t0_mono = time.monotonic()
        self.t0_wall = time.time()

    def now(self) -> float:
        return time.monotonic() - self.t0_mono

    def from_mono(self, mono: float) -> float:
        return mono - self.t0_mono

    def wall(self, t: float) -> float:
        return self.t0_wall + t


def ms(a: float | None, b: float | None) -> float | None:
    """The gap `a` to `b` in milliseconds to one decimal, or None if either is missing.

    A negative gap is reported as it is: it means the marks arrived out of order, and
    hiding that would hide a real bug in the loop.
    """
    if a is None or b is None:
        return None
    return round((b - a) * 1000.0, 1)


@dataclass
class ActionTiming:
    """Session-clock marks (seconds) for one command; the clocks are derived from them."""

    turn: int
    index: int
    command: str
    frame_t: float | None = None
    request_t: float | None = None
    headers_t: float | None = None
    line_start_t: float | None = None
    line_done_t: float | None = None
    dispatched_t: float | None = None
    app_response_t: float | None = None
    feedback_t: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def _inference_from(self) -> float | None:
        """Where inference starts: the headers if they came, else the request."""
        return self.headers_t if self.headers_t is not None else self.request_t

    def clocks(self) -> dict[str, float | None]:
        """Every gap in milliseconds, in the order `_SPANS` lists them."""
        return {name: ms(getattr(self, start), getattr(self, end)) for name, start, end in _SPANS}

    def format(self) -> str:
        """The one line the session log carries: every clock, a dash when missing."""
        clocks = self.clocks()
        parts = []
        for name, short in _LABELS:
            value = clocks[name]
            parts.append(f"{short}={'-' if value is None else f'{value:.0f}'}")
        return " ".join(parts) + " ms"

    def to_dict(self) -> dict[str, Any]:
        """The marks as they were recorded, with the derived clocks beside them."""
        recorded = asdict(self)
        recorded["clocks"] = self.clocks()
        return recorded
