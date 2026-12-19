"""A task a person starts must ask for the element table.

The promise the page makes is that Drishti clicks a control by its name rather than
guessing a pixel. That needs the accessibility table, and `refresh_elements()` had
exactly one caller: the `call()` RPC path (observe, run_task, act, decide). A task a
person starts does not go through `call()` - it goes through `plan()` - so on the path
a person actually takes the reader was never asked at all, and the client-exe check
reported `elements: 0` because nothing had looked.

This is a unit test of the wiring: the reader itself is exercised on a real Windows
machine by the client-exe workflow. What it pins is that the task path asks, once,
before the plan is formed.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.pill.feed import PillFeed
from drishti.server.session import Session


class Task:
    def __init__(self) -> None:
        self.id = 1
        self.title = "open Notepad"
        self.status = "active"


_FRAME = object()  # one stand-in frame, so no default is a call


class Ring:
    """The capture ring, holding one frame or none."""

    def __init__(self, frame: Any) -> None:
        self.frame = frame
        self.waited = 0

    async def wait_first(self, timeout: float = 5.0) -> Any:
        self.waited += 1
        return self.frame


class Planned(Session):
    """A session that runs `plan()` with everything but the wiring faked."""

    def __init__(self, frame: Any = _FRAME) -> None:
        self.cfg = type("Cfg", (), {"max_seconds": 5, "guide": False})()
        self.tasks = type("Store", (), {"note": lambda *a: None, "done": lambda *a: None})()
        self.guide_history: list[Any] = []
        self.refreshed = 0
        self.planned_after = None
        self.order: list[str] = []
        self.ring = Ring(frame)
        # `Session.__init__` sets these two, and `plan()` reads the first of them where it
        # asks the model. The stand-in skips `__init__`, so it carries them itself rather
        # than leaving the wiring it is testing to trip over a missing attribute.
        self.spoken: Any = None
        self.spoken_log: Any = None
        # The stand-in skips `__init__`, which is where the real session gets its
        # pill feed, and `plan()` paints into it.
        self.pill = PillFeed()
        # And the paint hook it installs, which the stand-in has no client for.
        self.on_paint: Any = None
        # The mode `plan()` reads before it offers a saved skill: a stand-in that skipped
        # `__init__` has to carry it too, or the wiring under test trips over the stub.
        self.mode = "act"
        # Skills already shown this session; empty here, so a saved skill would be shown.
        self.skills_previewed: set[str] = set()
        # The repeat question the session asks when a remembered run has a gap. The
        # stand-in skips `__init__`, and `plan()` reads this slot before it plans, so it
        # carries it too - None means no question is open.
        self.pending_repeat: Any = None

    async def publish_tasks(self, *_a: Any, **_k: Any) -> None:
        self.order.append("publish")

    async def label(self, _value: Any) -> None:
        return None

    async def fresh(self) -> None:
        return None

    def start_capture(self, op: str) -> None:
        self.order.append(f"capture:{op}")

    def refresh_elements(self) -> None:
        # The real one reads the Windows tree. Here it only records that it was asked,
        # and in what order relative to the plan being formed.
        self.order.append("elements")
        self.refreshed += 1

    async def _preview_then_run(self, _b: Any, _t: Any) -> Any:
        self.planned_after = self.refreshed
        raise RuntimeError("stop here: the plan itself is not what this test is about")


def run_plan(frame: Any = _FRAME) -> Planned:
    session = Planned(frame)
    try:
        asyncio.run(session.plan(object(), Task()))
    except Exception:
        # `plan()` goes on to publish a result, a store and a label. None of that is
        # this test's subject: the assertion is about what happened before the plan.
        pass
    return session


def test_the_task_path_asks_for_the_element_table_before_it_plans() -> None:
    session = run_plan()
    assert session.refreshed == 1, (
        "the task path never asked for the element table, so a task a person starts "
        "plans without a single named control"
    )
    assert session.planned_after == 1, "the reader was asked after the plan was formed, not before"


class Said(Planned):
    """A session whose run says something, and which records what it emits."""

    def __init__(self) -> None:
        super().__init__()
        self.emitted: list[tuple[str, str]] = []

    async def emit(self, kind: str, **data: Any) -> None:
        self.emitted.append((kind, str(data.get("text", ""))))

    async def _preview_then_run(self, b: Any, _t: Any) -> Any:
        b.said.append("Notepad is open")
        return type("Result", (), {"status": "planned", "summary": "", "error": None})()


def test_what_the_run_said_reaches_the_client_as_say_events() -> None:
    """The client builds its transcript from `say` events, and from nothing else.

    A run whose lines were only in `b.said` reached a person as "transcript: (none)" -
    a working run reported as broken. The brain emitted exactly one `say` before this,
    a hardcoded notice, so no run's own words ever got there.
    """
    session = Said()
    brain = type("Brain", (), {"cfg": type("Cfg", (), {"guide": False})(), "said": []})()
    try:
        asyncio.run(session.plan(brain, Task()))
    except Exception:
        pass
    texts = [text for kind, text in session.emitted if kind == "say"]
    assert "Notepad is open" in texts, f"the run's own words never reached the client: {session.emitted}"


def test_a_frame_is_waited_for_before_the_table_is_read() -> None:
    """Run 50030085292, task 1: `elements: not read (no frame yet)`.

    Capture had started, but `refresh_elements()` ran before the first frame landed,
    so the first task planned with no names at all and the table only appeared for the
    second task. The order this pins: capture, then wait for a frame, then the read.
    """
    session = run_plan()
    steps = session.order[session.order.index("capture:run_task") :]
    assert steps[:2] == ["capture:run_task", "elements"], (
        f"the table was read before a frame was waited for: {session.order}"
    )
    assert session.ring.waited == 1, "no frame was waited for, so the first task can plan blind again"


def test_the_plan_sees_a_table_when_a_frame_arrives() -> None:
    """The first task's plan is formed after the table was read, not before."""
    session = run_plan()
    assert session.planned_after == 1
    assert session.order.index("elements") < session.order.index("publish") or session.order.count("publish") > 1


def test_the_element_count_is_sent_again_once_it_is_known() -> None:
    """The brain said 26 and the client counted 0, each honest about a different
    question. The count rides `task.updated`, and the first publish went out before
    the table was read, so the count has to be sent again after it."""
    session = run_plan()
    publishes = [i for i, step in enumerate(session.order) if step == "publish"]
    reads = [i for i, step in enumerate(session.order) if step == "elements"]
    assert reads, "the table was never read"
    assert max(publishes) > reads[0], (
        f"the element count was never sent after the table was read: {session.order}"
    )
