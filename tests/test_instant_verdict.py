"""What an instant task's own evidence supports: done, or unverified.

The instant lane computes a change check, prints it, and threw it away: the task ended
`done` whatever the screen did or could not be read, while a planner-lane task has the
same check enforced. So "done" meant two different things in one run and the report
could not tell them apart.

These tests drive the real `run_instant` with a session whose only parts that are faked
are the ones that talk to a client, a ring and a store. Nothing here is more capable
than the real path: the brain stub has exactly the attributes `run_instant` reads.
"""

from __future__ import annotations

import asyncio
from typing import Any


from drishti.server import session as session_module
from drishti.server.session import Session


class Task:
    def __init__(self, task_id: int, title: str) -> None:
        self.id = task_id
        self.title = title
        self.status = "active"


class Store:
    """Only the calls run_instant makes, with the status they leave behind."""

    def __init__(self) -> None:
        self.status: str | None = None
        self.notes: list[str] = []

    def note(self, text: str, _task_id: Any) -> None:
        self.notes.append(text)

    def done(self, _task_id: Any) -> None:
        self.status = "done"

    def unverified(self, _task_id: Any) -> None:
        self.status = "unverified"

    def stop(self, _task_id: Any) -> None:
        """The real store has this; a double without it is less capable than the thing."""
        self.status = "stopped"


class Brain:
    """The instant lane's brain: raw() runs the batch and keeps the verdict."""

    def __init__(self, verdict: Any, reason: str = "", human: str = "") -> None:
        self.change_verdict = verdict
        # The line the pill shows, in the product's voice.
        self.change_human = human
        # The sentence the change check measured, when it left one. The real brain
        # has it; a stub without it would be less capable than the real thing and
        # would hide a reason the pill is supposed to show.
        self.change_reason = reason
        self.timings: list[Any] = []
        self.confirmed = ['open "Notepad" (ok)']
        self.cfg = type("Cfg", (), {"guide": False})()

    async def raw(self, _lines: Any) -> list[str]:
        # The batch ran and its line was carried out; the verdict is what the change
        # check answered afterwards, which is exactly what the lane used to drop.
        return self.confirmed


class Frame:
    def __init__(self) -> None:
        self.width = 100
        self.height = 100


class Ring:
    def newest(self) -> Any:
        return Frame()

    async def wait_first(self) -> Any:
        return Frame()


class Session(Session):
    """A session with the client, the ring and the store replaced."""

    def __init__(self, verdict: Any, reason: str = "", human: str = "") -> None:
        self.cfg = type("Cfg", (), {"max_seconds": 5, "guide": False})()
        self.ring = Ring()
        self.request_pointer = None
        self.displays = []
        self.tasks = Store()
        self.stopped: set[int] = set()
        self.current: Any = None
        self.emitted: list[tuple[str, dict[str, Any]]] = []
        self.verdict = verdict
        self.reason = reason
        self.human = human

    async def fresh(self) -> None:
        return None

    def pointer_px(self, _frame: Any) -> Any:
        return None

    def brain(self, **_kwargs: Any) -> Any:
        return Brain(self.verdict, self.reason, self.human)

    async def publish_tasks(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    async def emit(self, kind: Any, **data: Any) -> None:
        self.emitted.append((kind, data))

    async def label(self, _value: Any) -> None:
        return None

    async def _run_next_queued(self) -> None:
        return None


def run(verdict: Any, *, lines: list[str] | None = None, reason: str = "", human: str = "") -> Session:
    brain_session = Session(verdict, reason, human)
    lines = lines or ['open "Notepad"']

    def plan(_intent: Any, *_args: Any, **_kwargs: Any) -> list[str]:
        # The real plan() takes `opener` for an open; this stub answers with the
        # lines the test wants and does not care what else the session passes.
        return lines

    original = session_module.instant.plan
    session_module.instant.plan = plan  # type: ignore[assignment]
    try:
        asyncio.run(brain_session.run_instant(Task(1, "open Notepad"), object()))
    finally:
        session_module.instant.plan = original  # type: ignore[assignment]
    return brain_session


def test_a_task_that_changed_nothing_does_not_end_done() -> None:
    assert run(False).tasks.status == "unverified"


def test_a_task_whose_check_could_not_run_does_not_end_done() -> None:
    assert run(None).tasks.status == "unverified"


def test_a_task_that_did_change_the_screen_still_ends_done() -> None:
    assert run(True).tasks.status == "done"


def test_a_second_click_that_moves_nothing_ends_unverified() -> None:
    """The click the client acknowledged and the screen did not react to."""
    assert run(False, lines=['click "640,400"']).tasks.status == "unverified"


def test_a_say_only_instruction_ends_unverified() -> None:
    """Nothing acted, so no screen could have changed: acknowledged is not evidence."""
    assert run(None, lines=['say "the build is green"']).tasks.status == "unverified"


def test_the_unverified_note_says_why_in_words_a_person_can_read() -> None:
    notes = " ".join(run(None).tasks.notes)
    assert "unverified" in notes.lower() or "screen" in notes.lower(), notes


def test_the_note_shows_the_line_the_check_left_for_the_pill() -> None:
    """The pill gets the product's sentence, not the diagnostic one."""
    diagnostic = "no frame was captured after this task started within 1.5s"
    human = "I did not see the screen change, so I cannot say it worked"
    notes = " ".join(run(None, reason=diagnostic, human=human).tasks.notes)
    assert human in notes, notes
    assert "frame" not in notes, notes
    assert "1.5s" not in notes, notes
