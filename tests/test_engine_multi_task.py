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

from tests.brainport import builtin_open_line, cache_without_installed_apps

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
LISTENING = re.compile(r"ws://127\.0\.0\.1:(\d+)/v1/session")


def start(
    tmp_path: Path, plan: str, *, done_needs_change: bool = False
) -> tuple[subprocess.Popen[bytes], Path, Any]:
    log = tmp_path / "brain.log"
    plan_path = tmp_path / "plan.txt"
    plan_path.write_text(plan, encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(plan_path)
    data_dir = tmp_path / "data"
    cache_without_installed_apps(data_dir)
    env["DRISHTI_DATA_DIR"] = str(data_dir)
    # One still frame per run: the frame-change done check would refuse every done
    # here. This file is about three utterances reaching the right plans in order,
    # so it runs with the check off; the check is covered by a moving screen in
    # tests/test_done_needs_a_change.py.
    env["DRISHTI_DONE_NEEDS_CHANGE"] = "1" if done_needs_change else "0"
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
    return len(last) >= expect and all(state in ("done", "unverified", "stopped", "failed") for state in last.values())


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


def drive_spaced(url: str, utterances: tuple[str, ...]) -> Any:
    """Each instruction said while the app is idle, and the screen moves for the first.

    The earlier version of this test said all three in one breath, 0.4s apart, so the
    second and third were queued and planned while only the first went through the
    instant lane. Three tasks of "the same kind" it was not, and the assertion it
    carried - all three unverified - was a claim about a run that never happened.
    Spaced, every one of them is an instant command, which is the premise.
    """
    from drishti.harness import Harness, jpeg_bytes

    async def run() -> Any:
        harness = Harness(url, mode="background", platform="windows", target_app="Notepad")
        await harness.open()
        try:
            await harness.frame()
            for index, utterance in enumerate(utterances):
                await harness.say(utterance)
                if index == 0:
                    # The screen really does change for this one, after its line has
                    # gone out: this task is the one that must end done.
                    await harness.pump(seconds=20, stop_when=lambda r: bool(r.commands))
                    await harness.frame(jpeg_bytes(120))
                await harness.pump(
                    seconds=30,
                    stop_when=lambda r, n=index + 1: all_settled(r, n),
                )
        finally:
            await harness.close()
        return harness.result

    return asyncio.run(run())


def test_three_instant_instructions_run_in_order(tmp_path: Path) -> None:
    # The check on: this test is about each task's own evidence, and with it off every
    # task is a done and there is nothing to tell apart.
    proc, log, handle = start(
        tmp_path, 'open "Notepad"\ndone "opened Notepad"\n', done_needs_change=True
    )
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]
        result = drive_spaced(url, ("open Notepad", "open Calculator", "open Paint"))
        # The client is told about a task more than once (queued, then running, then
        # finished), so the order is the order of first appearance, not every message.
        titles = list(dict.fromkeys(str(task.get("title")) for task in result.tasks))
        assert titles[:3] == ["open Notepad", "open Calculator", "open Paint"], titles
        last: dict[str, str] = {}
        for task in result.tasks:
            last[str(task.get("title"))] = str(task.get("state"))
        # One task's screen changed and two tasks' did not, all three against the same
        # client in the same run: the verdict has to follow each task's own evidence,
        # not the run's. The first frame posted after the first line is the change; the
        # other two tasks see no newer picture at all.
        assert last["open Notepad"] == "done", last
        assert last["open Calculator"] == "unverified", last
        assert last["open Paint"] == "unverified", last
        lines = [str(command.get("line", "")) for command in result.commands]
        assert lines == [builtin_open_line(name) for name in ("Notepad", "Calculator", "Paint")], lines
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

        class WaitingHarness(Harness):
            async def _answer(self, cmd: dict[str, Any]) -> None:
                # Keep the first command in flight while the other two arrive.
                # With sleeps the first command can finish before stop.
                pass

        async def run() -> Any:
            harness = WaitingHarness(url, mode="background", platform="windows", target_app="Notepad")
            await harness.open()
            try:
                await harness.frame()
                await harness.say("open Notepad")
                await harness.pump(seconds=6.0, stop_when=lambda r: bool(r.commands))
                assert len(harness.result.commands) == 1, harness.result.states
                await harness.say("type hello")
                await harness.say("open Calculator")
                await harness.stop()
                # Wait for the accounting, not for a state. Stopping at "the last task is
                # stopped" closes the connection the moment the stop lands, and on a
                # slower runner the third instruction is still in the socket when that
                # happens - read by nobody, reported by nothing. That is how this test
                # failed on Windows while passing here: the instruction had not vanished,
                # the test had already closed the door behind it.
                #
                # 45 s, not 8: 8 s was a guess at the runner, and a guess is what this
                # test measured. It failed on 3.11 and 3.12 at 5843c413 while the same
                # commit passed on 3.13, which is a bound on the machine and not on the
                # product. The pump returns the moment the condition holds, so the larger
                # bound costs nothing on a runner that keeps up; the assertions after it
                # are unchanged.
                await harness.pump(
                    seconds=45.0,
                    stop_when=lambda r: (
                        any(t.get("title") == "open Notepad" and t.get("state") == "stopped" for t in r.tasks)
                        and all(any(t.get("title") == said for t in r.tasks) for said in ("type hello", "open Calculator"))
                    ),
                )
            finally:
                await harness.close()
            return harness.result

        result = asyncio.run(run())
        last: dict[str, str] = {}
        for task in result.tasks:
            last[str(task.get("title"))] = str(task.get("state"))
        # The rule, held to the instruction and not to the mechanism: every instruction
        # the person sent is accounted for by name - a task with that title, or a
        # sentence saying it was not taken. A count of commands says nothing about an
        # instruction that never became a task, because a task that does not exist sends
        # no command; that assertion passed while this one failed.
        for said in ("open Notepad", "type hello", "open Calculator"):
            assert said in last, (
                f"{said!r} was sent and is neither a task nor a refusal: {last}; "
                f"errors {result.errors}; said {result.said}"
            )
        assert last.get("open Notepad") == "stopped", last
        assert last["type hello"] == "queued", last
        assert last["open Calculator"] == "queued", last
        # Queued is a state; this is the fact behind it. A task that starts sends a command,
        # so one command in the whole run means neither waiting instruction was started after
        # the stop. Without this the fix could turn a lost instruction into an unrequested one
        # and the states would still read `queued`.
        assert len(result.commands) == 1, result.states
    finally:
        stop_after(proc, handle)


def test_an_instant_open_completes_after_waiting_behind_another(tmp_path: Path) -> None:
    from drishti.harness import Harness

    proc, log, handle = start(tmp_path, 'stop "the model should not plan these opens"\n')
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]

        class WaitingHarness(Harness):
            async def _answer(self, cmd: dict[str, Any]) -> None:
                if len(self.result.commands) != 1:
                    await super()._answer(cmd)

            async def release_first(self) -> None:
                await super()._answer(self.result.commands[0])

        async def run() -> None:
            harness = WaitingHarness(url, mode="dry-run")
            await harness.open()
            try:
                await harness.frame()
                await harness.say("open Notepad")
                await harness.pump(seconds=6, stop_when=lambda r: bool(r.commands))
                assert len(harness.result.commands) == 1, harness.result.states
                await harness.say("open Calculator")
                await harness.pump(
                    seconds=6, stop_when=lambda r: any(t["title"] == "open Calculator" for t in r.tasks)
                )
                assert any(
                    t["title"] == "open Calculator" and t["state"] == "queued" for t in harness.result.tasks
                ), harness.result.states
                assert len(harness.result.commands) == 1, "the queued command ran before its turn"
                await harness.release_first()
                await harness.pump(seconds=6, stop_when=lambda r: all_settled(r, 2))
                assert harness.result.done_titles == ["open Notepad", "open Calculator"], harness.result.states
                assert [cmd["line"] for cmd in harness.result.commands] == [
                    builtin_open_line("Notepad"), builtin_open_line("Calculator")
                ]
                assert not harness.result.errors, harness.result.errors
            finally:
                await harness.close()

        asyncio.run(run())
    finally:
        stop_after(proc, handle)
