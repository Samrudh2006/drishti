"""A plan on screen before the first click, and no click until the go.

The engine asks for the steps, shows them, and refuses to send an acting line
while the plan is waiting. The go is the user's, and silence is not a go.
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

# One reply per turn, separated by `---`: the first turn is the plan, the second
# is the acting lines. "open Notepad" is an instant command and never reaches the
# planned lane, so this uses an instruction that has to be planned.
# The scripted provider hands out one reply per call and repeats the last one, so
# there is a spare reply: the preview and the run do not use the same number of
# calls, and a test that assumes they do is testing the fixture, not the flow.
# The run after the go carries the plan's own lines, because the yes was about those:
# a line the plan does not contain is refused by the binding (engine/planbinding.py),
# and that refusal is proved in tests/test_engine_plan_binding.py. A fixture whose
# second reply invented a step would be testing that the engine runs something the
# person never saw.
PLAN = '1. click 10 20\n2. open "Notepad"\n3. done\n---\nopen "Notepad"\ndone "opened Notepad"\n---\nopen "Notepad"\ndone "opened Notepad"\n'


def start(tmp_path: Path) -> tuple[subprocess.Popen[bytes], Path, Any]:
    log = tmp_path / "brain.log"
    plan_path = tmp_path / "plan.txt"
    plan_path.write_text(PLAN, encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_PLAN_PREVIEW"] = "1"
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(plan_path)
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


def test_a_plan_is_shown_and_nothing_acts_until_the_go(tmp_path: Path) -> None:
    proc, log, handle = start(tmp_path)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]

        from drishti.harness import Harness

        async def run() -> tuple[Any, int]:
            harness = Harness(url, mode="background", platform="windows", target_app="Notepad")
            await harness.open()
            try:
                await harness.frame()
                await harness.say("click the ghost")
                # Reading events is what fills result.plans: a sleep loop would
                # wait forever and call it "no plan".
                await harness.pump(seconds=30.0, stop_when=lambda r: bool(r.plans))
                plans = list(harness.result.plans)
                sent_before_go = list(harness.result.commands)
                await harness.approve_plan(approved=True)
                await harness.pump(
                    seconds=30.0,
                    stop_when=lambda r: (
                        bool(r.tasks) and r.tasks[-1].get("state") in ("done", "stopped", "failed", "asked")
                    ),
                )
                return harness.result, len(sent_before_go), plans
            finally:
                await harness.close()

        result, before, plans = asyncio.run(run())
        assert plans, f"no plan was shown: {result.states} {result.errors}"
        steps = plans[0].get("steps") or []
        assert steps and steps[0].lower().startswith("click"), steps
        assert before == 0, f"a line was sent before the go: {before}"
        assert result.commands, f"nothing ran after the go: {result.states} {result.errors}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()


def _show_plan_then(url: str, answer: str) -> Any:
    """Say a task, wait for the plan, then answer it (go, no, or stop)."""
    from drishti.harness import Harness

    async def run() -> Any:
        harness = Harness(url, mode="background", platform="windows", target_app="Notepad")
        await harness.open()
        try:
            await harness.frame()
            await harness.say("click the ghost")
            await harness.pump(seconds=30.0, stop_when=lambda r: bool(r.plans))
            if answer == "stop":
                await harness.stop()
            else:
                await harness.approve_plan(approved=answer == "yes")
            await harness.pump(
                seconds=20.0,
                stop_when=lambda r: (
                    bool(r.tasks) and r.tasks[-1].get("state") in ("done", "stopped", "failed", "asked")
                ),
            )
        finally:
            await harness.close()
        return harness.result

    return asyncio.run(run())


def test_a_no_leaves_the_plan_on_screen_and_runs_nothing(tmp_path: Path) -> None:
    proc, log, handle = start(tmp_path)
    try:
        url = url_from(log)
        assert url is not None
        result = _show_plan_then(url, "no")
        assert result.plans, "the plan was never shown"
        assert result.commands == [], f"a line ran after a no: {result.commands}"
        assert result.tasks and result.tasks[-1].get("state") == "stopped", result.states
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()


def test_a_stop_while_the_plan_waits_leaves_it_and_runs_nothing(tmp_path: Path) -> None:
    proc, log, handle = start(tmp_path)
    try:
        url = url_from(log)
        assert url is not None
        result = _show_plan_then(url, "stop")
        assert result.plans, "the plan was never shown"
        assert result.commands == [], f"a line ran after a stop: {result.commands}"
        assert result.tasks and result.tasks[-1].get("state") == "stopped", result.states
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()
