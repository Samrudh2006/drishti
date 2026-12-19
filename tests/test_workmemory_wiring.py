"""The engine keeps what it did, and the next task is told what the person corrected.

A memory nobody writes to is a file with a nice docstring. These tests drive the real
`SessionOurBrain` with a scripted model and a fake screen, and then read the record back
from disk: what was asked, which app, which steps, how it ended - and, when a line never
reached the client, that it is not in the record at all.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from drishti import workmemory as wm
from drishti.brain.loop import BrainConfig
from drishti.clock import SessionClock
from drishti.engine.safety import SafetyGate
from drishti.engine.session import SessionOurBrain
from drishti.engine.tasks import TaskStore
from drishti.killswitch import KillSwitch

from tests.test_engine_vendored_parity import Provider, Ring, Sink


class FakeSession:
    """The bits of a live session the hooks read."""

    def __init__(self, *, frontmost: str | None = "Notepad") -> None:
        self.state: dict[str, object] = {}
        if frontmost is not None:
            self.state["frontmost_app"] = frontmost
        self.target_app = None
        self.stopped = False
        self.cmd_id = ""
        self.serial = 0


class WireSinkLike(Sink):
    def __init__(self, session: FakeSession) -> None:
        super().__init__()
        self.s = session
        self.stopping = lambda: session.stopped


def brain(
    turns: list[list[str]], memory: wm.Memory | None, session: FakeSession | None = None
) -> tuple[SessionOurBrain, WireSinkLike]:
    session = session or FakeSession()
    sink = WireSinkLike(session)
    built = SessionOurBrain(
        provider=Provider(turns),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        work=memory,
        # The change check is off: this fake screen holds one frame, and what these
        # tests are about is the record, not the done verdict.
        config=BrainConfig(
            dry_run=False, verify_done=False, done_needs_change=False, max_turns=3, early_done_threshold=None
        ),
        printer=lambda message: None,
    )
    return built, sink


def store(tmp_path: Path) -> wm.Memory:
    return wm.Memory.in_data_dir(tmp_path)


def test_a_finished_run_is_kept_with_its_app_and_its_steps(tmp_path: Path) -> None:
    memory = store(tmp_path)
    built, _ = brain([['open "notepad"', 'done "opened it"']], memory)
    result = asyncio.run(built.run("open notepad and save the note"))
    assert result.status == "done"
    runs = memory.runs()
    assert len(runs) == 1
    run = runs[0]
    assert run.asked == "open notepad and save the note"
    assert run.app == "Notepad"
    assert [step.action for step in run.steps] == [wm.OPEN]
    assert run.steps[0].target == "notepad"
    assert run.result == wm.DONE


def test_a_line_the_gate_refused_is_not_a_step_in_the_record(tmp_path: Path) -> None:
    memory = store(tmp_path)
    # `press` of a destructive chord under the gate: the sink never sees it.
    built, sink = brain([["press delete", 'done "pressed"']], memory)
    asyncio.run(built.run("press delete"))
    runs = memory.runs()
    assert len(runs) == 1
    assert [step.action for step in runs[0].steps] == [], "a refused line never reached the client"


def test_a_stopped_run_is_kept_as_stopped_and_names_the_step(tmp_path: Path) -> None:
    memory = store(tmp_path)
    built, _ = brain([['open "notepad"']], memory)
    asyncio.run(built.run("open notepad"))

    # A stop arrives from the session's stop control while the run is in flight; the
    # loop's own ending is what the record keeps, so it is set here the way the loop sets it.
    built._work_begin("open notepad")
    built._work_stopped = "interrupted (user input)"
    built._work_steps = [{"action": "open", "target": "notepad"}]
    built._work_end(SimpleNamespace(status="stopped", error=None))

    stopped = next(run for run in memory.runs() if run.result == wm.STOPPED)
    assert [correction.kind for correction in stopped.corrections] == [wm.STOPPED_BY_PERSON]
    assert stopped.corrections[0].step == 1
    assert stopped.detail == "interrupted (user input)"


def test_the_next_task_in_that_app_is_told_what_was_corrected(tmp_path: Path) -> None:
    memory = store(tmp_path)
    run = wm.note_run(
        asked="save the note",
        app="Notepad",
        result=wm.DONE,
        steps=[{"action": "open", "target": "notepad"}],
        at=1000.0,
    )
    memory.record(run)
    memory.correct(run.id, "the save button is in the File menu")

    built, _ = brain([['done "ok"']], memory)
    lines = built._learned_lines("save the note again", "Notepad")
    assert any("the save button is in the File menu" in line for line in lines)


def test_a_failed_write_never_changes_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    memory = store(tmp_path)

    def explode(_: wm.Run) -> wm.Run | None:
        raise OSError("the disk is full")

    monkeypatch.setattr(memory, "record", explode)
    built, _ = brain([['open "notepad"', 'done "opened it"']], memory)
    result = asyncio.run(built.run("open notepad"))
    assert result.status == "done"


def test_the_brain_builds_the_store_from_the_data_folder(tmp_path: Path) -> None:
    built, _ = brain([], None)
    built.cfg.data_dir = str(tmp_path)
    built.__post_init__()
    assert built.work is not None
    assert built.work.path == tmp_path / wm.FILE_NAME


def test_no_data_folder_means_no_memory_and_no_failure(tmp_path: Path) -> None:
    built, _ = brain([['open "notepad"', 'done "opened it"']], None)
    assert built.work is None
    assert asyncio.run(built.run("open notepad")).status == "done"
