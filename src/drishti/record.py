"""Record a task once, replay it as fixed steps.

A recording is a list of steps. Each step names what it acts on by *selector* -
a UIA control name and role, a DOM selector, or (last resort) a point - plus the
value typed. A skill with a recording runs deterministically; the model is asked
only when a value is missing or the screen does not match what was recorded.

The recording lives beside the skill as `replay.json`, so `SKILL.md` stays
readable and the machine steps stay exact.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

KINDS = ("click", "type", "key", "scroll", "wait", "open")


class RecordError(ValueError):
    """A recording that cannot be replayed, with the reason named."""


@dataclass
class Selector:
    """How to find the target again. One of these is set."""

    uia: str = ""      # "role=button name=Save"
    dom: str = ""      # "#save" or "button[aria-label=Save]"
    point: tuple[int, int] | None = None

    @property
    def stable(self) -> bool:
        """A point is the only selector that breaks when the window moves."""
        return bool(self.uia or self.dom)

    def describe(self) -> str:
        if self.uia:
            return f"uia:{self.uia}"
        if self.dom:
            return f"dom:{self.dom}"
        if self.point:
            return f"point:{self.point[0]},{self.point[1]}"
        return "none"

    def as_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {}
        if self.uia:
            data["uia"] = self.uia
        if self.dom:
            data["dom"] = self.dom
        if self.point:
            data["point"] = list(self.point)
        return data

    @classmethod
    def parse(cls, data: dict[str, Any]) -> "Selector":
        point = data.get("point")
        return cls(
            uia=str(data.get("uia") or ""),
            dom=str(data.get("dom") or ""),
            point=(int(point[0]), int(point[1])) if isinstance(point, (list, tuple)) and len(point) == 2 else None,
        )


@dataclass
class Step:
    kind: str
    selector: Selector = field(default_factory=Selector)
    value: str = ""
    window: str = ""
    note: str = ""

    def validate(self) -> None:
        if self.kind not in KINDS:
            raise RecordError(f"unknown step kind {self.kind!r}")
        # A key goes to whatever has focus, so it is the one step that does not
        # have to name an element.
        if self.kind in ("click", "type") and not (self.selector.uia or self.selector.dom or self.selector.point):
            raise RecordError(f"{self.kind} step has no selector")

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "selector": self.selector.as_dict(),
            "value": self.value,
            "window": self.window,
            "note": self.note,
        }

    @classmethod
    def parse(cls, data: dict[str, Any]) -> "Step":
        step = cls(
            kind=str(data.get("kind", "")),
            selector=Selector.parse(data.get("selector") or {}),
            value=str(data.get("value", "")),
            window=str(data.get("window", "")),
            note=str(data.get("note", "")),
        )
        step.validate()
        return step


@dataclass
class Recording:
    name: str
    when: tuple[str, ...] = ()
    steps: list[Step] = field(default_factory=list)
    app: str = ""

    def add(self, step: Step) -> None:
        step.validate()
        self.steps.append(step)

    @property
    def uses_points(self) -> bool:
        """True when replay depends on the window staying where it was."""
        return any(step.kind == "click" and not step.selector.stable for step in self.steps)

    def to_json(self) -> str:
        return json.dumps(
            {"name": self.name, "when": list(self.when), "app": self.app,
             "steps": [step.as_dict() for step in self.steps]},
            indent=2,
        )

    @classmethod
    def from_json(cls, text: str) -> "Recording":
        data = json.loads(text)
        steps = [Step.parse(item) for item in data.get("steps", [])]
        return cls(name=str(data.get("name", "")), when=tuple(data.get("when", [])), steps=steps, app=str(data.get("app", "")))

    def save(self, folder: Path) -> Path:
        """Write replay.json into an existing skill folder."""
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "replay.json"
        path.write_text(self.to_json(), encoding="utf-8")
        return path

    @staticmethod
    def load(folder: Path) -> "Recording | None":
        path = folder / "replay.json"
        if not path.is_file():
            return None
        return Recording.from_json(path.read_text(encoding="utf-8"))


@dataclass
class ReplayResult:
    ok: bool
    done: list[str] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)
    failed_at: int = -1
    reason: str = ""


def replay(
    recording: Recording,
    resolve: Callable[[Selector, str], bool],
    execute: Callable[[Step, str], None],
    ask: Callable[[str], str] | None = None,
) -> ReplayResult:
    """Run the recorded steps in order.

    `resolve(selector, value)` says whether the target is on screen; `execute`
    performs the step. When a value is missing, or the target cannot be found,
    `ask` is consulted once - that is the only place a model is needed.
    """
    result = ReplayResult(ok=True)
    for index, step in enumerate(recording.steps):
        value = step.value
        if step.kind in ("type",) and not value:
            if ask is None:
                result.ok, result.failed_at, result.reason = False, index, "no value recorded and nothing to ask"
                return result
            value = ask(f"what should be typed into {step.selector.describe()}?")
            result.asked.append(value)
        if step.kind in ("click", "type", "key") and not resolve(step.selector, value):
            if ask is None:
                result.ok, result.failed_at, result.reason = False, index, f"could not find {step.selector.describe()}"
                return result
            answer = ask(f"I cannot find {step.selector.describe()}. Where is it?")
            result.asked.append(answer)
            if not resolve(step.selector, answer):
                result.ok, result.failed_at, result.reason = False, index, f"still cannot find {step.selector.describe()}"
                return result
        try:
            execute(step, value)
        except Exception as exc:
            result.ok, result.failed_at, result.reason = False, index, f"{type(exc).__name__}: {exc}"
            return result
        result.done.append(f"{step.kind} {step.selector.describe()}")
    return result


def steps_from_events(events: Iterable[dict[str, Any]]) -> list[Step]:
    """Turn raw recorded events into steps, dropping what cannot be replayed."""
    out: list[Step] = []
    for event in events:
        kind = str(event.get("kind", ""))
        selector = Selector.parse(event.get("selector") or {})
        step = Step(kind=kind, selector=selector, value=str(event.get("value", "")), window=str(event.get("window", "")))
        try:
            step.validate()
        except RecordError:
            continue
        out.append(step)
    return out
