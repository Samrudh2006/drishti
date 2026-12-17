"""Every lane that hands a line to the sink says so, and checks the change.

The engine run of 2026-12-17 finished five scenarios and reported them all as carried
out, but only two of them printed a change check: the other three went through the
session's instant lane, which reached the client without saying that a task had started
or what the screen did afterwards. A report that reads clean with no evidence under it
is the failure these tests exist to catch.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from drishti.engine.adapter import Outcome
from drishti.engine.session import SessionOurBrain


class Frame:
    """One frame as the ring hands it over: a sequence, a size, and what it knows."""

    def __init__(self, seq: int) -> None:
        self.seq = seq
        self.width = 100
        self.height = 100
        self.jpeg = b""
        self.t = 0.0
        self.display = None

    # No `windows` and no `changed` here on purpose: the ring's own frame does not have
    # them either, and a fake that has more than the real thing is why the first run of
    # this check printed "could not read the ring" in three scenarios while the test
    # passed. What the check reads must be built from what the ring actually hands over.


class Screen:
    """A ring whose frame moves on when a line is carried out."""

    def __init__(self, seq: int = 4) -> None:
        self.seq = seq

    def newest(self) -> Any:
        return Frame(self.seq)

    def latest(self, _n: int = 1) -> list[Any]:
        return [self.newest()]


class Session(SessionOurBrain):
    """The parts of a session the instant lane touches, and nothing else."""

    def __init__(self, *, fails: bool = False) -> None:
        self.ring = Screen()
        self.elements = None
        self.timings = []
        self.confirmed = []
        self.sent: list[str] = []
        self.fails = fails
        self.config = SimpleNamespace(app_response_timeout_s=0.05, done_needs_change=True, max_turns=6)

    def _min_area(self) -> int:  # type: ignore[override]
        return 0

    def _execute(self, decision: Any) -> Any:  # type: ignore[override]
        self.sent.append(str(decision.raw))
        # The client answers the line and posts a frame of what the screen looks like
        # afterwards: a newer sequence, which is what the change check measures.
        self.ring.seq += 1
        if self.fails:
            return Outcome(False, detail="WindowsRefused: nosuchapp.exe is not on this machine")
        return Outcome(True, detail="sent open")


def run(brain: Session, lines: list[str]) -> str:
    import contextlib
    import io

    captured = io.StringIO()
    with contextlib.redirect_stdout(captured):
        asyncio.run(brain.raw(lines))
    return captured.getvalue()


def test_the_instant_lane_says_the_task_started() -> None:
    """Without this line a lane can act and leave nothing to check the action against."""
    brain = Session()
    trace = run(brain, ['open "Notepad"'])
    assert "engine: task starts: 'Direct commands' lane=direct start_seq=4" in trace, trace


def test_the_instant_lane_prints_a_change_check_verdict() -> None:
    brain = Session()
    trace = run(brain, ['open "Notepad"'])
    assert "engine: change check: start_seq=4 newest_seq=5 newer=True" in trace, trace


def test_the_instant_lane_says_how_the_task_ended() -> None:
    brain = Session()
    trace = run(brain, ['open "Notepad"'])
    assert "engine: task ended: 'Direct commands' lane=direct moved=" in trace, trace


def test_a_batch_that_stops_on_a_line_that_did_not_run_still_prints_the_verdict() -> None:
    """The failure scenario's shape: the line was refused, and the screen still changed."""
    brain = Session(fails=True)
    trace = run(brain, ['open "nosuchapp.exe"'])
    assert "engine: task starts: 'Direct commands' lane=direct" in trace, trace
    assert "engine: change check: start_seq=4 newest_seq=5" in trace, trace
    assert "engine: task ended: 'Direct commands' lane=direct moved=" in trace, trace
