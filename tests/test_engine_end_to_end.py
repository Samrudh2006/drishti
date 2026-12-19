"""The whole thing, once: brain as a process, our engine, our store, our sink.

This is the test that would have caught the doubled commands. Two direct
instructions go to a live brain over a websocket, and the client must receive
exactly one line per instruction - not two, which is what a plan replayed once per
task produced, and not none, which is what a blocked event loop produced.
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
PLAN = 'open "Notepad"\ntype "hello"\ndone "opened Notepad and typed hello"\n'
UTTERANCES = ("open Notepad", "type hello")


def start(tmp_path: Path) -> tuple[subprocess.Popen[bytes], Path, Any]:
    log = tmp_path / "brain.log"
    plan = tmp_path / "plan.txt"
    plan.write_text(PLAN, encoding="utf-8")
    env = dict(os.environ)
    env["DRISHTI_ENGINE"] = "ours"
    env["DRISHTI_FAKE_SCRIPT_FILE"] = str(plan)
    data_dir = tmp_path / "data"
    cache_without_installed_apps(data_dir)
    env["DRISHTI_DATA_DIR"] = str(data_dir)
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


def settled(result: Any) -> bool:
    """The newest task has finished: no later task is queued behind it here.

    "unverified" belongs here because it is a finished task: the line was carried out
    and the screen could not show an effect. In this test the client's frames never
    change, so every task that acts lands there rather than on "done" - which is the
    product being honest about what it can prove, not the task being unfinished.
    """
    return bool(result.tasks) and result.tasks[-1].get("state") in (
        "done",
        "unverified",
        "stopped",
        "failed",
    )


def test_two_direct_instructions_produce_one_line_each(tmp_path: Path) -> None:
    from drishti.harness import Harness

    proc, log, handle = start(tmp_path)
    try:
        url = url_from(log)
        assert url is not None, log.read_text(encoding="utf-8", errors="replace")[-2000:]

        async def drive() -> Any:
            harness = Harness(url, mode="background", platform="windows", target_app="Notepad")
            await harness.open()
            try:
                await harness.frame()
                for utterance in UTTERANCES:
                    before = len(harness.result.tasks)
                    await harness.say(utterance)
                    await harness.pump(
                        seconds=20.0,
                        stop_when=lambda res, before=before: len(res.tasks) > before and settled(res),
                    )
                    assert len(harness.result.tasks) > before, f"{utterance!r} produced no task"
            finally:
                await harness.close()
            return harness.result

        result = asyncio.run(drive())
        lines = [str(command.get("line", "")) for command in result.commands]
        assert lines == [builtin_open_line("Notepad"), 'type "hello"'], lines
        # Neither task can be "done" here: this client's frames never change, so the
        # change check has nothing to show an effect with, and the product says so
        # instead of claiming success. What the lines above prove is that both
        # instructions ran, one line each - which is what this test is for.
        assert result.done_titles == [], result.done_titles
        finished = [
            (task.get("title"), task.get("state"))
            for task in result.tasks
            if task.get("state") not in ("active", "queued")
        ]
        assert finished == [
            ("open Notepad", "unverified"),
            ("type hello", "unverified"),
        ], result.states
        assert not result.errors, result.errors
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()
