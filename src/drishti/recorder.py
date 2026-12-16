"""Recording a task once, so it never has to be improvised again.

The recording is the cheap half of a skill: the user performs the job once, and
what gets written down is not a list of coordinates but a list of elements -
a DOM selector when a browser can name the element, a UIA role and name when a
native window can, and a point only when neither can, marked so a replay knows it
is fragile.

A click is resolved at the moment it happens, by asking the resolvers where that
point is. That is the whole trick: the recording captures meaning, not pixels.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .record import RecordError, Recording, Selector, Step
from .structure.elements import Element

Resolve = Callable[[int, int], "Element | None"]


def _as_int(value: object) -> int:
    """A whole number from an event log, whatever type it arrived as."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    return int(float(str(value)))


def selector_for(element: Element | None, point: tuple[int, int] | None = None) -> Selector:
    """The most durable way to name this element, and a point only as a last resort."""
    if element is None:
        if point is None:
            return Selector()
        return Selector(point=point)
    eid = element.eid or ""
    if eid.startswith("#") or eid.startswith(".") or " > " in eid or eid.startswith("["):
        return Selector(dom=eid)
    if element.role and element.name:
        return Selector(uia=f"role={element.role} name={element.name}")
    if eid:
        return Selector(dom=eid)
    if point is not None:
        return Selector(point=point)
    return Selector()


@dataclass
class Recorder:
    """Turns what the user does into steps that name elements."""

    name: str
    when: tuple[str, ...] = ()
    app: str = ""
    resolve: Resolve | None = None
    window_of: Callable[[], str] | None = None
    recording: Recording = field(init=False)
    notes: list[str] = field(default_factory=list)
    _last_target: Element | None = None

    def __post_init__(self) -> None:
        self.recording = Recording(name=self.name, when=self.when, app=self.app)

    # -- what the user does ------------------------------------------------

    def click(self, x: int, y: int) -> Step:
        element = self.resolve(x, y) if self.resolve is not None else None
        selector = selector_for(element, (x, y))
        note = "" if selector.stable else "recorded as a point: no element was found there"
        if not selector.stable:
            self.notes.append(f"click at {x},{y} could not be named; it will replay as a point")
        step = Step(kind="click", selector=selector, window=self._window(), note=note)
        self.recording.add(step)
        self._last_target = element
        return step

    def type_text(self, text: str) -> Step:
        """Typing right after clicking a field is recorded as one type step."""
        if not self.recording.steps:
            raise RecordError("nothing was clicked, so there is nowhere to type")
        last = self.recording.steps[-1]
        if last.kind == "click" and self._last_target is not None and "type" in self._last_target.supported():
            last.kind = "type"
            last.value = text
            last.note = "typed into the field that was clicked"
            return last
        selector = last.selector if last.kind in ("click", "type") else Selector()
        if not (selector.uia or selector.dom or selector.point):
            raise RecordError("the last step has no target to type into")
        step = Step(kind="type", selector=selector, value=text, window=self._window())
        self.recording.add(step)
        return step

    def key(self, keys: str, *, target: Selector | None = None) -> Step:
        selector = target or (self.recording.steps[-1].selector if self.recording.steps else Selector())
        step = Step(kind="key", selector=selector, value=keys, window=self._window())
        self.recording.add(step)
        return step

    def wait(self, milliseconds: int) -> Step:
        step = Step(kind="wait", value=str(int(milliseconds)), window=self._window())
        self.recording.add(step)
        return step

    def open(self, url: str) -> Step:
        step = Step(kind="open", value=url, window=self._window())
        self.recording.add(step)
        return step

    # -- output ------------------------------------------------------------

    def _window(self) -> str:
        return self.window_of() if self.window_of is not None else ""

    def finish(self) -> Recording:
        if not self.recording.steps:
            raise RecordError("nothing was recorded")
        return self.recording

    def save(self, folder: str | Path) -> Path:
        return self.finish().save(Path(folder))


def record_events(events: list[dict[str, object]], *, name: str, resolve: Resolve | None = None, when: tuple[str, ...] = (), app: str = "") -> Recorder:
    """Record from a captured event log, in the order it happened.

    Each event is `{"kind": "click", "x": .., "y": ..}` or `{"kind": "type",
    "text": ..}`, `{"kind": "key", "keys": ..}`, `{"kind": "wait", "ms": ..}`,
    `{"kind": "open", "url": ..}`. A Windows box writes this log from the input
    hook; a test writes it by hand, which is why the recorder is exercised
    without a desktop.
    """
    recorder = Recorder(name=name, when=when, app=app, resolve=resolve)
    for event in events:
        kind = str(event.get("kind") or "")
        if kind == "click":
            recorder.click(_as_int(event.get("x") or 0), _as_int(event.get("y") or 0))
        elif kind == "type":
            recorder.type_text(str(event.get("text") or ""))
        elif kind == "key":
            recorder.key(str(event.get("keys") or ""))
        elif kind == "wait":
            recorder.wait(_as_int(event.get("ms") or 0))
        elif kind == "open":
            recorder.open(str(event.get("url") or ""))
        else:
            raise RecordError(f"unknown event {kind!r}")
    return recorder


def resolver_from_elements(elements: list[Element]) -> Resolve:
    """Resolve a click point against a captured element tree.

    The smallest element whose box contains the point wins, because a button sits
    inside a pane and the button is what was clicked. This is how a recording made
    on one machine can be named on another: dump the tree, then resolve against it.
    """

    def resolve(x: int, y: int) -> Element | None:
        best: Element | None = None
        for element in elements:
            rect = element.rect
            if rect is None or rect.is_empty():
                continue
            if rect.x <= x <= rect.x + rect.width and rect.y <= y <= rect.y + rect.height:
                if best is None or best.rect is None or rect.width * rect.height < best.rect.width * best.rect.height:
                    best = element
        return best

    return resolve
