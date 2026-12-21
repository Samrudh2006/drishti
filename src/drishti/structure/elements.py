"""Acting on named elements instead of pixels.

Pixels tell the model what the screen looks like; they do not tell it what is
clickable. Windows UI Automation exposes the second thing: a tree of elements
with a role, a name, a rectangle and the patterns each one supports. This module
turns that tree into two things:

* a compact numbered vocabulary the model can read in a few hundred tokens, and
* a validated action, so `click(3)` becomes a specific element with a specific
  name, or a refusal that says why.

The reason this is not just "send a screenshot" is that a click on element 3 is
checkable: the element has a name, the name can be confirmed against the screen,
and an index from an old snapshot can be refused instead of landing somewhere
else after the window moved.

Nothing here touches Windows. The reader that fills these elements from UI
Automation lives in `uia_win.py`; everything in this file is pure data handling
and is tested on any OS.
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

# Roles are UIA control types, lowercased and shortened. A role decides which
# actions are plausible when the reader could not query the supported patterns.
ROLE_ACTIONS: Mapping[str, frozenset[str]] = {
    "button": frozenset({"click"}),
    "splitbutton": frozenset({"click", "expand"}),
    "checkbox": frozenset({"toggle", "click"}),
    "radio": frozenset({"select", "click"}),
    "edit": frozenset({"type", "click", "focus"}),
    "document": frozenset({"type", "focus", "scroll"}),
    "combobox": frozenset({"select", "expand", "type"}),
    "list": frozenset({"select", "scroll"}),
    "listitem": frozenset({"select", "click"}),
    "tree": frozenset({"select", "scroll"}),
    "treeitem": frozenset({"select", "expand", "click"}),
    "menuitem": frozenset({"click", "select"}),
    "menu": frozenset({"expand"}),
    "tab": frozenset({"select", "click"}),
    "tabitem": frozenset({"select", "click"}),
    "hyperlink": frozenset({"click"}),
    "slider": frozenset({"set_value", "focus"}),
    "spinner": frozenset({"set_value", "type"}),
    "scrollbar": frozenset({"scroll"}),
    "window": frozenset({"focus"}),
    "text": frozenset(),
    "image": frozenset(),
    "pane": frozenset({"scroll"}),
    "group": frozenset(),
    "toolbar": frozenset(),
    "statusbar": frozenset(),
    "progressbar": frozenset(),
    "datagrid": frozenset({"select", "scroll"}),
}

# Roles worth showing even when they carry no action: they orient the model.
CONTAINER_ROLES = frozenset({"window", "pane", "group", "menu", "toolbar", "tab", "list", "tree", "datagrid"})

MAX_NAME = 80
MAX_LINES = 80
MAX_CHARS = 4000
DUPLICATE_LIMIT = 3


class ActionError(ValueError):
    """An action the vocabulary cannot carry out, with the reason in the message."""


class StaleSnapshot(ActionError):
    """The action was written against an element tree that no longer exists."""


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    width: int
    height: int

    @property
    def center(self) -> tuple[int, int]:
        return (self.x + self.width // 2, self.y + self.height // 2)

    def is_empty(self) -> bool:
        return self.width <= 0 or self.height <= 0

    def as_list(self) -> list[int]:
        return [self.x, self.y, self.width, self.height]


@dataclass(frozen=True)
class Element:
    """One thing on the screen, as UI Automation describes it."""

    eid: str
    role: str
    name: str = ""
    rect: Rect | None = None
    enabled: bool = True
    actions: frozenset[str] = frozenset()
    value: str = ""
    depth: int = 0

    def supported(self) -> frozenset[str]:
        """What can be done to this element: what it reports, else what its role allows."""
        if self.actions:
            return self.actions
        return ROLE_ACTIONS.get(self.role, frozenset())

    def label(self) -> str:
        name = " ".join(self.name.split())
        if len(name) > MAX_NAME:
            name = name[: MAX_NAME - 1] + "\u2026"
        return name


def without_its_own_id(name: str, eid: str) -> str:
    """The name, unless it is only the control's own id read back as a name.

    Windows does this: a button with no caption comes back from UI Automation with its
    control id as its Name, "2001", and for a standard Win32 control that id is also its
    AutomationId. Passing it on is worse than passing nothing - "the button 2001" sounds
    like information a person could check, and there is none in it - so a name identical
    to the element's own id is no name at all.

    Identical, not merely numeric: a control genuinely captioned "2001" keeps its caption
    unless its id is also "2001", and a control captioned "2001" with id "button2001"
    keeps it too.
    """
    if name and eid and name.strip() == eid.strip():
        return ""
    return name


def _as_int(value: object) -> int:
    """A whole number from a dump: 4, 4.0 and "4" all mean 4."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    return int(float(str(value)))


def element_from_json(raw: Mapping[str, object]) -> Element:
    """One element out of a tree dumped by a Windows box (`drishti elements --dump`)."""
    rect_raw = raw.get("rect")
    rect = None
    if isinstance(rect_raw, (list, tuple)) and len(rect_raw) == 4:
        x, y, w, h = (_as_int(v) for v in rect_raw)
        rect = Rect(x, y, w, h)
    actions_raw = raw.get("actions")
    actions = frozenset(str(a) for a in actions_raw) if isinstance(actions_raw, (list, tuple, set)) else frozenset()
    return Element(
        eid=str(raw.get("eid") or raw.get("automation_id") or ""),
        role=str(raw.get("role") or raw.get("control_type") or "pane").lower(),
        name=str(raw.get("name") or ""),
        rect=rect,
        enabled=bool(raw.get("enabled", True)),
        actions=actions,
        value=str(raw.get("value") or ""),
        depth=_as_int(raw.get("depth") or 0),
    )


def tree_from_json(payload: object) -> list[Element]:
    """A whole dumped tree: either a list of elements or {"elements": [...]}."""
    if isinstance(payload, Mapping):
        payload = payload.get("elements", [])
    if not isinstance(payload, (list, tuple)):
        raise ActionError("a dumped tree must be a list of elements")
    return [element_from_json(raw) for raw in payload if isinstance(raw, Mapping)]


@dataclass
class Action:
    kind: str
    index: int
    argument: str = ""

    def __str__(self) -> str:
        if self.argument:
            return f'{self.kind}({self.index}, "{self.argument}")'
        return f"{self.kind}({self.index})"


@dataclass
class Snapshot:
    """The numbered vocabulary for one moment on screen.

    The token is what makes an old index safe: the agent loop keeps the token it
    was shown, and an action carrying a token from a previous snapshot is refused
    instead of being resolved against the new tree, where index 3 is something
    else.
    """

    elements: Sequence[Element]
    token: str = field(default_factory=lambda: secrets.token_hex(4))
    source: str = ""

    def __post_init__(self) -> None:
        self._numbered: list[tuple[int, Element]] = []
        self._by_index: dict[int, Element] = {}
        seen: dict[tuple[str, str], int] = {}
        duplicates: dict[tuple[str, str], int] = {}
        next_index = 1
        for element in self.elements:
            key = (element.role, element.label())
            if element.supported():
                duplicates[key] = duplicates.get(key, 0) + 1
                if duplicates[key] > DUPLICATE_LIMIT:
                    continue
            seen[key] = seen.get(key, 0) + 1
            self._numbered.append((next_index, element))
            self._by_index[next_index] = element
            next_index += 1

    def __len__(self) -> int:
        return len(self._numbered)

    def locate(self, index: int, token: str | None = None) -> Element:
        """The element at this index, without asking whether it can take an action.

        Scrolling to an element is about the viewport, not the element, so it
        needs the position and not the element's permission.
        """
        if token is not None and token != self.token:
            raise StaleSnapshot(f"that index came from snapshot {token}; this screen is {self.token}, read it again")
        element = self._by_index.get(index)
        if element is None:
            raise ActionError(f"no element {index} in this snapshot (1..{len(self._by_index)})")
        return element

    def resolve(self, action: Action, token: str | None = None) -> Element:
        """The element an action names, or an error saying exactly why not."""
        if token is not None and token != self.token:
            raise StaleSnapshot(f"that index came from snapshot {token}; this screen is {self.token}, read it again")
        element = self._by_index.get(action.index)
        if element is None:
            raise ActionError(f"no element {action.index} in this snapshot (1..{len(self._by_index)})")
        supported = element.supported()
        if action.kind not in supported:
            name = element.label() or "(unnamed)"
            raise ActionError(
                f"element {action.index} is a {element.role} named {name!r}; it supports "
                f"{', '.join(sorted(supported)) or 'no actions'}, not {action.kind}"
            )
        if not element.enabled:
            raise ActionError(f"element {action.index} is disabled")
        if action.kind in {"type", "set_value"} and action.argument == "" and element.value == "":
            raise ActionError(f"element {action.index} needs text to type")
        return element

    def render(self, *, max_lines: int = MAX_LINES, max_chars: int = MAX_CHARS) -> str:
        """The vocabulary as the model reads it: one numbered line per element."""
        lines: list[str] = [f"# screen {self.token}" + (f" ({self.source})" if self.source else "")]
        omitted = 0
        for index, element in self._numbered:
            if len(lines) - 1 >= max_lines:
                omitted = len(self._numbered) - (len(lines) - 1)
                break
            lines.append(_render_line(index, element))
        text = "\n".join(lines)
        if len(text) > max_chars:
            text = text[:max_chars].rsplit("\n", 1)[0]
            omitted = max(omitted, 1)
        if omitted:
            text += f"\n\u2026 {omitted} more element{'s' if omitted != 1 else ''} not shown"
        return text

    def render_compact(self, *, max_lines: int = MAX_LINES) -> str:
        """Actionable, named, non-empty-rect elements with exact centres: `#1 "Name" [x,y]`."""
        lines: list[str] = []
        shown = 0
        for _index, element in self._numbered:
            if shown >= max_lines:
                break
            name = element.label()
            if not name:
                continue
            if element.rect is None or element.rect.is_empty():
                continue
            if not element.supported():
                continue
            shown += 1
            cx, cy = element.rect.center
            safe_name = name.replace('"', "'")
            lines.append(f'#{shown} "{safe_name}" [{cx},{cy}]')
        return "\n".join(lines)


def _render_line(index: int, element: Element) -> str:
    indent = "  " * max(0, element.depth)
    supported = element.supported()
    parts = [f"{indent}[{index}] {element.role}"]
    name = element.label()
    if name:
        parts.append(f'"{name}"')
    if element.value:
        parts.append(f"value={element.value[:MAX_NAME]!r}")
    if supported:
        parts.append("(" + ", ".join(sorted(supported)) + ")")
    if not element.enabled:
        parts.append("[disabled]")
    return " ".join(parts)


def parse_action(text: str) -> Action:
    """`click(3)` / `type(3, "hello")` / `scroll(2, down)` into an Action."""
    raw = text.strip()
    if not raw:
        raise ActionError("empty action")
    if not raw.endswith(")") or "(" not in raw:
        raise ActionError(f"an action looks like click(3) or type(3, \"text\"); got {raw!r}")
    kind, inside = raw[:-1].split("(", 1)
    kind = kind.strip().lower()
    if not kind.isidentifier():
        raise ActionError(f"{kind!r} is not an action name")
    argument = ""
    index_text = inside
    if "," in inside:
        index_text, rest = inside.split(",", 1)
        rest = rest.strip()
        if len(rest) >= 2 and rest[0] == rest[-1] and rest[0] in "\"'":
            argument = rest[1:-1]
        else:
            argument = rest
    try:
        index = int(index_text.strip())
    except ValueError:
        raise ActionError(f"the element number must be a whole number; got {index_text.strip()!r}") from None
    if index < 1:
        raise ActionError("element numbers start at 1")
    return Action(kind, index, argument)


def actions_in(text: str) -> list[Action]:
    """Every action in a line of model output, in order (one per line)."""
    found: list[Action] = []
    for line in text.splitlines():
        stripped = line.strip().strip("-*` ")
        if stripped.endswith(")") and "(" in stripped and " " not in stripped.split("(", 1)[0]:
            found.append(parse_action(stripped))
    return found


def refuse_missing_control(target: str, elements: Sequence[Element]) -> str | None:
    """Return a one-line refusal if `target` is absent from the actionable element tree."""
    cleaned = " ".join((target or "").split())
    if not cleaned:
        return "refused: no control name was given"
    needle = cleaned.casefold()
    for element in elements:
        if element.rect is not None and element.rect.is_empty():
            continue
        if not element.supported():
            continue
        label = element.label()
        if label and needle in label.casefold():
            return None
    return f'refused: no control named "{cleaned}" in the current element tree'


def summarise(elements: Iterable[Element]) -> dict[str, int]:
    """Counts for the indicator and the doctor: how much the model is being shown."""
    roles: dict[str, int] = {}
    actionable = 0
    for element in elements:
        roles[element.role] = roles.get(element.role, 0) + 1
        if element.supported():
            actionable += 1
    return {"elements": sum(roles.values()), "actionable": actionable, **{f"role:{k}": v for k, v in sorted(roles.items())}}


def dump(elements: Sequence[Element]) -> str:
    """The tree as JSON, so a Windows box can hand it to a test on any other box."""
    return json.dumps(
        {
            "elements": [
                {
                    "eid": e.eid,
                    "role": e.role,
                    "name": e.name,
                    "rect": e.rect.as_list() if e.rect else None,
                    "enabled": e.enabled,
                    "actions": sorted(e.actions),
                    "value": e.value,
                    "depth": e.depth,
                }
                for e in elements
            ]
        },
        indent=2,
    )
