"""The control a line names, checked again before the line is used.

A line like `press #7` is written against a control list the app sent with a frame.
Between that read and the moment the line runs, three things can make the line wrong:
the person moved on and the list is about another window, the app rebuilt the control
so #7 is now something else, or the person answered a question in between and what
has focus is no longer what they were looking at. Each of those ends with input going
somewhere nobody chose, which is the worst thing this product can do.

So a control has an identity - what a person would use to point at it: its role, its
name, where it sits, whether it is greyed out, the dialog around it and the window it
is in - and every line that names one is checked against a fresh read of that
identity before it is sent. A yes to a question is bound to the identity it was asked
about: a bare yes does not name a control, and a yes whose control moved, was renamed,
was disabled, or lost focus while the person was answering is refused rather than
applied to whatever is there now.

Nothing here decides what to do about a refusal. It answers whether the line may run,
and says which fact made it wrong, in words a person can read.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .commands import element_name, element_role

# What a control is, as far as this module is concerned.
SAME_READ = "same-read"  # the newest list is the one the line was written from
UNCHANGED = "unchanged"
GONE = "gone"
MOVED = "moved"
RENAMED = "renamed"
DISABLED = "disabled"
OTHER_WINDOW = "other-window"
FOCUS_MOVED = "focus-moved"
NOT_NAMED = "not-named"


@dataclass(frozen=True)
class Control:
    """One control, identified the way a person would point at it."""

    number: int
    role: str
    name: str
    bounds: tuple[int, int, int, int]
    enabled: bool
    # The window it is in: the app, how many windows that app has open, and the
    # dialog or named ancestor around the control. A dialog that closed is a
    # different window even when the app did not change.
    window: str

    def key(self) -> str:
        """The identity as one string, for an approval to carry."""
        x, y, w, h = self.bounds
        return f"#{self.number} {self.role} {self.name!r} @{x},{y},{w},{h} {self.window}"

    def describe(self) -> str:
        """`#7 button "Send"`, for a sentence a person reads."""
        named = f" {self.name!r}" if self.name else ""
        return f"#{self.number} {self.role}{named}"


@dataclass(frozen=True)
class Verdict:
    """Whether the line may run, and the fact that decided it."""

    ok: bool
    state: str
    sentence: str = ""


def _window_of(el: dict[str, Any], app: str | None, windows: Any) -> str:
    """The window context a control sits in, as text two reads can be compared on.

    `app` is the app the input goes to and `windows` is the client's window count for
    the frame; a dialog title or a named ancestor is part of it because a control in a
    dialog that has closed is not the same control, even at the same coordinates.
    """
    parts = [str(app or ""), f"windows={windows if windows is not None else '?'}"]
    for key in ("dialog", "ancestor"):
        value = el.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(f"{key}={value.strip()[:80]}")
    return "|".join(parts)


def read(el: dict[str, Any], number: int, *, app: str | None = None, windows: Any = None) -> Control:
    """The identity of one element from a list the app sent."""
    bounds = tuple(int(el.get(k, 0) or 0) for k in ("x", "y", "w", "h"))
    x, y, w, h = (int(bounds[0]), int(bounds[1]), int(bounds[2]), int(bounds[3]))
    return Control(
        number=int(number),
        role=element_role(el),
        name=element_name(el)[:80],
        bounds=(x, y, w, h),
        enabled=el.get("enabled") is not False,
        window=_window_of(el, app, windows),
    )


def reread(elements: Any, number: int, *, app: str | None = None, windows: Any = None) -> Control | None:
    """The control at `number` in a fresh list, or None when it is not there."""
    get = getattr(elements, "get", None)
    if get is None:
        return None
    el = get(number)
    return read(el, number, app=app, windows=windows) if isinstance(el, dict) else None


def compare(before: Control, after: Control | None) -> Verdict:
    """Whether `after` is still the control `before` described, and if not, why."""
    if after is None:
        return Verdict(False, GONE, f"{before.describe()} is not on screen any more")
    if after.window != before.window:
        return Verdict(
            False,
            OTHER_WINDOW,
            f"{before.describe()} is in a different window now, so I did not press it",
        )
    if after.role != before.role or after.name != before.name:
        return Verdict(
            False,
            RENAMED,
            f"the control at {before.describe()} is now {after.describe()}, so I did not press it",
        )
    if after.bounds != before.bounds:
        return Verdict(False, MOVED, f"{before.describe()} moved on screen, so I did not press it")
    if not after.enabled:
        return Verdict(False, DISABLED, f"{before.describe()} is greyed out now, so I did not press it")
    return Verdict(True, UNCHANGED)


def recheck(
    before: Control,
    elements: Any,
    *,
    table_id: str | None = None,
    app: str | None = None,
    windows: Any = None,
) -> Verdict:
    """Re-read the control from the newest list and compare it with `before`.

    A list that is the very list the line was written from has not been re-read at
    all, and saying so is the honest answer: nothing has arrived that could contradict
    the line, and inventing a second opinion out of the same read would be a check
    that cannot fail.
    """
    newest = getattr(elements, "table", None)
    if table_id is not None and newest is not None and newest == table_id:
        return Verdict(True, SAME_READ)
    return compare(before, reread(elements, before.number, app=app, windows=windows))


def focus_key(focus: Any) -> str:
    """What has focus, as text two readings can be compared on.

    `focus` is the client's `ax_focus` report: {role, title, context?}. A report that
    is missing or unreadable is not "no focus": it is "unknown", and an unknown
    reading cannot prove the focus did not move.
    """
    if not isinstance(focus, dict):
        return ""
    role = str(focus.get("role") or "").strip()
    if not role:
        return ""
    title = str(focus.get("title") or "").strip()
    context = str(focus.get("context") or "").strip()
    return f"{role}|{title[:80]}|{context[:80]}"


@dataclass(frozen=True)
class Approval:
    """A person's yes, and what it was about.

    `control` is the identity the question named. A question about "this control" that
    carries no identity is a yes to nothing in particular, and it cannot approve a
    line that names one: the person never saw which control it was.
    """

    control: Control | None
    focus: str = ""
    asked_at: float | None = None

    def covers(self, after: Control | None, focus_now: Any = None) -> Verdict:
        """Whether this yes still applies to the control that is there now."""
        if self.control is None:
            return Verdict(
                False,
                NOT_NAMED,
                "that was a yes to nothing in particular, and this line presses a named "
                "control, so I asked again instead of guessing which one",
            )
        verdict = compare(self.control, after)
        if not verdict.ok:
            return verdict
        now = focus_key(focus_now)
        if now != self.focus:
            return Verdict(
                False,
                FOCUS_MOVED,
                "what had focus changed while I was asking, so the yes was for something else and I did not press it",
            )
        return Verdict(True, UNCHANGED)
