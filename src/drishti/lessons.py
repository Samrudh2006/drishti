"""Lessons: what this machine has already got wrong, kept so the next plan does not.

A failed line is the most useful thing a run produces and the easiest thing to lose.
The engine already reacts to a failure - `recover` retries a line that did not land,
`repair` replans on a control that moved - but when the run ends, all of it goes with
it: the next session meets the same greyed-out button, the same stale element number,
and gets the same failure for the same reason. This is the file that stops that.

One entry per (app, verb, error code). Each carries how many times it has happened,
when it was last seen, and one line that says what to do instead: either the fix the
engine's own recovery rules name for that code, or - better - that the retry worked,
which is what actually fixed it last time. The next task in that app reads the four
most frequent of them, so the second attempt at a job starts where the first one ended.

What this never does:

* it keeps the error *code*, never the sentence the client sent with it, because that
  sentence can carry what was typed into a field;
* it is not the user's notes: `app_notes` holds what the person asked for, this holds
  what the machine learned, and the prompt labels them differently;
* it changes no rule. A lesson is a hint to the planner, never a permission, never a
  confirmation, and never a reason to skip one.

Where it lives: `<data_dir>/lessons.json`, owner-only, written through a temp file and
an atomic replace, and readable by `drishti lessons`. Nothing here raises into a task:
a broken or locked file means no lessons, not a failed run.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from .app_notes import AppNotesError, _check_app, _while_shared, app_key
from .engine.repair import code_of
from drishti.private_dir import ensure_private

FILE_NAME = "lessons.json"
MAX_APPS = 20
MAX_PER_APP = 6
MAX_VERB = 24
MAX_FIX = 240
MAX_APP_NAME = 256

_VERSION = 1

# What to do instead, per error code. The wording is the engine's own recovery rules
# (`engine/recover.py`, `engine/repair.py`) written as an instruction: this table is
# where a code the client sent becomes a move the planner can make. A code that is not
# here is not guessed at - it is kept with a plain sentence, because a lesson invented
# for an unknown cause is a hint nobody can check.
FIXES: dict[str, str] = {
    "stale_target": (
        "the target moved or the screen changed under the line. Read the screen again and use "
        "the element's new number; do not click the same coordinates a second time."
    ),
    "element_moved": "the control moved between the read and the line. Re-read the element list this turn and use the new number.",
    "control_changed": "the control changed under the line. Re-read the element list before naming it again.",
    "element_gone": (
        "the control is not on the screen any more. Look for its new name or the dialog that replaced it; "
        "never click where it used to be."
    ),
    "element_disabled": "the control is greyed out. Find what has to be filled or ticked before it can be pressed.",
    "off_target_element": "the line landed on a different control than the one named. Use the element number, not coordinates.",
    "no_ack": (
        "the client never acknowledged the line. Check that the client is answering before posting anything else, "
        "then send it once more - a second unacknowledged line is a stuck client, not a stuck screen."
    ),
    "timeout": "the screen did not answer in time. Wait for a fresh frame before the next line.",
    "dry_run_only": "this client only pretends to run that line. Say so; never report it as done.",
    "no_pointer": "the pointer lane is not available in this session. Use click and move lines instead of point.",
    "unclassified": "the line failed and the client's reason did not name a known cause. Say what happened; do not repeat the same line.",
}

RETRY_WORKED = (
    "the same line, sent once more after a fresh look at the screen, worked. When this code appears, "
    "re-read the screen and retry once; a third attempt is a stuck screen."
)


def fix_for(code: str, *, retry_worked: bool = False) -> str:
    """The one line that says what to do about `code`."""
    if retry_worked:
        return RETRY_WORKED
    return FIXES.get((code or "").strip().lower(), FIXES["unclassified"])


@dataclass(frozen=True)
class Lesson:
    """One thing this machine got wrong in one app, and what to do about it."""

    app: str
    verb: str
    code: str
    fix: str
    count: int
    first: float
    last: float

    def line(self) -> str:
        """The lesson as the planner reads it: app, what failed, how often, what to do."""
        times = "once" if self.count == 1 else f"{self.count} times"
        what = f"{self.verb} failed" if self.verb else "a line failed"
        return f"{self.app}: {what} {times} ({self.code}). Do this instead: {self.fix}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "app": self.app,
            "verb": self.verb,
            "code": self.code,
            "fix": self.fix,
            "count": self.count,
            "first": round(float(self.first), 3),
            "last": round(float(self.last), 3),
        }

    @classmethod
    def read(cls, data: Any) -> "Lesson | None":
        """One stored entry, or None when it is not a lesson this build can use."""
        if not isinstance(data, dict):
            return None
        try:
            app = _check_app(data.get("app"))
            verb = str(data.get("verb") or "")[:MAX_VERB]
            code = str(data.get("code") or "")[:MAX_VERB]
            fix = str(data.get("fix") or "")[:MAX_FIX]
            count = int(data.get("count", 0))
            first = float(data.get("first", 0.0))
            last = float(data.get("last", 0.0))
        except (AppNotesError, TypeError, ValueError):
            return None
        if not code or count < 1 or not fix.strip() or not fix.isprintable():
            return None
        return cls(app=app, verb=verb, code=code, fix=fix, count=count, first=first, last=last)


def _verb(value: Any) -> str:
    text = str(value or "").strip().lower()
    return text if text.isprintable() and len(text) <= MAX_VERB else ""


class Lessons:
    """The lessons file: read it whole, write it whole, one writer at a time."""

    def __init__(self, path: str | Path, *, clock: Callable[[], float] = time.time):
        self.path = Path(path).expanduser()
        self.clock = clock

    @classmethod
    def in_data_dir(cls, data_dir: str | Path, *, clock: Callable[[], float] = time.time) -> "Lessons":
        return cls(Path(data_dir).expanduser() / FILE_NAME, clock=clock)

    # ------------------------------------------------------------------ read
    def _read(self) -> list[Lesson]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, ValueError):
            return []
        if not isinstance(raw, dict) or raw.get("version", _VERSION) != _VERSION:
            return []
        rows = raw.get("lessons")
        if not isinstance(rows, list):
            return []
        out: list[Lesson] = []
        for row in rows[: MAX_APPS * MAX_PER_APP]:
            lesson = Lesson.read(row)
            if lesson is not None:
                out.append(lesson)
        return out

    def all(self) -> list[Lesson]:
        """Every lesson, most-seen first."""
        return sorted(self._read(), key=lambda item: (-item.count, -item.last, item.app))

    def for_app(self, app: str | None, limit: int = 4) -> list[Lesson]:
        """The lessons for one app, most-seen first. Never raises: no file means none."""
        if not app or not app_key(app):
            return []
        mine = [lesson for lesson in self.all() if same_app(lesson.app, app)]
        return mine[: max(0, limit)]

    def lines(self, app: str | None, limit: int = 4) -> list[str]:
        return [lesson.line() for lesson in self.for_app(app, limit)]

    def summary(self) -> list[str]:
        """One line per app, for `drishti lessons`."""
        out: list[str] = []
        seen: dict[str, list[Lesson]] = {}
        for lesson in self.all():
            seen.setdefault(app_key(lesson.app), []).append(lesson)
        for rows in seen.values():
            top = rows[0]
            out.append(f"{top.app}: {len(rows)} lesson(s); worst is {top.verb or 'a line'} {top.code} x{top.count}")
        return out

    # ----------------------------------------------------------------- write
    def _write(self, lessons: Iterable[Lesson]) -> None:
        rows = [lesson.as_dict() for lesson in lessons]
        if not rows:
            try:
                _while_shared(self.path.unlink)
            except FileNotFoundError:
                pass
            return
        ensure_private(self.path.parent)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:  # mkstemp makes it 0600
                json.dump({"version": _VERSION, "lessons": rows}, handle, ensure_ascii=False, indent=2)
            _while_shared(lambda: os.replace(tmp, self.path))
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def record(
        self,
        app: str | None,
        verb: str,
        code: str,
        *,
        retry_worked: bool = False,
        now: float | None = None,
    ) -> Lesson | None:
        """Note one failure (or one retry that worked) against `app`.

        Returns the stored lesson, or None when there is nothing worth keeping: no app
        to attach it to, no error code, or a file that cannot be written. A lesson that
        cannot be saved is not a reason to fail the task that produced it.
        """
        try:
            name = _check_app(app)
        except AppNotesError:
            return None
        verb, code = _verb(verb), str(code or "").strip().lower()[:MAX_VERB]
        if not code:
            return None
        at = float(self.clock() if now is None else now)
        key = app_key(name)
        lessons = self._read()
        kept: list[Lesson] = []
        updated: Lesson | None = None
        for lesson in lessons:
            if app_key(lesson.app) == key and lesson.code == code and _verb(lesson.verb) == verb:
                updated = Lesson(
                    app=lesson.app,
                    verb=lesson.verb,
                    code=lesson.code,
                    # A retry that worked is better evidence than the table's guess, and
                    # it replaces it: the table says what should help, this says what did.
                    fix=fix_for(code, retry_worked=True) if retry_worked else lesson.fix,
                    count=lesson.count + 1,
                    first=lesson.first,
                    last=at,
                )
                kept.append(updated)
            else:
                kept.append(lesson)
        if updated is None:
            updated = Lesson(app=name, verb=verb, code=code, fix=fix_for(code, retry_worked=retry_worked), count=1, first=at, last=at)
            kept.append(updated)
        kept = _capped(kept)
        try:
            self._write(kept)
        except OSError:
            return None
        return updated

    def forget(self, app: str | None = None) -> int:
        """Drop one app's lessons (or all of them). Returns how many were dropped."""
        lessons = self._read()
        if not app:
            self._write([])
            return len(lessons)
        kept = [lesson for lesson in lessons if not same_app(lesson.app, app)]
        dropped = len(lessons) - len(kept)
        if dropped:
            self._write(kept)
        return dropped


# Separators a window title puts between its own words and the app's name
# ("Untitled - Notepad", "Inbox - Chrome"). Not every non-letter: "Notepad++" is a
# different program, and a lesson learned in Notepad must not be read there.
_TITLE_SEPARATORS = " -:|/\u2013\u2014"


def same_app(stored: str, named: str) -> bool:
    """Whether `named` is the app a lesson was stored under.

    A lesson is filed under the name the client reported for the app ("Notepad"); the
    engine's own path names the window ("Untitled - Notepad"). So an exact match, or the
    stored name at one end of the named one behind a title separator, counts. Anything
    else does not: a fuzzy match here would read a lesson from one app in another.
    """
    key, name = app_key(stored), app_key(named)
    if not key or not name:
        return False
    if key == name:
        return True
    for separator in _TITLE_SEPARATORS:
        if name.endswith(separator + key) or name.startswith(key + separator):
            return True
    return False


def _capped(lessons: list[Lesson]) -> list[Lesson]:
    """The same lessons cut to the caps: at most MAX_PER_APP per app and MAX_APPS apps,
    each app keeping its most-seen. A file can be edited by hand, so the caps are
    applied on the way in as well as on the way out."""
    per_app: dict[str, list[Lesson]] = {}
    for lesson in lessons:
        per_app.setdefault(app_key(lesson.app), []).append(lesson)
    ordered = sorted(per_app.values(), key=lambda rows: (-sum(r.count for r in rows), rows[0].app))
    out: list[Lesson] = []
    for rows in ordered[:MAX_APPS]:
        rows = sorted(rows, key=lambda item: (-item.count, -item.last))
        out.extend(rows[:MAX_PER_APP])
    return out


def code_from(detail: str) -> str:
    """The error code in a client's sentence, or `unclassified`.

    `repair.code_of` reads the first token, which is right for the engine's own errors
    ("element_disabled: ...") and wrong for a sentence ("the client said no" would be
    filed under "the"). So a token is a code here only when it is one this build knows
    or when it is written like one - snake_case. Everything else is unclassified, which
    is kept, with the one honest sentence that says so.
    """
    code = code_of(detail)
    if code in FIXES:
        return code
    if "_" in code and code.replace("_", "").isalnum() and len(code) <= MAX_VERB:
        return code
    return "unclassified"


def record_failure(lessons: Lessons | None, app: str | None, verb: str, detail: str, *, retry_worked: bool = False) -> Lesson | None:
    """Note one failed line from a client's own error text. The one entry point the
    loops call, so both engines learn the same way."""
    if lessons is None:
        return None
    return lessons.record(app, verb, code_from(detail), retry_worked=retry_worked)
