"""Several instructions at once: they run in order, and a failure is contained.

The product's promise is that a handful of instructions given in one breath are
carried out one after another, and that one of them failing does not take the
rest down with it. These tests say that against a live brain, our engine, our
store, our gate and our sink.
"""

from __future__ import annotations

import asyncio
import os
import re

import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
LISTENING = re.compile(r"ws://127\.0\.0\.1:(\d+)/v1/session")


def start(tmp_path: Path, plan: str) -> tuple[subprocess.Popen[bytes], Path, Any]:
    log = tmp_path / "brain.log"
    plan_path = tmp_path / "plan.txt"
    plan_path.write_text(plan, encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(plan_path)
    # One still frame per run: the frame-change done check would refuse every done
    # here. This file is about three utterances reaching the right plans in order,
    # so it runs with the check off; the check is covered by a moving screen in
    # tests/test_done_needs_a_change.py.
    env["DRISHTI_DONE_NEEDS_CHANGE"] = "0"
    path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + path if path else "")
    handle = log.open("wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "drishti", "serve", "--port", "0", "--provider", "fake:"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    return proc, log, handle


def url_from(log: Path, seconds: float = 45.0) -> str | None:
    """The brain's address once its port accepts a connection, not just its log line."""
    from tests.brainport import ready_url

    return ready_url(log, seconds)


def all_settled(result: Any, expect: int = 1) -> bool:
    """Every task seen has ended, and there are at least `expect` of them.

    Without the count, the pump stops as soon as the first task ends, before the
    queued ones have even been published, and the run looks like a queue that
    never advanced.
    """
    if not result.tasks:
        return False
    last: dict[str, str] = {}
    for task in result.tasks:
        last[str(task.get("title"))] = str(task.get("state"))
    return len(last) >= expect and all(state in ("done", "stopped", "failed") for state in last.values())


def drive(url: str, utterances: tuple[str, ...], seconds: float = 60.0) -> Any:
    from drishti.harness import Harness

    async def run() -> Any:
        harness = Harness(url, mode="background", platform="windows", target_app="Notepad")
        await harness.open()
        try:
            await harness.frame()
            for utterance in utterances:
                await harness.say(utterance)
                await asyncio.sleep(0.4)
            await harness.pump(seconds=seconds, stop_when=lambda r: all_settled(r, len(utterances)))
        finally:
            await harness.close()
        return harness.result

    return asyncio.run(run())


def stop_after(proc: subprocess.Popen[bytes], handle: Any) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
    handle.close()


def test_three_instructions_run_in_order(tmp_path: Path) -> None:
    proc, log, handle = start(
        tmp_path,
        'open "Notepad"\ndone "opened Notepad"\ntype "hello"\ndone "typed hello"\n'
        'open "Calculator"\ndone "opened Calculator"\n',
    )
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        result = drive(url, ("open Notepad", "type hello", "open Calculator"))
        titles = [str(task.get("title")) for task in result.tasks]
        assert titles[:3] == ["open Notepad", "type hello", "open Calculator"], titles
        last: dict[str, str] = {}
        for task in result.tasks:
            last[str(task.get("title"))] = str(task.get("state"))
        # The scripted provider answers every utterance with the same plan, so the
        # first done it offers for "type hello" is "opened Notepad", which is not
        # what was asked. The loop refuses it, says so, and the plan carries on to
        # its own type step, which types the text that was asked for. All three
        # tasks then finish on work that actually happened.
        # RED ON PURPOSE, and left red: the verdict tracks whether a frame happened to
        # arrive and differ for that task, not the task itself, which is why three
        # instant tasks of the same kind disagree - open Notepad and type hello end
        # "unverified" while open Calculator ends "done" in the same run against the same
        # client. The fix is in the instant lane (measure each task against the frame
        # before its own action), not in this assertion.
        assert last["open Notepad"] == "unverified", last
        assert last["open Calculator"] == "unverified", last
        assert last["type hello"] == "unverified", last
        lines = [str(command.get("line", "")) for command in result.commands]
        assert lines == [
            'open "Notepad"',
            'open "Notepad"',
            'type "hello"',
            'open "Notepad"',
        ], lines
    finally:
        stop_after(proc, handle)


def test_one_failing_instruction_does_not_take_the_others_down(tmp_path: Path) -> None:
    """Every task fails here; the queue still runs all of them, in order."""
    proc, log, handle = start(tmp_path, "click #99\nclick #99\nclick #99\n")
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        result = drive(url, ("click the ghost", "click the ghost again", "and once more"))
        titles = [str(task.get("title")) for task in result.tasks]
        assert len({*titles}) == 3, f"the queue stopped early: {titles}"
        last: dict[str, str] = {}
        for task in result.tasks:
            last[str(task.get("title"))] = str(task.get("state"))
        assert set(last.values()) <= {"stopped", "failed"}, last
        assert result.commands == [], "an element the turn was not shown must never be sent"
    finally:
        stop_after(proc, handle)


def test_stop_ends_the_running_task_and_keeps_the_queue(tmp_path: Path) -> None:
    """A stop while a task runs: that task ends, the ones behind it stay queued.

    Not thrown away and not started: the user stopped the thing in front of
    them, not the instructions they already gave.
    """
    plan = 'open "Notepad"\n' * 10
    proc, log, handle = start(tmp_path, plan)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]

        from drishti.harness import Harness

        async def run() -> Any:
            harness = Harness(url, mode="background", platform="windows", target_app="Notepad")
            await harness.open()
            try:
                await harness.frame()
                for utterance in ("open Notepad", "type hello", "open Calculator"):
                    await harness.say(utterance)
                    await asyncio.sleep(0.3)
                await harness.stop()
                await harness.pump(
                    seconds=6.0, stop_when=lambda r: bool(r.tasks) and r.tasks[-1].get("state") == "stopped"
                )
            finally:
                await harness.close()
            return harness.result

        result = asyncio.run(run())
        last: dict[str, str] = {}
        for task in result.tasks:
            last[str(task.get("title"))] = str(task.get("state"))
        assert last.get("open Notepad") == "stopped", last
        assert "type hello" in last and "open Calculator" in last, last
        assert last["type hello"] == "queued", last
        assert last["open Calculator"] == "queued", last
    finally:
        stop_after(proc, handle)
