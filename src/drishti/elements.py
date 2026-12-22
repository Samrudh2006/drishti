"""Accessibility element tables from the client (`ax.elements`, PROTOCOL.md).

The client reads the target app's accessibility tree into a numbered table
(id, role, name, value, enabled, rect in the frame's pixels) and pushes it
when it changes. The planner gets it next to the screenshot and may act on an
element by id (`press #12`, `type #7 "Jev"`, `focus #3`) instead of guessing
pixels. The client re-reads the element before acting and refuses with
`stale_target` when its role, name or frame changed since the table.

Privacy: tables are accepted only from a client that limits capture and input
to one target app; the client reads only that app's process. Elements whose
centre is outside the frame are dropped here as well, so nothing the
screenshot does not show reaches a model through the table.
"""

from __future__ import annotations

import asyncio
import time
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, cast

from drishti.engine.commands import element_name, element_role, quote
from drishti.engine.protected import credential_control
from drishti.engine.provenance import Source

MAX_ELEMENTS = 150  # what the prompt may carry; the client sends at most this many
MAX_WIRE_ELEMENTS = 300  # a table longer than this is refused outright
MAX_TEXT = 200
PROMPT_VALUE_CHARS = 60
# How old a table may be and still be used to check an element line against. The
# same three seconds the reader's cache uses (structure/uia_watch.MAX_AGE_S), said
# again here because this is where a line is refused: a table older than this is
# re-read before the line goes out, and a line that cannot be re-read is not sent.
STALE_AFTER_S = 3.0

# Why there is no table, when the reason is more than "nothing has arrived yet". The
# planner is shown these in words, because an empty table with no sentence reads as
# "this screen has no controls on it" - which is a claim about a screen we never read.
NO_TABLE_REMOTE = (
    "The element table is unavailable: this brain is not on the client's machine, so it cannot "
    "read that screen's controls itself, and the client has sent no table. Act by coordinates."
)


# Why the table is empty when a reader DID run: the walk found no controls in the window
# in front. That is a claim about a screen nobody could read, not a screen with nothing on
# it, and it must never be handed to a model or to a person as "there is nothing here".
# `elements: 0` with no sentence is the worst shape this failure has: it looks like the
# model being stupid three layers away, when the walk never saw the window at all.
EMPTY_TREE_NOTE = (
    "The element table is empty: the accessibility walk ran and found no controls in the window "
    "in front. That is not a window with nothing on it - it means the walk could not read it, so "
    "anything said about this window's controls is a guess. Act by coordinates, or say that the "
    "window cannot be read."
)


def helper_timeout_note(seconds: float) -> str:
    """Why the table is empty when the walk did not answer in time.

    A read that expires is not a window with nothing in it, and it must not read as an
    absence either: `elements: 0` at four tenths of a second and a walk that ran out of
    time look identical from outside, and only one of them means the screen was read.
    """
    return (
        f"The element table is empty: the element helper did not answer within {seconds:.2f} s. "
        "That is not a window with nothing on it - the screen was never read - so anything said "
        "about this window's controls is a guess. Act by coordinates, or say that the window "
        "could not be read in time."
    )


def helper_died_note(died: object) -> str:
    """Why the table is empty when the process that reads the screen died."""
    return (
        f"The element table is empty: the process that reads this screen died ({died}). "
        "The window was not read, so anything said about its controls is a guess. Act by "
        "coordinates, or say that the screen could not be read."
    )


def helper_error_note(exc: BaseException) -> str:
    """Why the table is empty when the reader could not run at all."""
    return (
        f"The element table is empty: the element reader could not run ({type(exc).__name__}: {exc}). "
        "The window was not read, so anything said about its controls is a guess. Act by "
        "coordinates, or say that the screen could not be read."
    )


def no_reader_note(platform: str) -> str:
    """Why there is no table on a desktop this build has no reader for."""
    return (
        f"The element table is unavailable: there is no accessibility reader for {platform or 'this desktop'} "
        "in this build. Act by coordinates."
    )


# help: the AX help text (tooltip); ancestor: the nearest named ancestor of an
# element without a name of its own; dialog: the title and text of the dialog,
# sheet or alert around it. The safety gate reads all three.
TEXT_KEYS = ("title", "label", "placeholder", "id", "value", "help", "ancestor", "dialog", "subrole")
ACTIONABLE = {
    "AXButton",
    "AXCheckBox",
    "AXRadioButton",
    "AXMenuItem",
    "AXMenuButton",
    "AXPopUpButton",
    "AXLink",
    "AXDisclosureTriangle",
    "AXTab",
    "AXTextField",
    "AXTextArea",
    "AXSearchField",
    "AXComboBox",
    "AXCell",
    "AXRow",
    "AXSlider",
    "AXIncrementor",
    "AXColorWell",
}


def _printable_chars(text: str) -> Iterator[str]:
    for ch in text:
        if ch.isprintable():
            yield ch
        elif unicodedata.category(ch) != "Cf":
            yield " "


def _clean_text(v: Any) -> str | None:
    """One line of printable text, capped; None when empty or not a string.
    Format characters (zero-width space and joiners, soft hyphen, direction
    marks) are dropped rather than spaced, so "Se\u200bnd" reads as Send for
    the safety gate instead of "Se nd"."""
    if not isinstance(v, str):
        return None
    # Format characters are never printable. A printable label still needs
    # its spaces collapsed before applying the length cap.
    if not v.isprintable():
        v = "".join(_printable_chars(v))
    return " ".join(v.split())[:MAX_TEXT] or None


def _int(v: Any) -> int | None:
    return v if type(v) is int and -(2**31) <= v < 2**31 else None


@dataclass(frozen=True)
class ActionList:
    """The element list a line may be checked against, and how it was come by.

    Three answers, and the caller treats them differently on purpose:

    * `table` set, `reread` False - the newest list, young enough to act on. The
      line's own table may be that very list, and `recheck` says so instead of
      inventing a second opinion out of the same read.
    * `table` set, `reread` True - a list read just now, because the one the session
      held was past the bound. It is compared against in full: this is the read the
      bound exists to force.
    * `refusal` set - no list could be made safe to act on. The line is refused.
    """

    table: Any = None
    reread: bool = False
    refusal: str = ""
    # The read behind this answer did not happen: the window did not answer inside the
    # deadline, or the reader is inside its degraded window. A caller must not treat it
    # as "a table with nothing in it" - that is the confusion this state exists to end.
    unread: bool = False


@dataclass
class ElementTable:
    table: str  # the client's id for this table; element commands carry it back
    frame_seq: int
    width: int  # the frame size the rects are in
    height: int
    elements: dict[int, dict[str, Any]]
    truncated: bool = False
    t: float = field(default_factory=time.monotonic)

    @property
    def observation_source(self) -> Source:
        return Source.ACCESSIBILITY

    def get(self, n: int) -> dict[str, Any] | None:
        return self.elements.get(n)

    def __len__(self) -> int:
        return len(self.elements)

    def fits(self, width: int, height: int) -> bool:
        return (self.width, self.height) == (width, height)

    def lines(self, space: str = "pixels", limit: int = MAX_ELEMENTS) -> list[str]:
        """Compact prompt lines: `#2 button "Search" @734,144`.

        The point is the element's centre in the coordinate space the model
        writes (pixels or the 0-1000 grid), so it can match ids to the image.
        """
        out = []
        for n, el in list(self.elements.items())[:limit]:
            cx, cy = el["x"] + el["w"] // 2, el["y"] + el["h"] // 2
            if space == "norm1000":
                cx, cy = round(cx * 1000 / max(1, self.width)), round(cy * 1000 / max(1, self.height))
            name = element_name(el)
            line = f"#{n} {element_role(el)}"
            if name:
                line += " " + quote(name[:PROMPT_VALUE_CHARS])
            value = el.get("value")
            if value and value != name:
                line += " = " + quote(value[:PROMPT_VALUE_CHARS])
            if el.get("enabled") is False:
                line += " (disabled)"
            out.append(f"{line} @{cx},{cy}")
        return out

    def state_text(self, limit: int = 40) -> str:
        """Names and values for a decision question ("App state ...")."""
        parts = []
        for el in list(self.elements.values())[:limit]:
            name, value = element_name(el), el.get("value")
            if not (name or value):
                continue
            s = f"{element_role(el)} {quote(name[:40])}" if name else element_role(el)
            if value and value != name:
                s += f" = {quote(value[:PROMPT_VALUE_CHARS])}"
            parts.append(s)
        return "; ".join(parts)


def parse_table(data: dict[str, Any]) -> ElementTable:
    """Validate an `ax.elements` payload. Raises ValueError when malformed.

    Keeps elements whose centre lies inside the frame and caps the table at
    MAX_ELEMENTS in the client's order (actionable and enabled first).
    """
    table, seq, frame, els = data.get("table"), data.get("frame_seq"), data.get("frame"), data.get("elements")
    if not (isinstance(table, str) and 0 < len(table) <= 64 and table.isprintable()):
        raise ValueError("invalid element table id")
    seq_n = _int(seq)
    if seq_n is None or seq_n < 0:
        raise ValueError("invalid element table frame_seq")
    if not (isinstance(frame, list) and len(frame) == 2 and all(_int(v) is not None and v > 0 for v in frame)):
        raise ValueError("invalid element table frame size")
    if not isinstance(els, list) or len(els) > MAX_WIRE_ELEMENTS:
        raise ValueError("invalid or oversized element list")
    w, h = int(frame[0]), int(frame[1])
    out: dict[int, dict[str, Any]] = {}
    for e in els:
        if not isinstance(e, dict):
            raise ValueError("invalid element")
        n, role = _int(e.get("n")), _clean_text(e.get("role"))
        box = [_int(e.get(k)) for k in ("x", "y", "w", "h")]
        if n is None or n < 1 or role is None or None in box or n in out:
            raise ValueError("invalid element")
        x, y, ew, eh = cast("tuple[int, int, int, int]", tuple(box))
        if ew <= 0 or eh <= 0 or not (0 <= x + ew // 2 < w and 0 <= y + eh // 2 < h):
            continue  # not on the frame: the model cannot see it, so it does not get it
        el: dict[str, Any] = {"role": role[:64], "x": x, "y": y, "w": ew, "h": eh}
        # The screen box, when the client sent one, is what a pointer and a point lookup
        # can reach; the frame box is only what the model was shown. Dropping it here made
        # every press by number aim at the frame box as though it were screen: run
        # 51035529760 read the button's row as frame=(128,128,22,22) with no screen box at
        # all and aimed at (139,139) for a control the client had measured at (258,242).
        # Kept only when it is a real box, so a malformed one cannot become a target.
        sx, sy = _int(e.get("sx")), _int(e.get("sy"))
        sw, sh = _int(e.get("sw")), _int(e.get("sh"))
        if sx is not None and sy is not None and sw is not None and sh is not None and sw > 0 and sh > 0:
            el["sx"], el["sy"], el["sw"], el["sh"] = sx, sy, sw, sh
        for k in TEXT_KEYS:
            v = _clean_text(e.get(k))
            if v:
                el[k] = v
        if e.get("is_password") is True:
            el["is_password"] = True
        if credential_control(el):
            el.pop("value", None)
        if e.get("enabled") is False:
            el["enabled"] = False
        out[n] = el
        if len(out) >= MAX_ELEMENTS:
            break
    capped = len(out) >= MAX_ELEMENTS and len(els) > len(out)
    return ElementTable(table, seq_n, w, h, out, truncated=data.get("truncated") is True or capped)


class ElementStore:
    """The newest table from the client, and a way to wait for one that
    matches a frame (the client reads AX right after it sends the frame)."""

    def __init__(self) -> None:
        self.latest: ElementTable | None = None
        self._changed = asyncio.Event()  # frame updates, including unchanged tables
        self._replaced = asyncio.Event()  # Live lookups wait for new contents only
        self.received = 0
        # Why there is no table, in a sentence the planner is shown, when the answer is
        # more than "nothing arrived yet": a brain that is not on the client's machine
        # cannot read that screen's tree, and a desktop with no reader cannot either.
        # Cleared as soon as a table arrives, so a stale reason cannot outlive the
        # problem it describes.
        self.note = ""

    @property
    def count(self) -> int:
        """How many elements the newest table holds. 0 when there is no table at all.

        The number the client is told each turn, so a check can prove the model was
        offered names rather than reading a log and hoping.
        """
        table = self.latest
        return len(getattr(table, "elements", []) or [])

    def put(self, table: ElementTable) -> None:
        self.note = ""
        self.latest = table
        self.received += 1
        self._changed.set()
        self._replaced.set()

    def receive(self, data: dict[str, Any]) -> None:
        """An `ax.elements` payload: a full table, or `unchanged: true` saying
        the table it names still holds for a newer frame."""
        if data.get("unchanged") is True:
            t, seq, frame = self.latest, _int(data.get("frame_seq")), data.get("frame")
            if t is not None and data.get("table") == t.table and seq is not None and frame == [t.width, t.height]:
                t.frame_seq = max(t.frame_seq, seq)
                self.received += 1
                self._changed.set()
            return
        self.put(parse_table(data))

    def clear(self) -> None:
        self.latest = None

    def for_frame(self, width: int, height: int) -> ElementTable | None:
        t = self.latest
        return t if t is not None and t.fits(width, height) else None

    def fresh_for_frame(
        self, width: int, height: int, *, now: float | None = None, bound: float = STALE_AFTER_S
    ) -> ElementTable | None:
        """The newest table for this frame, only while it is young enough to act on.

        `for_frame` answers "is there a table for this frame"; this answers "is there
        one I would bet a click on". They are different questions and the second is
        the one an element line asks before it goes out.
        """
        t = self.for_frame(width, height)
        if t is None:
            return None
        age = (time.monotonic() if now is None else now) - t.t
        return t if age <= bound else None

    async def next_table(self, previous: ElementTable | None) -> ElementTable:
        """Wait for new contents. An `unchanged` update only advances frame_seq."""
        while self.latest is None or self.latest is previous:
            self._replaced.clear()
            await self._replaced.wait()
        return self.latest

    async def wait_for(self, seq: int, width: int, height: int, timeout: float = 0.3) -> ElementTable | None:
        """The newest table for this frame size, waiting (bounded) for one
        read at or after frame `seq` when the newest is older."""
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while True:
            t = self.latest
            if t is not None and t.frame_seq >= seq:
                break
            left = end - loop.time()
            if left <= 0 or self.received == 0:
                break
            self._changed.clear()
            try:
                await asyncio.wait_for(self._changed.wait(), left)
            except TimeoutError:
                break
        return self.for_frame(width, height)
