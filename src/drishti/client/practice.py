"""The practice canvas: the first thing a person can finish, before a key or a permission.

A first run has five things in the way - the hotkey, the model, the mode, the phone and
the first task - and the only one of them that shows the product doing anything is the
last. That is the wrong order to learn in, and it is the number that decides whether
anybody ever sees Drishti work at all: everything else is setup, and setup that comes
before the first success is setup people walk away from.

So this is a canvas inside our own page. Three controls, three sentences, and the three
things the real product does: hold the keys, say what you want, watch it press the
control you named - by name.

What makes it real rather than a demonstration:

* the name is resolved by `byname.find`, the same resolver the product clicks with, over
  a table of controls whose boxes were measured by the page that drew them;
* the line that carries it out is the protocol's own (`press #N`, `type #N "text"`), read
  back through `lines.parse`, so a line this module invents cannot be one the client
  could not carry out;
* the press goes to the centre of the box the resolver chose, and the page reports which
  control was actually at that point. A wrong name presses the wrong control or nothing,
  and the task fails loudly instead of passing quietly;
* the change is read back and compared against what that control was asked to do, so a
  task is done because the canvas says so, not because a click was sent.

What it deliberately is not:

* it never moves the pointer and never posts input to the desktop. The press is the
  browser's own activation of the control at that coordinate, so nothing outside this
  page is touched and no permission is asked for. That is the whole reason the canvas is
  ours and not theirs: teaching "it clicks the button you named" by clicking a stranger's
  Notepad is how a first run leaves somebody's work half-finished;
* it needs no model, no key and no network. The sentences are read by the small grammar
  below, and the page says so where a person can read it. The real thing reads whatever
  you say because a model reads it, and this module does not pretend to be that model;
* it does not stand in for the first real task. It ends by naming the key, the exact
  command that sets it, and the two free ways to have one.

The number this produces is the one worth reporting: how long it took, from the install
to the first completed task. It is written to `practice.json` in the state folder, so it
can be read long after the window is gone, and it names what it was anchored to - the
installer's own timestamp when there is one, this profile's first launch otherwise.
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from drishti.structure.elements import Element, Rect

from . import firstrun
from .byname import find
from .dispatch import element_centre
from .lines import parse

# The keys, spelled the way the page reads them out of a keydown event.
CHORD = ("Control", "Alt", "Space")
# A chord held for less than this is a bounce or a slip, not the gesture. The real hotkey
# is a hold, and a first run that counted a stray Ctrl+Alt+Space as the lesson learned
# would be teaching the wrong thing.
MIN_HOLD_MS = 150

# The canvas, as our own page draws it. Titles are what the person says and what the
# resolver matches on; roles are the vocabulary the Windows reader uses, so a name
# resolves here the way it resolves on a desktop.
CONTROLS: tuple[tuple[str, str, str], ...] = (
    ("practice-note", "edit", "Practice note"),
    ("practice-done", "checkbox", "Practice done"),
    ("practice-finish", "button", "Finish practice"),
)
TITLES = {control[0]: control[2] for control in CONTROLS}

# A press on this control, and nothing else, is what ends the practice. Named here so the
# state machine and the page cannot disagree about which button finishes it.
FINISH = "practice-finish"
DONE_BOX = "practice-done"
NOTE = "practice-note"


@dataclass(frozen=True)
class Task:
    """One lesson, one sentence, one control, and what the canvas must say afterwards."""

    key: str
    control: str
    kind: str  # "press" or "type"
    sentence: str
    text: str = ""


TASKS: tuple[Task, ...] = (
    Task("tick", DONE_BOX, "press", "tick practice done"),
    Task("type", NOTE, "type", "type hello into the practice note", "hello"),
    Task("finish", FINISH, "press", "press finish practice"),
)

SENTENCES: tuple[str, ...] = tuple(task.sentence for task in TASKS)


class Unreadable(ValueError):
    """A sentence the canvas cannot read, with the sentences it can.

    A refusal is the lesson: on the real thing a model reads any phrasing, and here a
    grammar reads three. Saying which three is the difference between a practice that
    taught something and a box that did nothing.
    """

    def __init__(self, words: str, known: Sequence[str] = SENTENCES) -> None:
        super().__init__(words)
        self.words = words
        self.known = tuple(known)


@dataclass(frozen=True)
class Request:
    """What a sentence asked for, before any control has been looked at."""

    kind: str  # "press" | "type"
    name: str
    text: str = ""


def _plain(text: str) -> str:
    """A sentence reduced to words: no punctuation, no case, no extra spaces."""
    kept = "".join(char if char.isalnum() else " " for char in text)
    return " ".join(kept.casefold().split())


# Words a person puts in front of a request. They carry no meaning for the canvas, and
# refusing "please tick practice done" would be a grammar showing off rather than a person
# being helped.
_POLITE = ("please", "kindly", "drishti", "hey", "ok", "okay", "now", "can", "you", "could", "would")
_PRESS = ("press", "click", "tap")
_TYPE = ("type", "write", "put", "enter", "fill")
_TICK = ("tick", "check", "mark", "select", "toggle")
# "tick the box that says practice done" and "tick practice done" are the same request.
_FILLER = ("the", "box", "that", "says", "labelled", "labeled", "called", "named", "in", "into", "field", "text")


def _strip_polite(words: str) -> str:
    parts = words.split()
    while parts and parts[0] in _POLITE:
        parts.pop(0)
    return " ".join(parts)


def _bare(name: str) -> str:
    """The name without the words people wrap around a name."""
    return " ".join(part for part in name.split() if part not in _FILLER)


def read(text: str) -> Request:
    """Read one sentence into a request, or refuse it with the sentences that work.

    The grammar is deliberately small and deliberately visible: the page shows the three
    sentences above the box. A grammar that guessed would teach a person that this canvas
    understands them, and then the real thing - which understands them because a model
    reads it - would be indistinguishable from this.
    """
    words = _strip_polite(_plain(text))
    if not words:
        raise Unreadable("say what it should do first")
    head, _, rest = words.partition(" ")
    rest = rest.strip()
    if head in _TYPE:
        # "type hello into the practice note": the words are what comes before the
        # preposition and the name is what comes after it.
        padded = f" {rest} "
        for joiner in (" into ", " in ", " to ", " on "):
            if joiner in padded:
                left, _, right = padded.partition(joiner)
                if left.strip() and right.strip():
                    return Request("type", _bare(right.strip()), left.strip())
        raise Unreadable(f"{text.strip()!r} does not say where the words go, as in {SENTENCES[1]!r}")
    if head in _PRESS or head in _TICK:
        if not rest:
            raise Unreadable(f"{text.strip()!r} does not name a control, as in {SENTENCES[0]!r}")
        return Request("press", _bare(rest))
    raise Unreadable(f"{head!r} is not a word this canvas knows, and it knows three sentences")


def _table(controls: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The page's boxes, kept to the three this canvas draws and to those with a size.

    A control this canvas did not draw is not part of the canvas, and a control with no
    box is not a control anybody can point at - `ax.py` drops the same two, for the same
    reason: a name that resolves to a control nobody can point at would click nothing.
    """
    known = {control[0] for control in CONTROLS}
    out: list[dict[str, Any]] = []
    for control in controls:
        identifier = str(control.get("id", ""))
        if identifier not in known:
            continue
        try:
            box = {key: int(control[key]) for key in ("x", "y", "w", "h")}
        except (KeyError, TypeError, ValueError):
            continue
        if box["w"] <= 0 or box["h"] <= 0:
            continue
        out.append(
            {
                "id": identifier,
                "role": str(control.get("role", "")),
                "title": str(control.get("title", "")),
                **box,
                "value": str(control.get("value", "")),
                "checked": bool(control.get("checked", False)),
                "finished": bool(control.get("finished", False)),
                "disabled": bool(control.get("disabled", False)),
            }
        )
    return out


def _elements(canvas: Sequence[Mapping[str, Any]]) -> list[Element]:
    """The page's own table, as the element vocabulary the resolver reads."""
    return [
        Element(
            eid=str(control["id"]),
            role=str(control["role"]),
            name=str(control["title"]),
            rect=Rect(int(control["x"]), int(control["y"]), int(control["w"]), int(control["h"])),
            enabled=not bool(control["disabled"]),
        )
        for control in canvas
    ]


def _when(stamp: float) -> str:
    """A timestamp a person can read and a machine can sort."""
    return datetime.fromtimestamp(stamp).astimezone().isoformat(timespec="seconds")


def _seconds(a: float, b: float) -> float:
    """Elapsed seconds, never negative, rounded to a tenth.

    A clock that stepped backwards mid-practice would otherwise report a negative time,
    and a negative time in a report reads as a bug in the report rather than as a clock
    that moved.
    """
    return round(max(0.0, b - a), 1)


def state_dir() -> Path:
    return firstrun.state_dir()


def install_anchor(now: float) -> tuple[float, str]:
    """When this install happened, and which file said so.

    Three answers, in the order of how much they are worth. The installer writes
    `installed-at` with the machine's own clock at the moment it finished, which is the
    anchor the reported number is really about. A profile with no installer file - a zip,
    a checkout, a runner - is anchored to its first launch, the earliest moment this
    profile can have been used. With neither, the anchor is now and the record says so
    rather than inventing an install that never happened.

    The installer writes local wall-clock time, so a clock that jumped across a daylight
    saving change between install and practice would skew the number by the size of the
    jump. The record carries the offset it measured, so a reader can see which clock the
    two ends were read on.
    """
    folder = state_dir()
    for name, source in (("installed-at", "installer"), ("first-seen", "first-launch")):
        try:
            text = (folder / name).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if not text:
            continue
        try:
            stamp = datetime.fromisoformat(text)
        except ValueError:
            continue
        return (stamp.timestamp(), source)
    return (now, "process-start")


def note_first_seen(now: float) -> Path:
    """Write the first-launch marker once, and never overwrite the one that is there.

    This is the anchor a profile without an installer falls back to, so it has to be the
    first launch and not the latest one: rewriting it would make every run look like the
    first and every measured time look like zero.
    """
    path = state_dir() / "first-seen"
    if path.exists():
        return path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromtimestamp(now).astimezone().isoformat(timespec="seconds")
        path.write_text(stamp + "\n", encoding="utf-8")
    except OSError:
        pass
    return path


@dataclass
class Carried:
    """One task carried out, with the evidence that it was."""

    key: str
    sentence: str
    line: str
    control: str
    name: str
    role: str
    index: int
    centre: tuple[int, int]
    hit: str
    asked_at: float
    carried_at: float
    saw: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "task": self.key,
            "sentence": self.sentence,
            "line": self.line,
            "control": self.control,
            "name": self.name,
            "role": self.role,
            "index": self.index,
            "centre": list(self.centre),
            "hit": self.hit,
            "verified": True,
            "seconds": _seconds(self.asked_at, self.carried_at),
            "saw": dict(self.saw),
        }


class Practice:
    """The canvas's state: which lesson is next, what was asked, and what happened.

    One object per run, held by the setup server and read by the page. Everything a person
    can see on the page is a reading from here, and nothing here is advanced by the page
    saying it did something: a task is done when the canvas reports the change that
    control was asked for.
    """

    def __init__(
        self,
        *,
        folder: Path | None = None,
        clock: Callable[[], float] = time.time,
        tasks: Sequence[Task] = TASKS,
    ) -> None:
        self._clock = clock
        self._folder = folder
        self._tasks = tuple(tasks)
        self._lock = threading.RLock()
        self._started_at = clock()
        # The first-launch marker is written before the anchor is read, so a profile that
        # has never been used before is anchored to this launch rather than reported as a
        # process that started with no install behind it at all.
        note_first_seen(self._started_at)
        self._install_at, self._install_source = install_anchor(self._started_at)
        self._canvas: list[dict[str, Any]] = []
        self._canvas_rect: dict[str, int] | None = None
        self._chord: dict[str, Any] | None = None
        self._held: dict[str, Any] | None = None
        self._carried: list[Carried] = []
        self._attempts = 0
        self._misses = 0
        self._refusal = ""
        self._completed_at: float | None = None
        self._pending: dict[str, Any] | None = None

    # -- readings -----------------------------------------------------------

    @property
    def done(self) -> bool:
        with self._lock:
            return self._completed_at is not None

    @property
    def current(self) -> Task | None:
        with self._lock:
            return self._current()

    def _current(self) -> Task | None:
        done = {item.key for item in self._carried}
        for task in self._tasks:
            if task.key not in done:
                return task
        return None

    def _phase(self) -> str:
        if self._completed_at is not None:
            return "done"
        if self._chord is None:
            return "hold"
        return "say"

    def state(self) -> dict[str, Any]:
        """Everything the page draws, read from here and nowhere else."""
        with self._lock:
            current = self._current()
            return {
                "phase": self._phase(),
                "chord": {key: self._chord[key] for key in ("keys", "held_ms", "at")} if self._chord else None,
                "held": dict(self._held) if self._held is not None else None,
                "current": current.key if current is not None else None,
                "current_sentence": current.sentence if current is not None else "",
                "tasks": [
                    {
                        "key": task.key,
                        "sentence": task.sentence,
                        "control": task.control,
                        "kind": task.kind,
                        "done": any(item.key == task.key for item in self._carried),
                    }
                    for task in self._tasks
                ],
                "sentences": list(SENTENCES),
                "canvas": [dict(control) for control in self._canvas],
                "attempts": self._attempts,
                "misses": self._misses,
                "refusal": self._refusal,
                "done": self._completed_at is not None,
                "record": self.record() if self._completed_at is not None else None,
            }

    def record(self) -> dict[str, Any]:
        """The number, and everything needed to judge it.

        Written to disk when the practice completes and returned here whether it did or
        not: a run that never finished still has a start time and a reason, and a record
        that exists only on success cannot say why the other runs failed.
        """
        with self._lock:
            completed = self._completed_at
            first = self._carried[0] if self._carried else None
            now = self._clock()
            offset = datetime.fromtimestamp(now).astimezone().utcoffset()
            return {
                "version": 1,
                "install_at": _when(self._install_at),
                "install_source": self._install_source,
                "started_at": _when(self._started_at),
                "chord_at": self._chord["at"] if self._chord is not None else None,
                "completed_at": _when(completed) if completed is not None else None,
                "done": completed is not None,
                "seconds_install_to_first_task": _seconds(self._install_at, first.carried_at) if first else None,
                "seconds_hold_to_first_task": _seconds(self._chord["stamp"], first.carried_at)
                if (self._chord is not None and first is not None)
                else None,
                "seconds_in_practice": _seconds(self._started_at, completed if completed is not None else now),
                "attempts": self._attempts,
                "misses": self._misses,
                "refusal": self._refusal,
                "tasks": [item.as_dict() for item in self._carried],
                "needed": {"model": "none", "network": "none", "permissions": "none"},
                "clock": "local wall clock",
                "utc_offset_minutes": int(offset.total_seconds() // 60) if offset is not None else 0,
            }

    # -- the page's reports -------------------------------------------------

    def draw(self, controls: Sequence[Mapping[str, Any]], canvas: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """The page's own table: three boxes, measured by the page that drew them."""
        with self._lock:
            self._canvas = _table(controls)
            if canvas is not None:
                try:
                    self._canvas_rect = {key: int(canvas[key]) for key in ("x", "y", "w", "h")}
                except (KeyError, TypeError, ValueError):
                    self._canvas_rect = None
            return self.state()

    def hold(self, keys: Sequence[str], held_ms: float) -> dict[str, Any]:
        """The chord, held. Real keys in our own window: no hook, no registration.

        The product's hotkey is global - it has to be, or it would only work in a window
        the person is already looking at. Registering it here would take those three keys
        away from every other program for as long as the page is open, which is a system
        change on a first run; so the practice page reads the chord in its own window and
        says so where a person can read it.
        """
        pressed = {str(key) for key in keys}
        with self._lock:
            entry: dict[str, Any] = {"keys": sorted(pressed), "held_ms": int(held_ms), "at": _when(self._clock())}
            if not set(CHORD) <= pressed:
                self._held = entry
                return self.state()
            if held_ms < MIN_HOLD_MS:
                # Held and let go too fast: said out loud, because a chord that did not
                # register and a page that did not hear it look the same to a person.
                self._held = {**entry, "too_short": True}
                return self.state()
            self._held = entry
            if self._chord is None:
                self._chord = {**entry, "keys": list(CHORD), "stamp": self._clock()}
            return self.state()

    def say(self, text: str) -> dict[str, Any]:
        """Read one sentence and answer with the line that would carry it out.

        The answer is the plan, not the effect: the page carries the line out and reports
        back, so the press happens after this returns and its result is a separate,
        checkable fact. That is the shape of the real session, where the brain plans and
        the client carries.
        """
        with self._lock:
            if self._chord is None:
                self._refusal = "hold the three keys first"
                return {"ok": False, "error": self._refusal, "state": self.state()}
            current = self._current()
            if current is None:
                return {"ok": False, "error": "there is nothing left to do on the canvas", "state": self.state()}
            self._attempts += 1
            try:
                request = read(text)
            except Unreadable as refusal:
                self._misses += 1
                self._refusal = str(refusal)
                return {"ok": False, "error": self._refusal, "known": list(refusal.known), "state": self.state()}
            plan = self._plan(request, current)
            if "error" in plan:
                self._misses += 1
                self._refusal = str(plan["error"])
                return {"ok": False, **plan, "state": self.state()}
            self._refusal = ""
            self._pending = {**plan, "asked_stamp": self._clock()}
            return {"ok": True, **plan, "state": self.state()}

    def _plan(self, request: Request, current: Task) -> dict[str, Any]:
        """Turn a request into the protocol line, or say why it cannot be one."""
        if not self._canvas:
            return {"error": "the canvas has not been drawn yet, so there is nothing to name"}
        found = find(_elements(self._canvas), request.name)
        element = found.element
        if element is None or element.rect is None:
            return {
                "error": f"no control on the canvas is called {request.name!r}",
                "known": list(SENTENCES),
                "near": list(found.alternatives),
            }
        if element.eid != current.control:
            return {
                "error": f"that names {element.label()!r}, and the next one is {TITLES[current.control]!r}: {current.sentence!r}",
                "known": list(SENTENCES),
            }
        if request.kind == "type" and current.kind != "type":
            return {"error": f"{element.label()!r} takes a press, not words: {current.sentence!r}"}
        if request.kind == "press" and current.kind == "type":
            return {"error": f"{element.label()!r} takes words, not a press: {current.sentence!r}"}
        control = next((item for item in self._canvas if item["id"] == element.eid), None)
        if control is None:
            return {"error": f"{element.label()!r} is not in the table the page drew"}
        centre = element_centre({"x": control["x"], "y": control["y"], "w": control["w"], "h": control["h"]})
        if centre is None:
            return {"error": f"{element.label()!r} has no box on the page, so there is nowhere to press"}
        if not self._inside(centre):
            return {"error": f"the centre of {element.label()!r} is off the canvas, so nothing would be pressed"}
        line = f"type #{found.index} {json.dumps(current.text)}" if current.kind == "type" else f"press #{found.index}"
        try:
            # The line is read back through the client's own reader: practice speaks the
            # protocol or it does not speak, and a line a real session would refuse is
            # refused here too.
            parsed = parse(line)
        except ValueError as bad:  # BadLine is a ValueError; the line is built above, so this is a bug
            return {"error": f"the line this would send is not one the client can read ({bad})"}
        return {
            "line": parsed.text,
            "verb": parsed.verb,
            "n": found.index,
            "control": element.eid,
            "name": element.label(),
            "role": element.role,
            "centre": [centre[0], centre[1]],
            "kind": current.kind,
            "text": current.text if current.kind == "type" else "",
            "task": current.key,
            # What the control says now. A task is done when this changes, so a control
            # that was already ticked before the sentence cannot be counted as the press
            # having ticked it.
            "before": {key: control[key] for key in ("value", "checked", "finished")},
        }

    def _inside(self, centre: tuple[int, int]) -> bool:
        """Whether a point is on the canvas we drew, with no rect to check meaning yes.

        A page that has not reported its own rect yet cannot be checked, and refusing
        every press until it does would make the first sentence fail for a reason that is
        not the person's. The controls are already bounded to the three this canvas draws.
        """
        rect = self._canvas_rect
        if rect is None:
            return True
        x, y = centre
        return rect["x"] <= x <= rect["x"] + rect["w"] and rect["y"] <= y <= rect["y"] + rect["h"]

    def carried(self, report: Mapping[str, Any]) -> dict[str, Any]:
        """What the page says happened when it carried the line out, judged here.

        The page reports the control that was actually at the point the resolver chose,
        and the canvas re-read afterwards. A task is done only when the control at that
        point is the one the name resolved to and the canvas shows the change that control
        was asked to make. Anything else is a miss, said out loud, with what the page saw.
        """
        with self._lock:
            current = self._current()
            if current is None:
                return {"ok": False, "error": "there is nothing left to do on the canvas", "state": self.state()}
            plan = self._pending
            if plan is None or plan.get("task") != current.key:
                return {"ok": False, "error": "nothing was asked for yet", "state": self.state()}
            controls = report.get("controls")
            if isinstance(controls, Sequence) and not isinstance(controls, (str, bytes)):
                self._canvas = _table([item for item in controls if isinstance(item, Mapping)])
            saw = {control["id"]: control for control in self._canvas}
            centre = plan["centre"]
            hit = str(report.get("hit", ""))
            if hit != plan["control"]:
                named = TITLES.get(hit, hit or "nothing")
                self._misses += 1
                self._refusal = f"the point ({centre[0]},{centre[1]}) was over {named!r}, not {plan['name']!r}"
                return {"ok": False, "error": self._refusal, "state": self.state()}
            problem = self._unmet(current, saw.get(str(plan["control"])), plan["before"])
            if problem:
                self._misses += 1
                self._refusal = problem
                return {"ok": False, "error": problem, "state": self.state()}
            item = Carried(
                key=current.key,
                sentence=current.sentence,
                line=str(plan["line"]),
                control=str(plan["control"]),
                name=str(plan["name"]),
                role=str(plan["role"]),
                index=int(plan["n"]),
                centre=(int(centre[0]), int(centre[1])),
                hit=hit,
                asked_at=float(plan["asked_stamp"]),
                carried_at=self._clock(),
                saw={key: saw[plan["control"]][key] for key in ("value", "checked", "finished")},
            )
            self._carried = [old for old in self._carried if old.key != current.key] + [item]
            self._pending = None
            self._refusal = ""
            if self._current() is None:
                self._completed_at = self._clock()
                self._write()
            return {"ok": True, "carried": item.as_dict(), "state": self.state()}

    def _unmet(self, task: Task, control: Mapping[str, Any] | None, before: Mapping[str, Any]) -> str:
        """Why the canvas does not show this task done, or "" when it does.

        Two things are asked of the canvas: the state the control was asked to reach, and
        that it was not already there. The second is what makes this a change check rather
        than a reading: a box somebody ticked by hand before saying the sentence would
        otherwise pass as the press having ticked it.
        """
        if control is None:
            return f"the canvas did not report {task.control!r} after the press"
        if task.kind == "type":
            if str(control.get("value", "")) != task.text:
                return f"the note says {control.get('value')!r}, not {task.text!r}"
            if str(before.get("value", "")) == task.text:
                return f"the note already said {task.text!r}, so the press proved nothing"
            return ""
        if task.control == DONE_BOX:
            if not control.get("checked"):
                return "the box is still unticked, so the press did not reach it"
            if before.get("checked"):
                return "the box was already ticked before the sentence, so the press proved nothing"
            return ""
        if task.control == FINISH:
            # The button's own handler is what ends the practice, and the canvas reports
            # it the way it reports the box. Without this the last task would be done
            # because a click was sent, which is the sentence this module exists not to
            # write.
            if not control.get("finished"):
                return "the button did not report that it ran, so the press did not reach it"
            if before.get("finished"):
                return "the button had already been pressed, so this press proved nothing"
            return ""
        return f"the canvas has no check for {task.control!r}"

    def reset(self) -> dict[str, Any]:
        """Start over, and keep the clock: a retry is part of the measured time."""
        with self._lock:
            self._canvas = []
            self._canvas_rect = None
            self._chord = None
            self._held = None
            self._carried = []
            self._attempts = 0
            self._misses = 0
            self._refusal = ""
            self._completed_at = None
            self._pending = None
            return self.state()

    def _write(self) -> None:
        """Put the record on disk, atomically, where a later reader can find it."""
        folder = self._folder or state_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / "practice.json"
            temporary = target.with_name(target.name + ".new")
            temporary.write_text(json.dumps(self.record(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(temporary, target)
        except OSError:
            # A profile that cannot be written is not a practice that failed: the page
            # still has the number, and the next run writes its own.
            pass


def timeline(record: Mapping[str, Any]) -> Iterable[str]:
    """The record as the few lines worth reading, for a terminal or a CI log."""
    yield f"install: {record.get('install_at')} ({record.get('install_source')})"
    yield f"hold: {record.get('chord_at')}"
    tasks = record.get("tasks")
    for task in tasks if isinstance(tasks, Sequence) else ():
        if isinstance(task, Mapping):
            yield (
                f"{task.get('task')}: {task.get('line')} landed on {task.get('hit')} "
                f"in {task.get('seconds')}s, verified={task.get('verified')}"
            )
    yield f"completed: {record.get('completed_at')} (done={record.get('done')})"
    yield f"install to first task: {record.get('seconds_install_to_first_task')}s"
    yield f"in practice: {record.get('seconds_in_practice')}s"
