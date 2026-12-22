"""An unverified run: the store and the wire say the same thing.

The done check refuses a claim it cannot see, and the engine says so: the result
arrives with status "unverified" and the model's own claim kept beside it. What
the session then does with that ending is this file's subject, and it used to do
two things at once:

  * it added the task to its stopped set, so the state the client was given was
    "stopped" while the brain's own sentence said "Task ended without verification";
  * it called TaskStore.done afterwards, outside the branch, so the store wrote
    "done" over the status it had just set - a false success one layer below the
    one the engine had just refused.

The brain here returns the status directly, which is the honest way to reach the
ending: the session's job is what happens to a result, not how the result was
reached. Everything the lane touches before that ending - capture, the element
table, the preview - is stubbed, and the task store and the wire are real.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from drishti.config import Config
from drishti.engine import consent
from drishti.server.session import Session


class Ws:
    """A client connection that keeps what the session sends it."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))


class Result:
    def __init__(self, status: str, summary: str = "", error: str = "") -> None:
        self.status = status
        self.summary = summary
        self.error = error
        self.turns = 1
        self.commands = 1


class Brain:
    """The planner, reduced to what the ending reads."""

    def __init__(self, result: Result) -> None:
        self.result = result
        self.said: list[str] = []
        self.confirmed: list[str] = []
        self.recording = None
        self.cfg = type("Cfg", (), {"guide": False})()

    async def run(self, _task: str) -> Result:
        return self.result


async def _noop(*_args: Any, **_kwargs: Any) -> None:
    return None


def run_one(tmp_path: Path, result: Result) -> tuple[Session, Ws, Any]:
    cfg = Config()
    cfg.data_dir = str(tmp_path / "data")
    cfg.runs_dir = str(tmp_path / "runs")
    (tmp_path / "data").mkdir()
    (tmp_path / "runs").mkdir()
    ws = Ws()
    # The screen question is not this file's subject, and this client never answers
    # one: a person who has already agreed is the real case with no question in it.
    consent.record(cfg)
    session = Session(cfg, ws=ws)
    task = session.tasks.add("turn the switch on", activate=True)
    # Everything the lane does before the ending that needs a screen or a model.
    session.fresh = _noop  # type: ignore[method-assign]
    session.label = _noop  # type: ignore[method-assign]
    session.start_capture = lambda *_a, **_k: None  # type: ignore[method-assign]
    session.refresh_elements = lambda: None  # type: ignore[method-assign]
    session._run_next_queued = _noop  # type: ignore[method-assign]

    async def wait_first() -> bool:
        return True

    session.ring.wait_first = wait_first  # type: ignore[method-assign]

    async def preview(_brain: Any, _task: Any) -> Result:
        return result

    session._preview_then_run = preview  # type: ignore[method-assign]
    asyncio.run(session.plan(Brain(result), task))
    return session, ws, task


def states(ws: Ws) -> list[Any]:
    return [event["data"]["state"] for event in ws.sent if event["type"] == "task.updated"]


def test_an_unverified_run_is_unverified_in_the_store_and_on_the_wire(tmp_path: Path) -> None:
    session, ws, task = run_one(tmp_path, Result("unverified", summary="clicked the switch"))
    stored = session.tasks.get(task.id)
    assert stored is not None
    assert stored.status == "unverified", (
        "the engine refused a done it could not see; the store writing done over it is the same "
        f"false success one layer down (status was {stored.status!r})"
    )
    assert task.id not in session.stopped, "a run that was carried out is not a stopped run"
    seen = states(ws)
    assert seen and seen[-1] == "unverified", seen
    assert "stopped" not in seen and "done" not in seen, seen
    told = [event["data"] for event in ws.sent if event["type"] == "error"]
    assert told and told[-1]["code"] == "unverified", told
    assert "without verification" in told[-1]["message"], told[-1]


def test_a_done_run_is_still_done(tmp_path: Path) -> None:
    """The other half of the same line: nothing here relabels a real done."""
    session, ws, task = run_one(tmp_path, Result("done", summary="clicked the switch"))
    stored = session.tasks.get(task.id)
    assert stored is not None and stored.status == "done", stored
    seen = states(ws)
    assert seen and seen[-1] == "done", seen
