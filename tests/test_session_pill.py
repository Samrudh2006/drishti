"""The panel a served session shows: the plan, the step in flight, and the ack.

`run.bat` starts `drishti serve`, and that path had no panel: the feed that turns a
posted line and its acknowledgement into a step was written and tested, and the
session never called it, so the one thing a person watches while it works was
missing from the run most people start. These tests drive the session itself, with
a recorder for a websocket and a list for the painter, and the sink with a session
that has a feed, so what they assert is the state a person would see rather than
that a function was called.
"""

from __future__ import annotations

import asyncio
import json
from io import BytesIO
from typing import Any

from PIL import Image

from drishti.clock import SessionClock
from drishti.config import Config
from drishti.engine.commands import Command
from drishti.engine.sink import ClientSink
from drishti.engine.types import Frame
from drishti.pill.feed import PillFeed
from drishti.server.session import Session


class Ws:
    """A websocket that keeps what the brain sent."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))


def session() -> Session:
    return Session(Config(), ws=Ws())


def painted(s: Session) -> list[Any]:
    """Every model the session handed to its painter, newest last."""
    seen: list[Any] = []
    s.on_paint = seen.append
    return seen


# ------------------------------------------------------------ the session's panel


def test_a_served_session_has_a_panel_and_a_way_to_show_it() -> None:
    s = session()
    assert isinstance(s.pill, PillFeed)
    seen = painted(s)
    s.pill.command("click #1")
    s.paint()
    assert seen, "paint() handed nothing to the painter"
    assert seen[-1] is s.pill.model, "the painter is given the feed's own model, not a copy"


def test_the_plan_is_shown_before_any_of_it_runs() -> None:
    s = session()
    seen = painted(s)
    s.pill.started("type the line into Notepad")
    s.pill.titled("type the line into Notepad")
    s.pill.plan_shown(['focus #2', 'type #2 "hello"', 'done "typed"'])
    s.paint()
    assert [step.state for step in seen[-1].steps] == ["pending", "pending", "pending"]
    assert seen[-1].title == "type the line into Notepad"


def test_a_posted_line_is_the_step_running_and_its_ack_ticks_that_step() -> None:
    s = session()
    seen = painted(s)
    s.pill.plan_shown(['focus #2', 'type #2 "hello"'])
    s.pill.command('type #2 "hello"')
    s.paint()
    assert s.pill.running_step() == 'type #2 "hello"'
    s.pill.result(True)
    s.paint()
    assert [step.state for step in seen[-1].steps] == ["pending", "done"]
    assert s.pill.running_step() == ""


def test_a_refused_line_marks_the_step_failed_and_stops_the_plan_there() -> None:
    s = session()
    s.pill.plan_shown(["click #1", "click #2", "click #3"])
    s.pill.command("click #1")
    s.pill.result(False)
    s.paint()
    assert [step.state for step in s.pill.model.steps] == ["failed", "pending", "pending"]
    assert s.pill.running_step() == "", "nothing is running after a refusal"


def test_a_painter_that_raises_does_not_take_the_session_down() -> None:
    s = session()

    def broken(model: Any) -> None:
        raise RuntimeError("no display")

    s.on_paint = broken
    s.pill.command("click #1")
    s.paint()  # must not raise: a panel is a view of the work, not a condition of it
    assert s.pill.running_step() == "click #1"


# ------------------------------------------------------------ the sink feeds it


def picture(width: int = 200, height: int = 120) -> Frame:
    buffer = BytesIO()
    Image.new("RGB", (width, height), (10, 10, 10)).save(buffer, "PNG")
    return Frame(jpeg=buffer.getvalue(), width=width, height=height, t=0.0, meta={"display": 0})


class Ring:
    def __init__(self, newest: Frame) -> None:
        self.newest_frame = newest

    def newest(self) -> Frame:
        return self.newest_frame


class PilledSession:
    """A session with the parts the sink touches, and a feed to watch."""

    def __init__(self, reply: dict[str, Any]) -> None:
        self.clock = SessionClock()
        self.mode = "background"
        self.local = False
        self.cmd_id = "c_000000000007"
        self.sent_cmd_id: str | None = None
        self.ring = Ring(picture())
        self.acted: list[tuple[float, str, str]] = []
        self.action_times: list[dict[str, Any]] = []
        self.last_scroll: tuple[float, int, int] | None = None
        self.emitted: list[tuple[str, dict[str, Any]]] = []
        self.labels: list[str] = []
        self.pill = PillFeed()
        self.paints = 0
        self._reply = reply

    def paint(self) -> Any:
        self.paints += 1
        return self.pill.model

    async def emit(self, kind: str, **data: Any) -> None:
        self.emitted.append((kind, data))

    async def request(self, cmd_id: str, kind: str, timeout: int, **payload: Any) -> dict[str, Any] | None:
        return self._reply

    async def label(self, text: str) -> None:
        self.labels.append(text)

    def validate_mode(self, mode: str) -> None:
        if mode not in ("background", "dry-run", "guide", "drive"):
            raise ValueError(f"bad mode {mode}")

    def scripted_ok(self, mode: str) -> bool:
        return mode == "dry-run"

    async def publish_tasks(self) -> None:
        return None


def click() -> Command:
    return Command(verb="click", args={"x": 10, "y": 10}, raw="click 10 10")


def test_the_sink_shows_the_line_it_posts_and_ticks_it_when_the_client_answers() -> None:
    s = PilledSession({"ok": True, "at": 5.0})
    asyncio.run(ClientSink(s).execute(click(), picture()))
    assert [step.state for step in s.pill.model.steps] == ["done"]
    assert s.pill.model.steps[0].text == "click 10 10"
    assert s.paints >= 2, "the line and its answer are each worth a paint"


def test_the_sink_marks_a_refused_line_failed_rather_than_done() -> None:
    s = PilledSession({"ok": False, "error": "no such control"})
    asyncio.run(ClientSink(s).execute(click(), picture()))
    assert [step.state for step in s.pill.model.steps] == ["failed"]
    assert s.pill.running_step() == ""
