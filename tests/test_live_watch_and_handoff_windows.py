"""Both features against a real Windows desktop.

Opt-in on purpose. These open real windows and post real keystrokes, so they run only on
a machine whose desktop is meant to be driven: `DRISHTI_LIVE_DESKTOP=1`, which the
`windows-session` lane sets. Without the variable they skip, and the skip reason names
the variable rather than the platform, because a Windows job that runs the whole suite
is not the job that proved a desktop works.

What they prove that the unit tests cannot:

* a window title really changing is seen by the watch, and the watch does not take the
  foreground window to see it,
* a window that is already open is answered as already there rather than as an arrival,
* a real focused field can be read back, a person's real keystrokes change it, and the
  handoff rule reports that as drift and decides again instead of replaying the plan.

What they still do not prove: his laptop, a screen that reacts slowly, or a person at
the keyboard. A runner's desktop is a runner's desktop.
"""

from __future__ import annotations

import asyncio
import ctypes
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from drishti.engine.handoff import Checkpoint, Step, WindowsDesk, drift, resume
from drishti.engine.watch import Watch, Window, holds

LIVE = sys.platform == "win32" and os.environ.get("DRISHTI_LIVE_DESKTOP") == "1"
pytestmark = pytest.mark.skipif(
    not LIVE,
    reason="live desktop tests are opt-in: set DRISHTI_LIVE_DESKTOP=1 to open real windows and post real keys",
)

HELPER = r"""
import sys, tkinter as tk
phrase = sys.argv[1]
delay = int(sys.argv[2])
root = tk.Tk()
root.title("drishti live helper")
root.geometry("360x140+60+60")
label = tk.Label(root, text="waiting")
label.pack()
def change():
    root.title("drishti live helper " + phrase)
    label.config(text=phrase)
if delay:
    root.after(delay, change)
else:
    change()
root.after(120000, root.destroy)
print("ready", flush=True)
root.mainloop()
"""


def _helper(phrase: str, *, delay_ms: int) -> subprocess.Popen:
    process = subprocess.Popen(
        [sys.executable, "-c", HELPER, phrase, str(delay_ms)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    line = process.stdout.readline() if process.stdout else ""
    assert line.strip() == "ready", (
        f"the helper window did not start: {line!r} {process.stderr.read() if process.stderr else ''}"
    )
    return process


def _foreground() -> int:
    return int(ctypes.windll.user32.GetForegroundWindow() or 0)


def _wait_for_title(phrase: str, seconds: float = 20.0) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if holds(Window(phrase), WindowsDesk().screen()):
            return True
        time.sleep(0.25)
    return False


def _type(text: str) -> None:
    """Real keystrokes through the product's own input path."""
    from drishti.act.backend import make_input_backend
    from drishti.act.executor import Executor
    from drishti.clock import SessionClock
    from drishti.engine.commands import Command
    from drishti.killswitch import KillSwitch

    executor = Executor(make_input_backend(True), SessionClock(), KillSwitch(), live=True)
    command = Command(verb="type", args={"text": text}, raw=f'type "{text}"')
    result = asyncio.run(executor.execute(command, None))
    assert not getattr(result, "error", None), result


def test_a_watch_sees_a_real_window_title_change_without_taking_the_screen() -> None:
    phrase = "finished " + uuid.uuid4().hex[:8]
    helper = _helper(phrase, delay_ms=2500)
    try:
        assert _wait_for_title("drishti live helper"), "the helper window never appeared"
        before = _foreground()
        watch = Watch(Window(phrase), WindowsDesk(), interval_s=0.5, confirm_s=0.5, timeout_s=30.0)
        ending = watch.run()
        after = _foreground()
        assert ending.kind == "fired", ending.sentence
        assert ending.sightings == 1
        assert after == before, "the watch changed the window in front, which it must never do"
    finally:
        helper.kill()


def test_a_window_that_is_already_open_is_not_something_that_appeared() -> None:
    phrase = "ready " + uuid.uuid4().hex[:8]
    helper = _helper(phrase, delay_ms=0)
    try:
        assert _wait_for_title(phrase), "the helper's title never carried the phrase"
        ending = Watch(Window(phrase), WindowsDesk(), interval_s=0.5, confirm_s=0.5, timeout_s=10.0).run()
        assert ending.kind == "already", ending.sentence
        assert ending.sightings == 0
    finally:
        helper.kill()


def test_a_persons_edit_is_seen_as_drift_and_the_resume_decides_again(tmp_path: Path) -> None:
    document = tmp_path / "handoff.txt"
    document.write_text("first line", encoding="utf-8")
    process = subprocess.Popen(["notepad.exe", str(document)])
    try:
        seen = None
        end = time.time() + 40.0
        while time.time() < end:
            seen = WindowsDesk().screen()
            if seen.field is not None and "first line" in seen.field:
                break
            time.sleep(0.5)
        if seen is None or seen.field is None or "first line" not in seen.field:
            pytest.skip(
                "this machine could not read Notepad's edit control back, so the field half of the "
                "handoff cannot be proved here; the window half still is"
            )

        checkpoint = Checkpoint(
            task="add a closing line to the note",
            at=seen.at,
            reason="interrupted (user input)",
            steps=(Step('type "first line"', "type", sent=True, verified=True),),
            remaining=('type "the end"',),
            screen=seen,
        )

        _type(" and mine")

        now = None
        end = time.time() + 15.0
        while time.time() < end:
            now = WindowsDesk().screen()
            if now.field is not None and now.field != seen.field:
                break
            time.sleep(0.3)
        assert now is not None and now.field is not None
        assert now.field != seen.field, "the person's keystrokes did not reach the field the checkpoint recorded"

        moved = drift(seen, now)
        assert moved.field_edited, (seen.field, now.field)
        plan = resume(checkpoint, now)
        assert plan.kind == "revise", plan.sentence
        assert plan.keep == ()
        assert plan.drop == ('type "the end"',)
        assert "do not repeat" in plan.note
    finally:
        process.kill()
