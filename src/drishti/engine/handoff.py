"""Handing a task back and forth: what it was doing, what moved, and where to resume.

Undo is the half that takes an action back. This is the other half: the person takes
the machine mid-task, drives it themselves, and then hands it back. Three things have to
be true for that to be worth doing:

* **It knows what it was doing.** Not the plan it wrote, which was written for a screen
  that no longer exists, but the task in the person's words and the lines that actually
  ran, with the ones that were verified kept apart from the ones that were only sent.
* **It notices what changed while he was driving.** A window opened or closed, the
  window in front is a different one, the field it had typed into no longer reads what
  it left there, a file appeared in the folder it writes to. Each of those is read from
  the desktop, not assumed from the fact that time passed.
* **It resumes from where it actually is.** A verified line is never run again: typing
  the same paragraph twice into a document is the defect this exists to prevent. And
  when the screen has moved, the plan that was written for the old screen is not
  replayed: the remaining lines are dropped and the planner decides again from the
  screen as it is now, with the drift said in words. Replaying a stale plan is how a
  handoff turns into a second mistake.

The checkpoint is written when a run stops without finishing and at least one line went
out. It lives in the runs folder as one file, replaced atomically, with the same
redaction the journal uses: it holds a person's typed text and a list of their window
titles, and it is their own machine, but it leaves through the same door as everything
else that is written down.

What this does not do: it does not keep the plan. The loop in `engine/loop.py` has no
plan of its own, it asks the model one turn at a time, so `remaining` is empty for a
run that stopped in that loop and the resume says so by handing the task back rather
than a script. A routine or a recorded skill that does hold steps fills it in, and then
the lines are kept only when nothing moved.

Nothing here posts input or reads a screen: a desk is handed in, the same shape
`engine/watch.py` uses, and every rule is a pure function of two readings.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from drishti.redact import redact
from drishti.private_dir import ensure_private

__all__ = [
    "Checkpoint",
    "WindowsDesk",
    "Desk",
    "Drift",
    "Resume",
    "Screen",
    "Step",
    "Store",
    "continuation",
    "drift",
    "observe",
    "resume",
]

# The words that mean "hand it back" on their own. English, and the Tenglish he
# actually types: "continue chey", "nuvvu continue chey", "inka chey", "munduku".
CONTINUE_WORDS = frozenset({"continue", "resume", "carry", "on", "proceed"})
# The Telugu and Tenglish verbs, which mean the same thing and are not English.
CONTINUE_VERBS = frozenset({"chey", "cheyyi", "cheyandi", "inka", "munduku", "kadalu", "kaldhu"})
# Words that carry no content and are allowed around a continuation: a person typing
# "nuvvu continue chey" is saying "you continue", not naming a second task.
FILLER_WORDS = frozenset(
    {
        "nuvvu",
        "me",
        "the",
        "please",
        "now",
        "again",
        "from",
        "where",
        "you",
        "left",
        "it",
        "task",
        "mawa",
        "da",
        "ra",
        "aa",
        "adi",
        "and",
        "go",
        "ahead",
    }
)


# ------------------------------------------------------------------- the readings
@dataclass(frozen=True)
class Screen:
    """What the desktop looked like at one moment, as much as a handoff needs.

    `windows` is front to back, so `front` is the window the person was last in.
    `field` is the text of the field that had keyboard focus, when anything could read
    one: it is the one piece of state that says whether the person edited what the agent
    had typed. `files` is the names in the folder the agent writes to.
    """

    at: float = 0.0
    front: str = ""
    windows: tuple[str, ...] = ()
    field: str | None = None
    files: tuple[str, ...] = ()

    def payload(self) -> dict[str, Any]:
        return {
            "at": round(float(self.at), 3),
            "front": redact(self.front),
            "windows": [redact(title) for title in self.windows],
            "field": None if self.field is None else redact(self.field),
            "files": [redact(name) for name in self.files],
        }

    @classmethod
    def read(cls, data: Any) -> "Screen":
        if not isinstance(data, dict):
            return cls()
        windows = data.get("windows")
        files = data.get("files")
        field_text = data.get("field")
        return cls(
            at=float(data.get("at") or 0.0),
            front=str(data.get("front") or ""),
            windows=tuple(str(title) for title in windows) if isinstance(windows, list) else (),
            field=field_text if isinstance(field_text, str) else None,
            files=tuple(str(name) for name in files) if isinstance(files, list) else (),
        )


@dataclass(frozen=True)
class Step:
    """One line the run wrote, and the two facts about it that a resume needs.

    `sent` says it reached the client; `verified` says something observed its effect.
    A step that was sent and not verified is not a step to skip: it may not have
    happened at all, and the resume says so rather than assuming either way.
    """

    line: str
    verb: str = ""
    sent: bool = False
    verified: bool = False
    detail: str = ""

    def payload(self) -> dict[str, Any]:
        return {
            "line": redact(self.line),
            "verb": self.verb,
            "sent": bool(self.sent),
            "verified": bool(self.verified),
            "detail": redact(self.detail),
        }

    @classmethod
    def read(cls, data: Any) -> "Step":
        if not isinstance(data, dict):
            return cls("")
        return cls(
            line=str(data.get("line") or ""),
            verb=str(data.get("verb") or ""),
            sent=bool(data.get("sent")),
            verified=bool(data.get("verified")),
            detail=str(data.get("detail") or ""),
        )


@dataclass(frozen=True)
class Checkpoint:
    """One stopped run, kept so it can be handed back.

    `reason` is the ending the loop gave, in the loop's own words ("interrupted (user
    input)", "step failed", "budget"), because the person asking what happened should
    read the same sentence the history shows.
    """

    task: str
    at: float = 0.0
    reason: str = ""
    steps: tuple[Step, ...] = ()
    remaining: tuple[str, ...] = ()
    screen: Screen = field(default_factory=Screen)

    @property
    def done(self) -> tuple[Step, ...]:
        """The lines that were verified, in the order they ran."""
        return tuple(step for step in self.steps if step.verified)

    @property
    def unsure(self) -> tuple[Step, ...]:
        """The lines that were sent and nothing confirmed."""
        return tuple(step for step in self.steps if step.sent and not step.verified)

    @property
    def handed_back(self) -> bool:
        """Whether there is anything to hand back at all."""
        return bool(self.task.strip())

    def payload(self) -> dict[str, Any]:
        return {
            "task": redact(self.task),
            "at": round(float(self.at), 3),
            "reason": redact(self.reason),
            "steps": [step.payload() for step in self.steps],
            "remaining": [redact(line) for line in self.remaining],
            "screen": self.screen.payload(),
        }

    @classmethod
    def read(cls, data: Any) -> "Checkpoint":
        if not isinstance(data, dict):
            return cls("")
        steps = data.get("steps")
        remaining = data.get("remaining")
        return cls(
            task=str(data.get("task") or ""),
            at=float(data.get("at") or 0.0),
            reason=str(data.get("reason") or ""),
            steps=tuple(Step.read(item) for item in steps) if isinstance(steps, list) else (),
            remaining=tuple(str(line) for line in remaining) if isinstance(remaining, list) else (),
            screen=Screen.read(data.get("screen")),
        )


class Desk(Protocol):
    """What a handoff needs from a desktop: one look, and nothing else."""

    def screen(self) -> Screen: ...


def observe(desk: Desk | None, *, at: float | None = None) -> Screen:
    """One look at the desktop, or the empty reading when nothing can be seen.

    A desk that raises is an empty reading, not a failure: a checkpoint written on a
    machine whose accessibility layer is busy is still worth more than none, and the
    resume is the side that decides whether an empty reading can be acted on.
    """
    if desk is None:
        return Screen(at=time.monotonic() if at is None else at)
    try:
        seen = desk.screen()
    except Exception:
        return Screen(at=time.monotonic() if at is None else at)
    if seen is None:
        return Screen(at=time.monotonic() if at is None else at)
    if at is None:
        return seen
    return Screen(at=at, front=seen.front, windows=seen.windows, field=seen.field, files=seen.files)


# ----------------------------------------------------------------- the real desk
class WindowsDesk:
    """The real reading on Windows: window titles, the focused field, a folder's names.

    Every call is passive. The window list enumerates the desktop and `focusfield.read`
    asks the control that has focus what it holds; neither moves the pointer, posts a
    key or brings a window forward, which is what makes it safe to take this reading
    while the person is using the machine. Both are asked of the element helper process,
    so neither is a Win32 call in this one. Both are imported at call time so this
    module stays importable on a machine with no Windows, which is where its tests run.

    What it cannot say: a window whose accessibility tree will not answer still has a
    title, so the window is known and its text is not, and `field` is None when no
    control could be read rather than "" (which would mean "an empty field").
    """

    def __init__(self, *, files_folder: str | Path = "", limit: int = 200) -> None:
        self.files_folder = str(files_folder or "")
        self.limit = max(1, int(limit))

    def screen(self) -> Screen:
        titles: tuple[str, ...] = ()
        try:
            from drishti.structure.reader import windows_now

            titles = tuple(window.title for window in windows_now() if window.title)
        except Exception:
            titles = ()
        field_text: str | None = None
        try:
            from drishti.engine.focusfield import read as read_field

            read = read_field()
            field_text = read.text if read is not None else None
        except Exception:
            field_text = None
        return Screen(
            at=time.monotonic(),
            front=titles[0] if titles else "",
            windows=titles,
            field=field_text,
            files=self._files(),
        )

    def _files(self) -> tuple[str, ...]:
        if not self.files_folder:
            return ()
        try:
            return tuple(
                sorted(entry.name for entry in Path(self.files_folder).iterdir() if entry.is_file())[: self.limit]
            )
        except OSError:
            return ()


# ------------------------------------------------------------------- what moved
@dataclass(frozen=True)
class Drift:
    """The difference between the screen at the stop and the screen now.

    Each fact is read, not inferred. `quiet_s` is how long the machine was the person's
    alone, which is the one number that is about time rather than state.
    """

    front_changed: bool = False
    opened: tuple[str, ...] = ()
    closed: tuple[str, ...] = ()
    field_edited: bool = False
    files_added: tuple[str, ...] = ()
    quiet_s: float = 0.0

    @property
    def material(self) -> bool:
        """Whether anything moved that a plan written before it cannot be trusted on."""
        return bool(self.front_changed or self.opened or self.closed or self.field_edited or self.files_added)

    def sentences(self) -> list[str]:
        """What changed, in the words the model reads and the person hears."""
        said: list[str] = []
        if self.opened:
            said.append("these windows opened: " + ", ".join(self.opened[:5]))
        if self.closed:
            said.append("these windows closed: " + ", ".join(self.closed[:5]))
        if self.front_changed:
            said.append("a different window is in front now")
        if self.field_edited:
            said.append("the field I had typed into does not read what I left in it")
        if self.files_added:
            said.append("these files appeared: " + ", ".join(self.files_added[:5]))
        return said


def drift(before: Screen, now: Screen, *, now_at: float | None = None) -> Drift:
    """What changed between two readings.

    Titles are compared as a set for what opened and closed, and the order decides the
    window in front: the same window in the same place is not a change, and a window
    that came forward is, because a plan's next click was aimed at what was in front.
    """
    old = list(before.windows)
    new = list(now.windows)
    opened = tuple(title for title in new if title not in old)
    closed = tuple(title for title in old if title not in new)
    front_changed = bool(before.front and now.front and before.front != now.front)
    field_edited = before.field is not None and now.field is not None and before.field != now.field
    known = set(before.files)
    added = tuple(name for name in now.files if name not in known)
    # The reading's own time, so two readings taken by the same clock measure the quiet
    # stretch between them. A caller that read the screen without stamping it passes
    # `now_at`, and the last resort is this process's clock.
    at = now.at or (time.monotonic() if now_at is None else now_at)
    quiet = max(0.0, at - before.at) if before.at else 0.0
    return Drift(
        front_changed=front_changed,
        opened=opened,
        closed=closed,
        field_edited=field_edited,
        files_added=added,
        quiet_s=quiet,
    )


# ------------------------------------------------------------------ the handback
@dataclass(frozen=True)
class Resume:
    """What resuming means, decided against the screen as it is now.

    `kind` is `continue`, `revise` or `refuse`. `keep` is the remaining lines that can
    still be run as written, which is only ever non-empty when nothing moved. `note` is
    what the model reads before its first turn, and `sentence` is what the person is
    told, so a resume that quietly started a fresh run cannot happen.
    """

    kind: str
    task: str = ""
    note: str = ""
    sentence: str = ""
    keep: tuple[str, ...] = ()
    drop: tuple[str, ...] = ()


def _done_sentence(checkpoint: Checkpoint) -> str:
    done = [step.line for step in checkpoint.done if step.line]
    unsure = [step.line for step in checkpoint.unsure if step.line]
    parts: list[str] = []
    if done:
        parts.append("Already done, do not repeat: " + "; ".join(done[:8]))
    if unsure:
        parts.append("Sent but nothing confirmed: " + "; ".join(unsure[:8]))
    return ". ".join(parts)


def continuation(request: str) -> bool:
    """Whether this request means "hand it back" rather than a new task.

    The rule is deliberately narrow. A request is a continuation when every word in it
    is either a continuation word or filler, and at least one word is a continuation.
    "continue", "nuvvu continue chey" and "continue from where you left" pass;
    "continue the deck" does not, because "deck" names work and a handoff that swallowed
    it would resume the wrong task.
    """
    from drishti.engine.watch import tokens

    words = tokens(request or "")
    if not words:
        return False
    if not any(word in CONTINUE_WORDS or word in CONTINUE_VERBS for word in words):
        return False
    return all(word in CONTINUE_WORDS or word in CONTINUE_VERBS or word in FILLER_WORDS for word in words)


def resume(checkpoint: Checkpoint, now: Screen, *, journal_ok: bool = True) -> Resume:
    """Decide what handing the task back means, from the checkpoint and the screen.

    Three answers and no fourth. `refuse` is used when resuming would be a guess: a
    journal that does not follow (so "already done" cannot be known), no task to resume,
    or a screen nothing could read. `continue` is used only when nothing moved, and even
    then a line that already ran verified is dropped rather than repeated. `revise` is
    used when anything moved: the remaining plan is dropped and the planner decides
    again, with the drift said in words.
    """
    if not journal_ok:
        return Resume(
            kind="refuse",
            sentence=(
                "the action journal does not follow, so I cannot tell which lines already ran; "
                "I will not resume on a guess"
            ),
        )
    if not checkpoint.handed_back:
        return Resume(kind="refuse", sentence="there is no stopped task to hand back")
    if not now.windows and not now.front:
        return Resume(
            kind="refuse",
            sentence="I cannot see the screen now, so I cannot tell where this task had got to; nothing was resumed",
        )

    moved = drift(checkpoint.screen, now)
    done = {step.line for step in checkpoint.done if step.line}
    keep = tuple(line for line in checkpoint.remaining if line not in done)
    dropped_by_repeat = tuple(line for line in checkpoint.remaining if line in done)
    where = now.front or "the screen"
    history = _done_sentence(checkpoint)

    if not moved.material:
        note = (
            "This task was stopped part-way and the person has handed it back. "
            f"{history + '. ' if history else ''}"
            f"The screen has not changed since I stopped: {where} is still in front. "
            "Continue from the screen as it is now, and do not repeat a line that already worked."
        )
        if dropped_by_repeat:
            note += " I am not repeating: " + "; ".join(dropped_by_repeat[:5]) + "."
        return Resume(
            kind="continue",
            task=checkpoint.task,
            note=note,
            keep=keep,
            drop=dropped_by_repeat,
            sentence=f"picking up {checkpoint.task!r} where I stopped, from {where}",
        )

    changed = moved.sentences()
    note = (
        "This task was stopped part-way and the person has driven the machine since. "
        f"{history + '. ' if history else ''}"
        "While I was stopped, " + "; ".join(changed) + ". "
        f"The window in front now is {where}. "
        "The plan I had was written for the screen I stopped on, so it is not being replayed. "
        "Decide from the screen as it is now, keep the work that is already done, and do not repeat a line that already worked."
    )
    return Resume(
        kind="revise",
        task=checkpoint.task,
        note=note,
        keep=(),
        drop=tuple(checkpoint.remaining),
        sentence=(
            "the screen changed while you had it (" + ", ".join(changed) + "), so I am deciding again "
            f"from {where} rather than repeating the steps I had"
        ),
    )


# ---------------------------------------------------------------------- the store
class Store:
    """One checkpoint on disk, replaced atomically, read back as it was written.

    One slot on purpose. A handoff is about the task that was just stopped; a stack of
    them would be a queue of old work the person never asked to resume, and the one
    behind the current one would be resumed by accident the first time a stop was
    followed by two "continue"s.
    """

    def __init__(self, path: str | Path, *, clock: Any = None) -> None:
        self.path = Path(path)
        self._clock = clock or time.monotonic

    def exists(self) -> bool:
        return self.path.exists()

    def save(self, checkpoint: Checkpoint) -> None:
        """Write the checkpoint. A folder that cannot be written is not fatal."""
        ensure_private(self.path.parent)
        body = json.dumps(checkpoint.payload(), sort_keys=True, ensure_ascii=False, allow_nan=False)
        handle, temporary = tempfile.mkstemp(dir=str(self.path.parent), prefix=".handoff-", suffix=".json")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(body + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except OSError:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def load(self) -> Checkpoint | None:
        """The checkpoint, or None when there is none or it cannot be read.

        A file that does not parse is None rather than an exception: the person asking
        to continue a task that no longer has a readable record should be told there is
        nothing to continue, not shown a traceback.
        """
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError:
            return None
        try:
            data = json.loads(raw)
        except ValueError:
            return None
        checkpoint = Checkpoint.read(data)
        return checkpoint if checkpoint.handed_back else None

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
