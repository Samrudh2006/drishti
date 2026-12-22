"""What the client says when the brain is not there, and the status a script reads.

Three ways a session fails before it can finish, and each one gets its own
sentence and its own exit status so a person reads something they can act on and
a shortcut or a script can tell which failure it met:

- the brain is not listening at the address (missing);
- the socket opened and the brain never created a session (silent);
- the session existed and the brain went away with the task unfinished (died).

The sentences name the address, say what happened, and say what to try. They are
one sentence each and they never carry a type name or a traceback: the person
who double-clicks the exe is not reading a stack, and a script reads the status.

Statuses: 0 finished, 1 anything else, 4 no brain, 5 a silent brain, 6 a brain
that went away. Three is already the watchdog's deadline exit in `app.py`, so it
is not reused here.
"""

from __future__ import annotations

import os
import re
import sys
from typing import Any

EXIT_OK = 0
EXIT_OTHER = 1
EXIT_NO_BRAIN = 4
EXIT_BRAIN_SILENT = 5
EXIT_BRAIN_DIED = 6
# The check's own failures, each its own number so a workflow can name the failure
# instead of printing an integer. See `--check-instruction`.
EXIT_NO_TRANSCRIPT = 7
EXIT_NO_ELEMENTS = 8
EXIT_CLICK_MISSED = 9
# The instruction named an action and the run never carried one out. This is the
# failure a transcript alone cannot see: a brain that keeps saying "Notepad is open"
# and never types anything returns a transcript, a count and no click, which reads as
# a pass on every other line of the check.
EXIT_NO_ACTION = 10
# A click asked for by name that the reader could not find: the trace names the
# name, the count searched and the nearest titles, so a miss is never silent.
EXIT_NO_MATCH = 10
# The practice canvas was opened and never finished. Its own number, because a run that
# timed out is not a run that failed for a reason - and a runner that read it as a pass
# with a slow time would be reporting the one thing the practice exists to measure.
EXIT_PRACTICE_UNFINISHED = 11
# The name asked for is carried by more than one control, so nothing was clicked. It is
# not a miss (the name is on screen) and it is not a click: a tie is a question, and a
# check that clicked the first of them would be reporting a guess as a pass.
EXIT_AMBIGUOUS = 12
# The brain answered with a sentence instead of a task, and the check had nothing else
# to report. Measured on a real provider: screen consent was not approved, the brain
# said "I did not start ...: screen access was not approved", and the check printed
# only "transcript: (none)" with exit 7 - the one sentence that said what to do was on
# the wire and never on the screen.
EXIT_REFUSED = 13

STATUS = {
    "missing": EXIT_NO_BRAIN,
    "silent": EXIT_BRAIN_SILENT,
    "died": EXIT_BRAIN_DIED,
}

SERVE = "`drishti serve`"


class Refused(RuntimeError):
    """The client will not do what was asked, in one sentence, with a status.

    Its own class because a refusal is not a crash: run 50035997652 put the mode
    refusal in front of a person as "the session ended early: RuntimeError: Drishti
    cannot do that on this machine...", which is a stack-trace fragment where a
    sentence belongs, and returned 1 because nothing knew what else to say.
    """

    def __init__(self, sentence: str, status: int = EXIT_OTHER) -> None:
        super().__init__(sentence)
        self.sentence = sentence
        self.status = status


class BrainTrouble(RuntimeError):
    """One way the brain failed, with the sentence for a person and the status for a script."""

    def __init__(self, kind: str, sentence: str) -> None:
        super().__init__(sentence)
        self.kind = kind
        self.sentence = sentence
        self.status = STATUS[kind]


def _plain_detail(last: BaseException) -> str:
    """What the exception meant, without its class name.

    A person quoting a failure to someone helping them needs the code and the meaning:
    "(the remote computer refused the network connection, WinError 1225)". The Python
    class is noise to them, and it makes a message look like a crash.
    """
    text = str(last) or ""
    found = re.search(r"\[(WinError|Errno) (\d+)\]\s*(.*)", text)
    if found:
        kind, number, meaning = found.group(1), found.group(2), found.group(3).strip().rstrip(".")
        return f"{meaning}, {kind} {number}" if meaning else f"{kind} {number}"
    return text.strip().rstrip(".") or "no further detail"


def missing(url: str, attempts: int, last: BaseException | None) -> BrainTrouble:
    """Nothing is listening at the address."""
    detail = f" ({_plain_detail(last)})" if last is not None else ""
    return BrainTrouble(
        "missing",
        f"the brain did not answer at {url} after {attempts} attempts{detail}; "
        f"start it with {SERVE} and check the address",
    )


def silent(url: str, waited: float) -> BrainTrouble:
    """The socket opened and nothing ever came back."""
    return BrainTrouble(
        "silent",
        f"the brain at {url} opened the connection and then said nothing for {waited:g} s; "
        f"check that it is the Drishti brain and that it is not stuck, then start it again with {SERVE}",
    )


def closed_before_session(url: str) -> BrainTrouble:
    """The brain accepted the connection and hung up before there was a session."""
    return BrainTrouble(
        "died",
        f"the brain at {url} opened the connection and closed it before it created a session; "
        f"start it again with {SERVE} and watch its log",
    )


def died(url: str, after: float, detail: str = "") -> BrainTrouble:
    """The session existed and the brain went away with the task unfinished."""
    more = f" ({detail})" if detail else ""
    return BrainTrouble(
        "died",
        f"the brain at {url} closed the session {after:.0f} s in with the task unfinished{more}; "
        f"start it again with {SERVE} and re-run the instruction",
    )


def failed_to_start(url: str, detail: str, log: str = "") -> BrainTrouble:
    """A brain that shipped with the client and would not come up.

    The person who reads this double-clicked an installer. `drishti serve` is not a command
    in their world, and the address and the detail are for whoever asks for them, so the
    sentence says what is wrong and what they can press. The address, the detail and the
    log path go to the log line the client writes, and to the panel's details line.
    """
    return BrainTrouble(
        "missing",
        "Drishti's brain did not start, so nothing can run yet. "
        "Try again from the panel, or quit Drishti and start it again from the Start menu.",
    )


# One sentence per process. Two failures that each say their piece would stack two
# modal boxes, and the second one is behind the first: a person dismisses one and the
# process looks like it is still stuck. The flag is module state so a test can reset it.
_said: str | None = None


def reset_said() -> None:
    """Forget what this process has said. For tests, and for nothing else."""
    global _said
    _said = None


def has_stream() -> bool:
    """Whether a sentence can be printed rather than drawn.

    A windowed build has no console at all - sys.stdout and sys.stderr are None - so a
    line written to a stream reaches nobody and the box is the only surface left. This is
    the same question `say` asks; it is asked here because the caller has already put the
    sentence on the panel and must not print it twice.
    """
    return _readable_stream() is not None


def _readable_stream() -> Any:
    """The stream a person can actually read, or None.

    A PyInstaller windowed build is not streamless: it hands the process a TextIOWrapper over
    the null device, so sys.stdout is a real object that swallows every write. Checking for
    None therefore never fires there, and the box - the only way a packaged client can say a
    sentence - was never drawn for anyone. A run that reached the panel on a laptop got
    silence instead of the sentence, which is the failure this whole module exists to stop.

    A stream whose name is the null device is not a stream a person can read.
    """
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        name = getattr(stream, "name", None)
        if isinstance(name, str) and name.strip().lower().rstrip(":") in ("nul", os.devnull):
            continue
        return stream
    return None


def say(text: str, *, title: str = "Drishti") -> None:
    """Put one sentence where a person can see it.

    A console run prints it. A windowed build has no console at all - sys.stdout
    and sys.stderr are None there - so printing would say nothing to nobody, which
    is the silent window this replaces. On Windows with no console the sentence
    goes to a message box instead.

    The box is only used when there is no stream to write to. A check that runs
    the exe passes --log, which points the streams at a file, so a check never
    waits for a person to dismiss a dialog.
    """
    global _said
    if _said == text:
        return  # the same sentence twice in one process is one box, not two
    _said = text
    _marker(f"decided: {text[:120]}")
    stream = _readable_stream()
    # Which path was taken, in one line. A check that reads this no longer has to infer
    # from the absence of a box whether the box was never drawn or drawn and not seen.
    # The stream's own repr goes in the line. A run that says "printed" without saying what it
    # printed to leaves the next person guessing whether the child inherited a console, opened a
    # file, or had something else handed to it - and the first fix for this guessed wrong.
    _marker(
        "path: "
        + ("printed to a stream" if stream is not None else "no stream, drawing a box")
        + f" (stdout={sys.stdout!r}, stderr={sys.stderr!r})"[:160]
    )
    if stream is not None:
        try:
            print(text, file=stream, flush=True)
            return
        except Exception:  # a closed or broken stream is the same as no stream
            pass
    _message_box(text, title)


def _marker(line: str) -> None:
    """One line to the file named by DRISHTI_CLIENT_MARKER, when it is set.

    A windowed build has no stream, so a check cannot see whether the failure path was
    reached or whether the box was drawn. Run 50034039910 found no box on a runner that
    can show one, and neither "the path never ran" nor "the box exists but cannot be
    enumerated" could be told apart from outside. These markers tell them apart.
    """
    path = os.environ.get("DRISHTI_CLIENT_MARKER")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line.rstrip() + "\n")
    except Exception:  # a marker must never change what the client does
        pass


def _message_box(text: str, title: str) -> None:
    """One sentence and an OK button, on Windows. Nothing to do anywhere else."""
    if os.name != "nt":
        _marker("box-skipped: not windows")
        return
    try:
        import ctypes

        user32 = getattr(ctypes, "windll", None)
        if user32 is None:  # not a Windows Python: nothing to draw a box with
            _marker("box-skipped: no windll")
            return
        _marker("box-opening")
        # MB_OK | MB_ICONERROR | MB_SETFOREGROUND
        user32.user32.MessageBoxW(None, text, title, 0x0 | 0x10 | 0x10000)
        _marker("box-returned")
    except Exception as exc:  # a box that cannot be drawn must not hide the failure
        _marker(f"box-failed: {type(exc).__name__}: {exc}")
