"""Aim: which control an instruction names, and whether a point lands on it.

Two neighbours do one thing this tree did not, and this module is both of them in
our shape.

The upstream app's `find` "resolves a described target from the target app's
accessibility tree first and falls back to a grounding model" (its README, read
18 December 2026; docs/ATTRIBUTION.md names the project). Our `point "..."` line
went straight to the pointer lane, so an instruction
that named a control we could already read still cost a model call and came back
as a pixel nothing checked.

Opensky stops its grounding clock "when Opensky has checked the proposed mark",
and every attempt counts, including misses (its README and docs/benchmarks, read
18 December 2026). Their check is against their own DOM. Ours is against the table
the client read from the target app, so a pixel the pointer proposes is checked by
name before it is clicked, and a point on a different named control is refused
rather than pressed.

microsoft/UFO calls the same combination "Visual + UIA Detection" (its README, read
18 December 2026). The difference here is which side wins: a name beats a pixel.
When the instruction names a control the table holds, that control is pressed by id
and the pointer is not asked at all. The pixel route stays for the windows that
publish nothing to read - a canvas, a game, an Electron build - and that is exactly
the case this check cannot cover, which each verdict says out loud instead of
implying a check that did not happen.

Nothing here invents a target. A name the table does not hold, a point that lands
on nothing, an instruction two different controls answer to: each answers "I do not
know", and the caller keeps the behaviour it had.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .commands import element_describe, element_name, element_role

__all__ = ["Aim", "Target", "ACTIONABLE", "check", "named", "named_under"]

# Roles where a click does something: fires the control, opens a menu, moves focus
# into a field. A point on one of these that is not the control the instruction
# names is a wrong target, not a near miss, so it is refused instead of pressed.
ACTIONABLE = frozenset(
    {
        "button",
        "pushbutton",
        "togglebutton",
        "splitbutton",
        "link",
        "hyperlink",
        "menuitem",
        "menu",
        "menubutton",
        "popupmenu",
        "tab",
        "tabitem",
        "pagetab",
        "checkbox",
        "checkbutton",
        "radio",
        "radiobutton",
        "listitem",
        "cell",
        "datacell",
        "gridcell",
        "combobox",
        "textfield",
        "textarea",
        "searchfield",
        "edit",
        "slider",
    }
)

# What a person calls a control, and the roles that answer to that word. An
# instruction that says "button" does not mean the text field that happens to
# carry the same name, so the word narrows the match instead of widening it.
ROLE_WORDS: dict[str, frozenset[str]] = {
    "button": frozenset({"button", "pushbutton", "togglebutton", "splitbutton"}),
    "link": frozenset({"link", "hyperlink"}),
    "menu": frozenset({"menu", "menuitem", "menubutton", "popupmenu"}),
    "tab": frozenset({"tab", "tabitem", "pagetab"}),
    "field": frozenset({"textfield", "textarea", "searchfield", "edit", "combobox"}),
    "box": frozenset({"textfield", "textarea", "searchfield", "edit", "combobox"}),
    "checkbox": frozenset({"checkbox", "checkbutton"}),
    "check": frozenset({"checkbox", "checkbutton"}),
    "toggle": frozenset({"checkbox", "checkbutton", "togglebutton"}),
    "list": frozenset({"list", "listitem", "listbox"}),
    "cell": frozenset({"cell", "datacell", "gridcell"}),
    "slider": frozenset({"slider"}),
}

WORD = re.compile(r"[^\W_]+", re.UNICODE)
MAX_INSTRUCTION_WORDS = 40  # past this it is a paragraph, and no name match is a target


@dataclass(frozen=True)
class Target:
    """The control an instruction names, and the line that presses it by id."""

    n: int
    element: dict[str, Any]
    name: str

    def line(self) -> str:
        return f"press #{self.n}"


@dataclass(frozen=True)
class Aim:
    """What a point is, against the control the instruction names.

    verdict is one of:
    * on_target - the point is on the named control, or inside it;
    * wrong_target - the point is on a different control that a click would fire;
    * unchecked - the point is on something that is not a control, so no name could
      be checked against it (a label, a panel, a canvas);
    * off_control - nothing named is under the point at all;
    * no_target - the instruction names nothing the table holds, so the point could
      not be checked against a name;
    * no_table - there was no element table this turn.
    """

    verdict: str
    sentence: str
    under: dict[str, Any] | None = None
    target: Target | None = None

    @property
    def refuses(self) -> bool:
        """Whether the point must not be pressed."""
        return self.verdict == "wrong_target"

    @property
    def checked(self) -> bool:
        """Whether a name was actually checked against this point."""
        return self.verdict in ("on_target", "wrong_target")


def _elements(table: Any) -> dict[int, dict[str, Any]]:
    """The element table's rows, whether it is an ElementTable or a plain mapping."""
    rows = getattr(table, "elements", table)
    return rows if isinstance(rows, dict) else {}


def _words(text: str) -> list[str]:
    """The words of a sentence or a control's name, case-folded."""
    return [w.casefold() for w in WORD.findall(text or "")]


def _contains(haystack: list[str], needle: list[str]) -> bool:
    """Whether `needle` appears as consecutive whole words in `haystack`."""
    if not needle or len(needle) > len(haystack):
        return False
    first = needle[0]
    for start in range(len(haystack) - len(needle) + 1):
        if haystack[start] == first and haystack[start : start + len(needle)] == needle:
            return True
    return False


def _wanted_roles(words: list[str]) -> frozenset[str] | None:
    """The roles the instruction's own words ask for, or None when it names none."""
    wanted: set[str] = set()
    for word in words:
        wanted |= ROLE_WORDS.get(word, frozenset())
    return frozenset(wanted) if wanted else None


def _area(el: dict[str, Any]) -> int:
    return int(el.get("w", 0)) * int(el.get("h", 0))


def _holds(el: dict[str, Any], x: int, y: int) -> bool:
    """Whether a point is inside an element's rect (right and bottom edges open)."""
    try:
        ex, ey, ew, eh = int(el["x"]), int(el["y"]), int(el["w"]), int(el["h"])
    except (KeyError, TypeError, ValueError):
        return False
    return ex <= x < ex + ew and ey <= y < ey + eh


def _inside(outer: dict[str, Any], inner: dict[str, Any]) -> bool:
    """Whether one element's rect sits inside another's, so a click on a child
    inside the named control is a click on the named control."""
    try:
        ox, oy, ow, oh = int(outer["x"]), int(outer["y"]), int(outer["w"]), int(outer["h"])
        ix, iy, iw, ih = int(inner["x"]), int(inner["y"]), int(inner["w"]), int(inner["h"])
    except (KeyError, TypeError, ValueError):
        return False
    return ox <= ix and oy <= iy and ix + iw <= ox + ow and iy + ih <= oy + oh


def named(instruction: str, table: Any) -> Target | None:
    """The control an instruction names, or None when it names none of them.

    A name matches only as whole words: `search` matches a control called "Search"
    and not one called "Research". The longest name wins, because "Save as" is a
    more specific answer to "click Save as" than "Save" is. A role word in the
    instruction narrows it further. Two different controls answering to the same
    words is an ambiguous instruction, and an ambiguous one has no target: guessing
    would press one of them and the person would never know which.
    """
    rows = _elements(table)
    words = _words(instruction)
    if not rows or not words or len(words) > MAX_INSTRUCTION_WORDS:
        return None
    wanted = _wanted_roles(words)
    scored: list[tuple[tuple[int, int, int], int, dict[str, Any]]] = []
    for n, el in rows.items():
        if not isinstance(el, dict):
            continue
        name_words = _words(element_name(el))
        if not name_words or not _contains(words, name_words):
            continue
        role = element_role(el)
        if wanted is not None and role not in wanted:
            continue
        score = (
            len(name_words),
            1 if el.get("enabled") is not False else 0,
            1 if role in ACTIONABLE else 0,
        )
        scored.append((score, n, el))
    if not scored:
        return None
    scored.sort(key=lambda c: (c[0], -c[1]), reverse=True)
    top = scored[0][0]
    tied = [c for c in scored if c[0] == top]
    if len({element_name(c[2]) for c in tied}) > 1:
        return None
    _, n, el = scored[0]
    return Target(n, el, element_name(el))


def named_under(table: Any, x: int, y: int) -> tuple[int, dict[str, Any]] | None:
    """The smallest named element under a point, or None.

    The smallest, because a control is drawn as a container of smaller pieces and
    the click lands on the piece. Unnamed pieces are skipped rather than reported:
    they are not evidence about what the point means.
    """
    hits = [
        (_area(el), n, el)
        for n, el in _elements(table).items()
        if isinstance(el, dict) and element_name(el) and _holds(el, x, y)
    ]
    if not hits:
        return None
    hits.sort(key=lambda h: (h[0], h[1]))
    return hits[0][1], hits[0][2]


def check(instruction: str, x: int, y: int, table: Any) -> Aim:
    """Whether a point is on the control the instruction names.

    This is the check a proposed mark gets before it is clicked, and it answers the
    same way whether the point came from a grounding model, a pointer lane or a
    planner line: the control under it is read from the app's own tree and compared
    with the words of the instruction.
    """
    if not _elements(table):
        return Aim("no_table", "there is no element table this turn, so the point was not checked")
    target = named(instruction, table)
    if target is None:
        return Aim(
            "no_target",
            f"nothing in the element table answers to {instruction!r}, so the point was not checked",
        )
    under = named_under(table, x, y)
    if under is None:
        return Aim(
            "off_control",
            f"nothing named is under ({x}, {y}), so the click was not checked against a name",
            target=target,
        )
    _, el = under
    if _holds(target.element, x, y) or _inside(target.element, el):
        return Aim(
            "on_target",
            f"({x}, {y}) is on {element_describe(el)}, which is the control the instruction names",
            under=el,
            target=target,
        )
    if element_role(el) in ACTIONABLE:
        return Aim(
            "wrong_target",
            f"the pointer aimed at {element_describe(el)} at ({x}, {y}), and the instruction names "
            f"{element_describe(target.element)} (#{target.n})",
            under=el,
            target=target,
        )
    return Aim(
        "unchecked",
        f"({x}, {y}) is on {element_describe(el)}, which is not a control, so the click was not "
        f"checked against {element_describe(target.element)}",
        under=el,
        target=target,
    )
