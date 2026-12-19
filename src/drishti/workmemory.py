"""Work memory: what this machine has done, so the second attempt starts from it.

A skill replays a workflow and a lesson remembers what went wrong. Neither answers the
question a person asks the day after: what did it actually do, in which app, and where
was that control. This module is that record, plus the two things built on it - a repeat
that refuses rather than substitutes, and a correction that reaches the next attempt.

**What one record holds.** The words that asked for the work, the app it ran in, the
window it started from, every step that ran, how the run ended, and any correction the
person made. A step is either a command that means the same thing tomorrow (`open`, a key
chord, a wait) or a control named by its role and its name. A coordinate is never stored:
a pixel is true of one window for one minute, and replaying one is how a click lands in
the wrong place.

**What it never keeps.** Not what was typed - not the characters, not a hash of them, not
a fragment. A step that typed into a control records the control and how many characters
went into it, and nothing else. A memory that keeps keystrokes is a keystroke log of
everything a person ever typed into Drishti - passwords, messages, whatever was in the
box - and this file is plain text on their own disk. The same rule for a key chord: a
chord is navigation and is kept; a string sent as keystrokes is content and is not.

**Where it lives.** `<data_dir>/work-memory.jsonl`, one JSON object per line, owner-only
through `private_dir.ensure_private`, written through a temp file and an atomic replace
under the journal's own append lock, and every string through `redact` at the write - the
same door the action journal uses.

**The retention rule**, stated so it can be checked rather than assumed: at most
`MAX_RECORDS` records, nothing older than `MAX_AGE_S`, and the newest `KEEP_NEWEST`
always kept even when they are older than that, because a machine used twice a month
still remembers the last thing it did. Trimming happens on every write, oldest first. A
record is bounded too - `MAX_STEPS` steps, `MAX_TEXT` characters per string,
`MAX_CORRECTIONS` corrections - and a run longer than that is stored with the excess
dropped and says so in its own record rather than growing without a ceiling.

Nothing here acts. It reads and writes one file, and the caller decides what to do with
the answer.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from drishti.app_notes import app_key
from drishti.private_dir import ensure_private
from drishti.redact import redact

from .engine.journal import _append_lock

FILE_NAME = "work-memory.jsonl"
VERSION = 1

# The retention rule. Stated in docs/MEMORY.md as well, because a rule that lives only
# in a constant is a rule nobody can hold the product to.
MAX_RECORDS = 200
MAX_AGE_S = 30 * 24 * 60 * 60
KEEP_NEWEST = 10

# The per-record bounds.
MAX_STEPS = 40
MAX_TEXT = 300
MAX_ASKED = 512
MAX_WINDOW = 200
MAX_DETAIL = 300
MAX_CORRECTIONS = 5
MAX_SAID = 300
MAX_LABEL = 200
MAX_ROLE = 64
MAX_TARGET = 200
MAX_KEYS = 80
MAX_CHARS = 20000

DONE = "done"
UNVERIFIED = "unverified"
STOPPED = "stopped"
FAILED = "failed"
STATUSES = frozenset({DONE, UNVERIFIED, STOPPED, FAILED})

# A step is one of these. `open`, `press` and `wait` are the grammar's own verbs; the two
# control actions name a control instead of a place; `plan` is the honest answer for a
# step that cannot be repeated (a coordinate, a drag, typing into whatever had focus).
OPEN = "open"
PRESS = "press"
WAIT = "wait"
PRESS_CONTROL = "press_control"
TYPE_CONTROL = "type_control"
PLAN = "plan"
ACTIONS = frozenset({OPEN, PRESS, WAIT, PRESS_CONTROL, TYPE_CONTROL, PLAN})
# A typed step is repeatable with a gap: the control is known and the words are asked for,
# which is what keeps a memory that never stores characters still able to repeat a note.
REPEATABLE_ACTIONS = frozenset({OPEN, PRESS, WAIT, PRESS_CONTROL, TYPE_CONTROL})

# How a correction was made.
STOPPED_BY_PERSON = "stopped"
TOLD = "told"
CORRECTION_KINDS = frozenset({STOPPED_BY_PERSON, TOLD})

# The lane a run came through, so a reader can tell the planner's work from an instant
# command that never asked a model.
PLANNER = "planner"
DIRECT = "direct"


# ------------------------------------------------------------------- the pieces
def _clip(value: Any, limit: int) -> str:
    """The string, redacted and cut to its bound. Every field that reaches the file."""
    text = redact(str(value or "")).strip()
    return text[:limit]


def _printable(text: str) -> bool:
    return all(character.isprintable() or character in "\n\t" for character in text)


@dataclass(frozen=True)
class Step:
    """One remembered step: a command that repeats, or a control that can be re-found."""

    action: str
    role: str = ""
    label: str = ""
    target: str = ""  # an `open` target: an app or a file name
    keys: str = ""  # a key chord, which is navigation
    chars: int = 0  # how much was typed into a control - never what
    ms: int = 0

    @property
    def repeatable(self) -> bool:
        return self.action in REPEATABLE_ACTIONS

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"action": self.action}
        if self.role:
            out["role"] = self.role
        if self.label:
            out["label"] = self.label
        if self.target:
            out["target"] = self.target
        if self.keys:
            out["keys"] = self.keys
        if self.chars:
            out["chars"] = self.chars
        if self.ms:
            out["ms"] = self.ms
        return out

    @classmethod
    def read(cls, data: Any) -> "Step | None":
        """One stored step, or None when it is not a step this build can use.

        A stored `type_control` that carries characters is refused rather than loaded:
        a file written by an older or a hand-edited build must not become a keystroke
        log by being read back.
        """
        if not isinstance(data, dict):
            return None
        action = str(data.get("action") or "")
        if action not in ACTIONS:
            return None
        if action == TYPE_CONTROL and ("text" in data or "typed" in data or "value" in data):
            return None
        if set(data) - {"action", "role", "label", "target", "keys", "chars", "ms"}:
            return None
        try:
            step = cls(
                action=action,
                role=_clip(data.get("role", ""), MAX_ROLE),
                label=_clip(data.get("label", ""), MAX_LABEL),
                target=_clip(data.get("target", ""), MAX_TARGET),
                keys=_clip(data.get("keys", ""), MAX_KEYS),
                chars=max(0, min(MAX_CHARS, int(data.get("chars", 0) or 0))),
                ms=max(0, int(data.get("ms", 0) or 0)),
            )
        except (TypeError, ValueError):
            return None
        if action in (PRESS_CONTROL, TYPE_CONTROL) and not step.label:
            return None
        if action == OPEN and not step.target:
            return None
        if action == PRESS and not step.keys:
            return None
        return step

    def describe(self) -> str:
        """One line a person reads in `drishti memory show`."""
        if self.action == OPEN:
            return f'open "{self.target}"'
        if self.action == PRESS:
            return f"press {self.keys}"
        if self.action == WAIT:
            return f"wait {self.ms}"
        if self.action == PRESS_CONTROL:
            return f'press {self.role or "control"} "{self.label}"'
        if self.action == TYPE_CONTROL:
            count = f"{self.chars} character(s)" if self.chars else "text"
            return f'type {count} into {self.role or "control"} "{self.label}"'
        return "a step that cannot be repeated (a place, not a control)"


@dataclass(frozen=True)
class Correction:
    """What the person did about a run: stopped it, or said what to do instead."""

    at: float
    kind: str
    step: int = 0
    said: str = ""

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"at": round(float(self.at), 3), "kind": self.kind}
        if self.step:
            out["step"] = int(self.step)
        if self.said:
            out["said"] = self.said
        return out

    @classmethod
    def read(cls, data: Any) -> "Correction | None":
        if not isinstance(data, dict):
            return None
        kind = str(data.get("kind") or "")
        if kind not in CORRECTION_KINDS:
            return None
        try:
            at = float(data.get("at", 0.0))
            step = int(data.get("step", 0) or 0)
        except (TypeError, ValueError):
            return None
        return cls(at=at, kind=kind, step=max(0, step), said=_clip(data.get("said", ""), MAX_SAID))

    def describe(self) -> str:
        if self.kind == TOLD and self.said:
            return f'the person said: "{self.said}"'
        if self.step:
            return f"the person stopped it at step {self.step}"
        return "the person stopped it"


@dataclass(frozen=True)
class Run:
    """One finished run, as it is remembered."""

    id: str
    at: float
    asked: str
    app: str = ""
    window: str = ""
    lane: str = PLANNER
    result: str = FAILED
    detail: str = ""
    steps: tuple[Step, ...] = ()
    corrections: tuple[Correction, ...] = ()
    dropped_steps: int = 0

    @property
    def ok(self) -> bool:
        return self.result == DONE

    @property
    def replayable(self) -> bool:
        """Whether this run can be run again without inventing anything."""
        return not self.why_not_replayable()

    def why_not_replayable(self) -> str:
        """Why this run cannot be repeated, in one sentence, or "" when it can.

        The reasons are ordered from the most specific to the most general, because the
        sentence is what a person reads when they said "do that again".
        """
        if self.result == STOPPED:
            return f"that run was stopped ({self.detail or 'by the person'}), so there is nothing finished to repeat"
        if self.result != DONE:
            return f"that run ended {self.result} ({self.detail or 'no reason recorded'}), so it is not a thing to repeat"
        if not self.steps:
            return "that run has no steps recorded, so there is nothing to repeat"
        if not self.app:
            return "that run does not say which app it ran in, so repeating it would be a guess"
        for index, step in enumerate(self.steps, 1):
            if not step.repeatable:
                return (
                    f"step {index} of that run ({step.describe()}) is a place rather than a control, "
                    "so repeating it would be a guess"
                )
        if self.dropped_steps:
            return f"that run was longer than a record holds, and {self.dropped_steps} step(s) are missing from it"
        return ""

    @property
    def needs_text(self) -> int:
        """How many steps typed text the memory does not hold: a repeat asks for it."""
        return sum(1 for step in self.steps if step.action == TYPE_CONTROL)

    @property
    def opens_its_app(self) -> bool:
        """Whether the first step is the one that opens the app the run happened in."""
        first = self.steps[0] if self.steps else None
        if first is None or first.action != OPEN or not self.app:
            return False
        return app_key(first.target) == app_key(self.app)

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "v": VERSION,
            "id": self.id,
            "at": round(float(self.at), 3),
            "asked": self.asked,
            "app": self.app,
            "lane": self.lane,
            "result": self.result,
            "steps": [step.as_dict() for step in self.steps],
        }
        if self.window:
            out["window"] = self.window
        if self.detail:
            out["detail"] = self.detail
        if self.corrections:
            out["corrections"] = [item.as_dict() for item in self.corrections]
        if self.dropped_steps:
            out["dropped_steps"] = self.dropped_steps
        return out

    @classmethod
    def read(cls, data: Any) -> "Run | None":
        """One stored record, or None when it is not a record this build can use."""
        if not isinstance(data, dict) or int(data.get("v", 0) or 0) != VERSION:
            return None
        result = str(data.get("result") or "")
        if result not in STATUSES:
            return None
        rows = data.get("steps")
        if not isinstance(rows, list):
            return None
        steps: list[Step] = []
        for row in rows[:MAX_STEPS]:
            step = Step.read(row)
            if step is None:
                # One unreadable step makes the whole record a lie about what ran, so
                # the record is refused rather than loaded with a gap in it.
                return None
            steps.append(step)
        corrections: list[Correction] = []
        raw_corrections = data.get("corrections")
        if isinstance(raw_corrections, list):
            for row in raw_corrections[:MAX_CORRECTIONS]:
                item = Correction.read(row)
                if item is not None:
                    corrections.append(item)
        try:
            at = float(data.get("at", 0.0))
            dropped = int(data.get("dropped_steps", 0) or 0)
        except (TypeError, ValueError):
            return None
        run_id = _clip(data.get("id", ""), 64)
        asked = _clip(data.get("asked", ""), MAX_ASKED)
        if not run_id or not asked:
            return None
        return cls(
            id=run_id,
            at=at,
            asked=asked,
            app=_clip(data.get("app", ""), 120),
            window=_clip(data.get("window", ""), MAX_WINDOW),
            lane=DIRECT if data.get("lane") == DIRECT else PLANNER,
            result=result,
            detail=_clip(data.get("detail", ""), MAX_DETAIL),
            steps=tuple(steps),
            corrections=tuple(corrections),
            dropped_steps=max(0, dropped),
        )

    def when(self) -> str:
        """The record's time, in the machine's own clock, for a person to read."""
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(self.at))


def new_id(at: float) -> str:
    """A record's name: sortable by time, and unique within a millisecond."""
    return f"w-{int(at * 1000)}-{secrets.token_hex(2)}"


def note_run(
    *,
    asked: str,
    app: str = "",
    window: str = "",
    lane: str = PLANNER,
    result: str = FAILED,
    detail: str = "",
    steps: Iterable[dict[str, Any]] = (),
    at: float | None = None,
) -> Run:
    """Build the record for a finished run, bounded before it is ever written."""
    when = float(at if at is not None else time.time())
    kept: list[Step] = []
    total = 0
    for row in steps:
        total += 1
        if len(kept) >= MAX_STEPS:
            continue
        step = Step.read(row)
        if step is not None:
            kept.append(step)
    return Run(
        id=new_id(when),
        at=when,
        asked=_clip(asked, MAX_ASKED),
        app=_clip(app, 120),
        window=_clip(window, MAX_WINDOW),
        lane=DIRECT if lane == DIRECT else PLANNER,
        result=result if result in STATUSES else FAILED,
        detail=_clip(detail, MAX_DETAIL),
        steps=tuple(kept),
        # A run the person stopped is the correction the next attempt reads. A run that
        # stopped for any other reason (a kill switch, a dead client) is not: nobody
        # said the work was wrong, and saying so would put words in their mouth.
        corrections=(
            (Correction(at=when, kind=STOPPED_BY_PERSON, step=len(kept)),)
            if (result == STOPPED and "user input" in str(detail or "").lower() and kept)
            else ()
        ),
        dropped_steps=max(0, total - len(kept)),
    )


# ------------------------------------------------------- a step from the engine
def _chord(decision: Any) -> str:
    """A key chord as one string, or "" when the keys are really content.

    A chord is navigation: `ctrl+s`, `alt+tab`, `enter`. A "key" longer than a word, or
    one carrying a space, is text that went out as keystrokes, and text is content.
    """
    keys = getattr(decision, "keys", ()) or ()
    if isinstance(keys, str):
        keys = (keys,)
    parts = [str(key).strip().lower() for key in keys if str(key).strip()]
    if not parts:
        single = str(getattr(decision, "key", "") or "").strip()
        parts = [single.lower()] if single else []
    if not parts:
        return ""
    for part in parts:
        if len(part) > 16 or " " in part:
            return ""
    chord = "+".join(parts)
    return chord[:MAX_KEYS]


def step_from(decision: Any, control: dict[str, str] | None) -> dict[str, Any]:
    """The remembered step for one line the engine carried out.

    `control` is the table's own row for the element the line named, when it named one:
    `{"role": ..., "title": ...}`. A line that aimed at a pixel, dragged, scrolled or
    typed into whatever had focus has no control and becomes `plan` - the honest record
    of a step that cannot be repeated.
    """
    verb = str(getattr(decision, "verb", "") or "")
    role = _clip((control or {}).get("role", ""), MAX_ROLE)
    label = _clip((control or {}).get("title", ""), MAX_LABEL)
    if verb == "open":
        target = str(getattr(decision, "text", "") or getattr(decision, "target", "") or "")
        step = Step(OPEN, target=_clip(target, MAX_TARGET))
        return step.as_dict() if step.target else Step(PLAN).as_dict()
    if verb == "press":
        chord = _chord(decision)
        return Step(PRESS, keys=chord).as_dict() if chord else Step(PLAN).as_dict()
    if verb == "wait":
        try:
            ms = int(getattr(decision, "ms", 0) or 0)
        except (TypeError, ValueError):
            ms = 0
        return Step(WAIT, ms=max(0, ms)).as_dict()
    if role and label:
        if verb in ("type", "el_type"):
            # How much went in, never what. The length is enough for a replay to notice
            # that the field is the wrong one.
            typed = str(getattr(decision, "text", "") or "")
            return Step(TYPE_CONTROL, role=role, label=label, chars=min(MAX_CHARS, len(typed))).as_dict()
        if verb in ("click", "double", "focus"):
            return Step(PRESS_CONTROL, role=role, label=label).as_dict()
    return Step(PLAN).as_dict()


# ------------------------------------------------------------------ the store
@dataclass
class Memory:
    """The work-memory file: one JSON object per finished run, bounded and private."""

    path: Path
    clock: Callable[[], float] = time.time

    @classmethod
    def in_data_dir(cls, data_dir: str | Path, *, clock: Callable[[], float] = time.time) -> "Memory":
        """The store a data folder keeps, in the same folder as lessons and notes."""
        return cls(path=Path(str(data_dir)).expanduser() / FILE_NAME, clock=clock)

    # -- reading ---------------------------------------------------------
    def runs(self) -> list[Run]:
        """Every record this build can read, newest first."""
        return sorted(self._read(), key=lambda run: run.at, reverse=True)

    def _read(self) -> list[Run]:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError:
            return []
        out: list[Run] = []
        for line in raw.split("\n"):
            if not line.strip():
                continue
            try:
                data = json.loads(line)
            except ValueError:
                continue
            run = Run.read(data)
            if run is not None:
                out.append(run)
        return out

    def newest(self, *, app: str = "", done_only: bool = True) -> Run | None:
        """The newest record, for one app when `app` names one."""
        for run in self.runs():
            if done_only and not run.ok:
                continue
            if app and not _same_app(run.app, app):
                continue
            return run
        return None

    def choose(self, app: str = "") -> Run | None:
        """The run "do that again" means: the newest in this app, else the newest overall.

        The fallback is stated rather than silent: the caller says which run it picked,
        with its time and its app, so a person can see it is not the one they meant.
        """
        return self.newest(app=app) or self.newest()

    def get(self, run_id: str) -> Run | None:
        for run in self.runs():
            if run.id == run_id:
                return run
        return None

    def find(self, words: str) -> list[Run]:
        """Records whose request or whose controls carry every content word given."""
        wanted = _words(words)
        if not wanted:
            return []
        out: list[Run] = []
        for run in self.runs():
            haystack = _words(" ".join([run.asked, run.app, run.window, *(step.label for step in run.steps)]))
            if wanted <= haystack:
                out.append(run)
        return out

    def where(self, words: str) -> list[Finding]:
        """Where a control by this name was last found, newest first.

        This is the answer to "where was that setting": the app, the window and the
        control's own role and name, out of the last run that used it. Nothing is
        inferred - a name the record never held answers with nothing.
        """
        wanted = _words(words)
        if not wanted:
            return []
        out: list[Finding] = []
        for run in self.runs():
            for index, step in enumerate(run.steps, 1):
                if not step.label:
                    continue
                if not wanted <= _words(step.label):
                    continue
                out.append(Finding(run=run, step=step, index=index))
        return out

    # -- writing ---------------------------------------------------------
    def record(self, run: Run) -> Run | None:
        """Keep one run. A file that cannot be written is no memory, never a failed task."""
        if not run.id or not run.asked:
            return None
        try:
            ensure_private(self.path.parent)
        except OSError:
            return None
        try:
            with _append_lock(self.path):
                kept = [old for old in self._read() if old.id != run.id]
                kept.append(run)
                self._write(_trim(kept, self.clock()))
        except (OSError, TimeoutError):
            return None
        return run

    def correct(self, run_id: str, said: str) -> Run | None:
        """Attach the person's own words to a record, and keep it as the correction."""
        run = self.get(run_id)
        if run is None:
            return None
        correction = Correction(at=float(self.clock()), kind=TOLD, step=len(run.steps), said=_clip(said, MAX_SAID))
        corrections = (*run.corrections, correction)[-MAX_CORRECTIONS:]
        updated = replace(run, corrections=corrections)
        return self.record(updated)

    def forget(self, what: str) -> ForgetReport:
        """Delete one record, one app's records, or all of them. Loud about what went."""
        target = (what or "").strip()
        if not target:
            return ForgetReport(what=target, count=0, apps=())
        runs = self._read()
        if target.lower() == "all":
            went = runs
        else:
            named = self.get(target)
            if named is not None:
                went = [named]
            else:
                went = [run for run in runs if _same_app(run.app, target)]
        if not went:
            return ForgetReport(what=target, count=0, apps=())
        gone_ids = {run.id for run in went}
        kept = [run for run in runs if run.id not in gone_ids]
        try:
            with _append_lock(self.path):
                self._write(kept)
        except (OSError, TimeoutError) as exc:
            raise MemoryError(f"nothing was forgotten: {self.path} could not be written ({exc})") from exc
        apps = tuple(sorted({run.app for run in went if run.app}))
        return ForgetReport(what=target, count=len(went), apps=apps)

    def _write(self, runs: Iterable[Run]) -> None:
        ensure_private(self.path.parent)
        body = "".join(json.dumps(run.as_dict(), ensure_ascii=False, sort_keys=True) + "\n" for run in runs)
        temporary = self.path.with_suffix(".tmp")
        # Owner-only from the moment it exists, not after: a record written 0644 and
        # chmod-ed afterwards was readable for as long as the write took.
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(body)
        os.replace(temporary, self.path)

    # -- what the planner is told ----------------------------------------
    def correction_line(self, app: str) -> str:
        """One line for the next task in this app, when the person corrected the last one.

        Only a correction is rendered. A record with nothing to say about what went wrong
        adds nothing to the prompt: the planner is told what to do differently, not a
        history it did not ask for.
        """
        if not app:
            return ""
        for run in self.runs():
            if not _same_app(run.app, app):
                continue
            for correction in reversed(run.corrections):
                if correction.kind == TOLD and correction.said:
                    return (
                        f'Last time in {run.app}, on "{run.asked}", the person corrected this: '
                        f'"{correction.said}". Do that instead of what the record shows.'
                    )
                if correction.kind == STOPPED_BY_PERSON:
                    where = f" at step {correction.step}" if correction.step else ""
                    step = run.steps[correction.step - 1] if 0 < correction.step <= len(run.steps) else None
                    what = f" ({step.describe()})" if step is not None else ""
                    return (
                        f"Last time in {run.app}, on \"{run.asked}\", the person stopped this{where}{what}. "
                        "Do not repeat that step without asking; they may have done it themselves."
                    )
            # The newest run in this app is the one the correction would belong to, and
            # it carries none: nothing to say rather than an older run's story.
            return ""
        return ""

    def summary(self) -> dict[str, Any]:
        """What is on disk, for `drishti memory --json` and for a doc that counts it."""
        runs = self.runs()
        return {
            "path": str(self.path),
            "count": len(runs),
            "oldest": runs[-1].when() if runs else "",
            "newest": runs[0].when() if runs else "",
            "apps": sorted({run.app for run in runs if run.app}),
            "max_records": MAX_RECORDS,
            "max_age_days": round(MAX_AGE_S / 86400),
            "keep_newest": KEEP_NEWEST,
        }


def _trim(runs: list[Run], now: float) -> list[Run]:
    """The records that survive: the rule in the module docstring, applied oldest first."""
    ordered = sorted(runs, key=lambda run: run.at)
    fresh = [run for run in ordered if now - run.at <= MAX_AGE_S]
    kept = fresh[-MAX_RECORDS:]
    if len(kept) < KEEP_NEWEST:
        # The newest are kept whatever their age: a machine used twice a month still has
        # to be able to answer "do that again".
        kept = ordered[-KEEP_NEWEST:]
    return kept


def _same_app(stored: str, named: str) -> bool:
    """The rule `lessons.same_app` already applies: one app, however it is spelled."""
    from .lessons import same_app

    return same_app(stored, named)


def _words(text: str) -> set[str]:
    return {word for word in str(text or "").lower().split() if word}


# "Do that again", in the ways it is actually said. The whole request has to be one of
# these: "again" inside a longer sentence ("try again when the page loads") is an
# instruction about something else, and matching it loosely would replay the wrong run.
AGAIN_PHRASES = frozenset(
    {
        "do that again",
        "do it again",
        "that again",
        "again",
        "same again",
        "one more time",
        "repeat that",
        "repeat it",
        "malli chey",
        "malli cheyyi",
        "malli cheyandi",
        "malli cheyava",
        "marala chey",
        "malli ade",
        "phir se karo",
        "phir se",
        "dobara karo",
        "fir se karo",
    }
)


def again_text(text: str) -> bool:
    """Whether the whole request is "do that again", in one of the ways it is said."""
    flat = " ".join(str(text or "").lower().replace("?", " ").replace(".", " ").replace("!", " ").split())
    return flat in AGAIN_PHRASES


@dataclass(frozen=True)
class Finding:
    """A control the record holds, and the run that used it."""

    run: Run
    step: Step
    index: int

    def sentence(self) -> str:
        window = f' in "{self.run.window}"' if self.run.window else ""
        return (
            f'{self.run.app}{window}: {self.step.role or "control"} "{self.step.label}" '
            f"(step {self.index} of the run on {self.run.when()})"
        )


@dataclass(frozen=True)
class ForgetReport:
    """What `drishti memory forget` did, so it can be said out loud."""

    what: str
    count: int
    apps: tuple[str, ...]

    def sentence(self) -> str:
        if not self.count:
            return f"nothing was forgotten: there is no record matching {self.what!r}"
        where = f" ({', '.join(self.apps)})" if self.apps else ""
        records = "record" if self.count == 1 else "records"
        return f"forgot {self.count} {records}{where}"


@dataclass(frozen=True)
class Gap:
    """A step whose words the memory does not hold: it knows where, not what.

    The characters were never stored, so a repeat asks for them - and the plan carries
    the control they go into, already found on this screen, so the answer needs no
    second lookup and no guess.
    """

    index: int
    number: int
    role: str
    label: str
    chars: int = 0

    def prompt(self) -> str:
        count = f"{self.chars} character(s) last time" if self.chars else "text"
        return f'step {self.index} types into {self.role or "control"} "{self.label}" ({count}); what should it say?'

    def line(self, text: str) -> str:
        from .engine.commands import quote

        return f"type #{self.number} {quote(text)}"


@dataclass(frozen=True)
class Plan:
    """What repeating a record would run: lines, the gaps it asks for, or the refusal.

    `parts` keeps the order of the record, because a gap is a step in the middle of a
    run and not an appendix to it: a plan that ran the typing last would type into
    whatever the following steps left focused.
    """

    parts: tuple[str | Gap, ...] = ()
    refused_at: int = 0
    reason: str = ""

    @property
    def ok(self) -> bool:
        return not self.reason

    @property
    def lines(self) -> tuple[str, ...]:
        """The steps that need no content. With a gap, the plan is not runnable yet."""
        return tuple(part for part in self.parts if isinstance(part, str))

    @property
    def gaps(self) -> tuple[Gap, ...]:
        return tuple(part for part in self.parts if isinstance(part, Gap))

    @property
    def ready(self) -> bool:
        return self.ok and not self.gaps

    def fill(self, texts: Mapping[int, str]) -> tuple[str, ...]:
        """The whole run, with each gap's words in the step where the record had it."""
        out: list[str] = []
        for part in self.parts:
            if isinstance(part, Gap):
                if part.index not in texts:
                    raise KeyError(part.index)
                out.append(part.line(str(texts[part.index])))
            else:
                out.append(part)
        return tuple(out)


def plan(run: Run, table: Any, *, front_app: str = "") -> Plan:
    """Turn a remembered run back into lines, or refuse with the step that stops it.

    Every control is re-found in the table the screen is showing now, through
    `structure.ladder`: not found, two candidates, a greyed-out control or one inside a
    dialog is a refusal that names the step. Nothing here falls back to a coordinate, a
    nearest name or a different app, and nothing is planned fresh: a record that cannot
    be repeated says why instead.
    """
    reason = run.why_not_replayable()
    if reason:
        return Plan(refused_at=1 if run.steps else 0, reason=reason)
    if front_app and not _same_app(run.app, front_app) and not run.opens_its_app:
        return Plan(
            refused_at=1,
            reason=f"that was done in {run.app}, and {front_app} is in front now; I will not repeat it in another app",
        )
    from .structure import ladder

    rows = ladder.rows_of(table)
    if not rows:
        return Plan(refused_at=1, reason="there is no list of controls for the screen in front, so nothing is repeated")
    parts: list[str | Gap] = []
    for index, step in enumerate(run.steps, 1):
        if step.action == OPEN:
            parts.append(f'open "{step.target}"')
            continue
        if step.action == PRESS:
            parts.append(f"press {step.keys}")
            continue
        if step.action == WAIT:
            parts.append(f"wait {step.ms}")
            continue
        roles = frozenset({ladder.role_name(step.role)}) if step.role else None
        answer = ladder.resolve(rows, step.label, roles=roles)
        if answer.state != ladder.FOUND or answer.row is None:
            return Plan(refused_at=index, reason=_refusal(index, step, answer.state, answer.question, rows))
        if step.action == TYPE_CONTROL:
            # The control is found; only the words are missing, and they are the one
            # thing this file never holds. A gap, not a refusal.
            parts.append(Gap(index, answer.row.number, step.role, step.label, step.chars))
            continue
        parts.append(f"click #{answer.row.number}")
    return Plan(parts=tuple(parts))


def _refusal(index: int, step: Step, state: str, question: str, rows: list[Any] | None = None) -> str:
    named = f'{step.role or "control"} "{step.label}"'
    if state == "ask":
        return f"step {index}: {question or f'{named} is a question on this screen, not one control'}"
    if rows and not any(row.name for row in rows):
        # The control is not missing; the window publishes no words. Tk 8.6 is the plain
        # case: every widget is in the table with a correct box and no name, id or help
        # text, so no name can match and saying "not on this screen" would be untrue.
        return (
            f"step {index}: the window in front publishes {len(rows)} controls and none of them has a name, "
            f"so there is no {named} to find by name here; reading the screen by picture is the only route"
        )
    return f"step {index}: no control named {named} is on this screen, and I will not guess at one"
