"""The paint lane in the session: it opens the app, draws, and reads the page back.

What this holds is the plumbing, not the drawing: that the lane emits the `open`
first, that the strokes it posts are the ones `paint.py` planned for the page the
frame actually showed, and that a run whose ink did not land is recorded as
unverified instead of done. The drawing itself reaching a real canvas is
`scripts/ci/paint_donkey.py` on a real desktop; a test is not that.

The session is faked the way `tests/test_media_lane.py` fakes it for the media
lane: the client, the frame ring and the brain are replaced, and the real
`run_paint` runs.
"""

from __future__ import annotations

import asyncio
from io import BytesIO
from typing import Any

from PIL import Image, ImageDraw

from drishti import paint
from drishti.engine.types import Frame
from drishti.server.session import Session


class Task:
    def __init__(self, task_id: int, title: str) -> None:
        self.id = task_id
        self.title = title
        self.status = "active"


class Store:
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
        self.status = "stopped"


class Ring:
    """The frames the lane can see, with the same wait the real ring offers."""

    def __init__(self) -> None:
        self.frames: list[Frame] = []
        self._seq = 0

    def push(self, image: Image.Image) -> Frame:
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        self._seq += 1
        frame = Frame(jpeg=buffer.getvalue(), width=image.width, height=image.height, t=0.0, seq=self._seq)
        self.frames.append(frame)
        return frame

    def newest(self) -> Frame | None:
        return self.frames[-1] if self.frames else None

    async def wait_for(self, predicate: Any, timeout: float, poll: Any = None) -> Frame | None:
        for frame in self.frames:
            if predicate(frame):
                return frame
        return None


class Brain:
    """A brain that does what the lines say to a picture, so the check has pixels."""

    def __init__(self, lane: Lane) -> None:
        self.lane = lane
        self.lines: list[str] = []

    async def raw(self, lines: list[str]) -> None:
        self.lines.extend(lines)
        if lines and lines[0].startswith("open"):
            self.lane.ring.push(self.lane.page)
            return
        if not self.lane.draws:
            self.lane.ring.push(self.lane.page.copy())
            return
        image = self.lane.page.copy()
        pen = ImageDraw.Draw(image)
        for line in lines:
            _, x1, y1, x2, y2 = line.split()
            pen.line((int(x1), int(y1), int(x2), int(y2)), fill="black", width=3)
        self.lane.ring.push(image)


class Lane(Session):
    """A session with the client, the ring and the brain replaced."""

    def __init__(self, *, draws: bool = True, mode: str = "background") -> None:
        self.cfg = type("Cfg", (), {"max_seconds": 10})()
        self.mode = mode
        self.tasks = Store()
        self.stopped: set[int] = set()
        self.current: Any = None
        self.emitted: list[tuple[str, dict[str, Any]]] = []
        self.ring = Ring()
        self.brain_calls = 0
        self.advanced = 0
        self.draws = draws
        self.page = Image.new("RGB", (900, 700), (90, 100, 112))
        ImageDraw.Draw(self.page).rectangle((30, 80, 829, 639), fill="white")

    def brain(self, *_args: Any, **_kwargs: Any) -> Brain:
        self.brain_calls += 1
        return Brain(self)

    async def publish_tasks(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    async def emit(self, kind: Any, **data: Any) -> None:
        self.emitted.append((kind, data))

    async def label(self, _value: Any) -> None:
        return None

    async def _run_next_queued(self) -> None:
        self.advanced += 1

    async def task_crashed(self, _task: Any, exc: Exception) -> None:
        self.tasks.note(f"crashed: {exc}", 1)
        self.emitted.append(("error", {"message": str(exc)}))


def run(*, draws: bool = True) -> Lane:
    lane = Lane(draws=draws)
    task = Task(1, "paint open chesi donkey veyyi")
    request = paint.request("paint open chesi donkey veyyi")
    assert request is not None
    asyncio.run(lane.run_paint(task, request))
    return lane


def test_the_lane_opens_the_paint_app_before_it_draws() -> None:
    lane = run()
    assert lane.brain_calls == 1
    assert lane.tasks.status == "done", lane.tasks.notes
    assert lane.advanced == 1, "a paint task must advance the queue"
    assert lane.current is None


def test_the_strokes_are_the_ones_planned_for_the_page_the_frame_showed() -> None:
    lane = Lane()
    task = Task(1, "draw a donkey in paint")
    request = paint.request("draw a donkey in paint")
    assert request is not None
    asyncio.run(lane.run_paint(task, request))
    frame = lane.ring.frames[0]
    drawing = paint.from_frame(frame, request)
    assert lane.tasks.status == "done", lane.tasks.notes
    assert lane.tasks.notes and lane.tasks.notes[0].startswith("a donkey")
    # The second frame is the page with the drawing on it, so the check passes only
    # because the strokes that were posted are the ones the plan made.
    report = paint.verify_frames(lane.ring.frames[0], lane.ring.frames[-1], drawing)
    assert report.ok, report.reason


def checkerboard(size: tuple[int, int] = (900, 700)) -> Image.Image:
    """A screen with no page in it: no flat region for a paint app to be drawing on."""
    image = Image.new("RGB", size, (90, 100, 112))
    pen = ImageDraw.Draw(image)
    for y in range(0, size[1], 20):
        for x in range(0, size[0], 20):
            if (x // 20 + y // 20) % 2:
                pen.rectangle((x, y, x + 19, y + 19), fill="white")
    return image


def test_a_page_that_never_appears_is_an_error_not_a_done() -> None:
    lane = Lane()
    lane.page = checkerboard()  # no page in any frame, however long it waits
    task = Task(1, "draw a donkey in paint")
    request = paint.request("draw a donkey in paint")
    assert request is not None
    asyncio.run(lane.run_paint(task, request))
    assert lane.tasks.status == "stopped"
    assert lane.emitted and lane.emitted[0][0] == "error"
    assert "page" in lane.emitted[0][1]["message"]
    assert lane.advanced == 1


def test_ink_that_did_not_land_is_unverified_not_done() -> None:
    lane = run(draws=False)
    assert lane.tasks.status == "unverified", lane.tasks.notes
    assert lane.tasks.notes and lane.tasks.notes[0].startswith("unverified:")
    assert any(kind == "task.unverified" for kind, _ in lane.emitted)
