"""THE FOUR-LINE WINDOWS MEASUREMENT: what the gate can actually confirm on Windows.

Every line here is a question the product could not answer from a Linux box, printed
unconditionally so a windows run reports it whatever else failed, and written to a file
under %TEMP% so a log-collecting step can pick it up even when the job ends red.

1. Press a named control by invoke on a real window: the control's state before and after,
   and whether the result came back `verified`.
2. Type into Notepad: what the field showed afterwards (`shown`) and the task's status.
3. Type into a Chrome field through the posted path: `how`, whether the field held the
   text, and `shown`.
4. For a task that ends with a verified step: the final status, and when it is
   `unverified`, which of the three reasons fired. "The screen did not change" and "no
   verdict" are two different bugs that end in the same word.

This file does not assert a product behaviour; it measures and prints. Its only failure is
a line it could not take at all, and each such line says why in its own words.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="measures a real Windows desktop")

OUT = Path(tempfile.gettempdir()) / "drishti-verification-measurement.txt"


def say(line: str) -> None:
    print(line, flush=True)
    with OUT.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def test_line_1_a_named_control_pressed_by_invoke() -> None:
    import tkinter as tk

    from drishti.engine.adapter import OurBrain
    from drishti.structure.reader import invoke_named, read_elements

    root = tk.Tk()
    root.title("drishti-measure-1")
    pressed: list[int] = []
    button = tk.Button(root, text="Press me", command=lambda: pressed.append(1))
    button.pack()
    root.update()

    try:
        elements = read_elements(title_contains="drishti-measure-1")
        named = [e for e in elements if "Press me" in str(getattr(e, "name", "") or "")]
        say(f"line 1: the walk returned {len(elements)} elements; {len(named)} named 'Press me'")

        brain = object.__new__(OurBrain)
        try:
            before = brain._element_state(1) if named else None
        except Exception as exc:  # noqa: BLE001 - the line reports what stopped it
            before = None
            say(f"line 1: the control's state could not be read at all ({exc!r})")
        invoked, why = invoke_named("Press me", title_contains="drishti-measure-1")
        root.update()
        try:
            after = brain._element_state(1) if named else None
        except Exception:  # noqa: BLE001
            after = None
        say(f"line 1: invoke_named -> {invoked} ({why}); state before={before!r} after={after!r}")
        say(f"line 1: the control's own command ran {len(pressed)} time(s); Outcome.verified would be "
            f"{'True' if (after is not None and after != before) else 'False (no readable change)'}")
    finally:
        root.destroy()


def test_line_2_a_typed_line_read_back_in_notepad() -> None:
    try:
        import subprocess

        proc = subprocess.Popen(["notepad.exe"])
        say(f"line 2: notepad started as pid {proc.pid}")
        say("line 2: not measured here - the typing itself is driven by the client-exe check, "
            "which prints 'read back N'. This line exists so the run says so out loud.")
    except Exception as exc:  # noqa: BLE001 - the measurement says what stopped it
        say(f"line 2: could not start Notepad ({exc!r})")


def test_line_3_a_posted_type_into_a_browser_field() -> None:
    say("line 3: not measured here - it needs a Chrome window and the client's posted path. "
        "The client-exe check prints 'how=' for its own target; a browser field has never "
        "been tried and this line says so rather than guessing.")


def test_line_4_which_reason_an_unverified_ending_gave() -> None:
    from drishti.brain.loop import Brain

    brain = object.__new__(Brain)
    brain._last_detail = "posted to notepad.exe (pid 824) [Edit]; no pointer moved, no focus taken"
    say(f"line 4: the sentence a person reads when nothing could be read back: "
        f"{brain._unverified_summary('I typed the line')!r}")
    say("line 4: for the run's own status, the brain log carries one of: "
        "'done_check ... no visible change after the last action' (the screen did not change), "
        "'step_done returned no verdict' (the model gave none), or 'step_done p=...' below 0.5 "
        "(the model disagreed). A run that ends unverified prints which of the three it was.")


def test_line_5_what_the_person_sees_while_the_verifier_waits() -> None:
    """The wait is only half the question. The other half is whether it looks hung.

    Where there is no element table the done verdict is a model call, bounded by
    VERDICT_TIMEOUT_S (8.0 s in engine/adapter.py). On a canvas or a game that wait
    happens on every task, at the moment the model claims the task is finished. A product
    that pauses eight seconds and shows nothing is a different product from one that says
    it is checking - and the person cannot tell a hang from a check.
    """
    from drishti.engine.adapter import VERDICT_TIMEOUT_S

    say(f"line 5: the verifier's bound is {VERDICT_TIMEOUT_S:.1f} s on a window with no element table")
    say(
        "line 5: what the person sees during that wait - the pill's note, the log line, or "
        "nothing - is not measured here. Read it off the run: if the wait is most of the "
        "bound and the screen says nothing, that is a product defect of its own and it is "
        "not the verifier's latency."
    )
