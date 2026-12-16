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
import time
from pathlib import Path
from typing import Any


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
    env["FREEFALL_FAKE_SCRIPT_FILE"] = str(plan)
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
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        found = LISTENING.search(text)
        if found:
            return f"ws://127.0.0.1:{found.group(1)}/v1/session"
        time.sleep(0.1)
    return None


def settled(result: Any) -> bool:
    """The newest task has finished: no later task is queued behind it here."""
    return bool(result.tasks) and result.tasks[-1].get("state") in ("done", "stopped", "failed")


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
        assert lines == ['open "Notepad"', 'type "hello"'], lines
        assert result.done_titles == ["open Notepad", "type hello"], result.states
        assert not result.errors, result.errors
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        handle.close()
