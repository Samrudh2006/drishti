"""Reading the Windows UI Automation tree into our element vocabulary.

The reader itself is a thin walk over whatever UI Automation hands back. It
takes the automation client as a parameter, so the walking, filtering, role
mapping and value reading are all exercised on a machine with no Windows at all,
using fake controls; what stays unexecuted here is only the real UIA call.

The client is `uiautomation` (pinned in the `uia` extra), which wraps the
UIAutomationCore typelib. We do not re-implement COM vtables by hand: a wrong
vtable index crashes the user's machine, and this is not the place to be clever.
"""

from __future__ import annotations

import json
from typing import Any, Iterable

from .elements import Element, Rect, ROLE_ACTIONS, dump

MAX_DEPTH = 8
MAX_ELEMENTS = 400

# uiautomation reports "ButtonControl", "EditControl" and so on. Strip the
# suffix and lower it, then fix up the few that do not match our role names.
_ROLE_FIXUPS = {
    "menubar": "menu",
    "menuitem": "menuitem",
    "listitem": "listitem",
    "treeitem": "treeitem",
    "tabitem": "tabitem",
    "radiobutton": "radio",
    "checkbox": "checkbox",
    "splitbutton": "splitbutton",
    "scrollbar": "scrollbar",
    "statusbar": "statusbar",
    "titlebar": "window",
    "datagrid": "datagrid",
    "dataitem": "listitem",
    "headeritem": "menuitem",
    "appbar": "toolbar",
    "thumb": "slider",
}


class UiaUnavailable(RuntimeError):
    """UI Automation cannot be reached on this machine."""


def role_for(control_type_name: str) -> str:
    """`ButtonControl` -> `button`; anything unknown stays a pane."""
    name = (control_type_name or "").strip()
    if name.endswith("Control"):
        name = name[: -len("Control")]
    key = name.lower()
    return _ROLE_FIXUPS.get(key, key or "pane")


class UiaReader:
    """One read of the tree, capped in depth and size so it stays fast."""

    def __init__(self, auto: Any = None, *, max_depth: int = MAX_DEPTH, max_elements: int = MAX_ELEMENTS) -> None:
        self._auto = auto
        self.max_depth = max(1, int(max_depth))
        self.max_elements = max(1, int(max_elements))
        self.skipped = 0
        self.errors = 0

    # -- the client --------------------------------------------------------

    def auto(self) -> Any:
        if self._auto is None:
            try:
                import uiautomation  # type: ignore[import-not-found]
            except Exception as exc:  # not installed, or not Windows
                raise UiaUnavailable(f"uiautomation is not available here: {exc}") from exc
            self._auto = uiautomation
        return self._auto

    def window(self, title_contains: str = "") -> Any:
        """The window to read: the foreground one, or the first whose title matches."""
        auto = self.auto()
        if not title_contains:
            return auto.GetForegroundControl()
        for window in auto.GetRootControl().GetChildren():
            try:
                if title_contains.lower() in str(window.Name).lower():
                    return window
            except Exception:
                continue
        raise UiaUnavailable(f"no window title contains {title_contains!r}")

    # -- the walk ----------------------------------------------------------

    def read(self, root: Any = None) -> list[Element]:
        self.skipped = 0
        self.errors = 0
        start = root if root is not None else self.window()
        found: list[Element] = []
        self._walk(start, depth=0, out=found)
        return found

    def _walk(self, control: Any, *, depth: int, out: list[Element]) -> None:
        if len(out) >= self.max_elements or depth > self.max_depth:
            self.skipped += 1
            return
        try:
            element = self._element(control, depth)
            children = list(control.GetChildren() or [])
        except Exception:
            # One unreadable control must not end the read: Windows throws on
            # elements that vanish mid-walk all the time.
            self.errors += 1
            return
        if element is not None:
            out.append(element)
        for child in children:
            if len(out) >= self.max_elements:
                self.skipped += 1
                return
            self._walk(child, depth=depth + 1, out=out)

    def _element(self, control: Any, depth: int) -> Element | None:
        try:
            role = role_for(str(control.ControlTypeName))
            name = str(control.Name or "")
            eid = str(getattr(control, "AutomationId", "") or "")
            enabled = bool(getattr(control, "IsEnabled", True))
            offscreen = bool(getattr(control, "IsOffscreen", False))
            rect = _rect_of(control)
        except Exception:
            self.errors += 1
            return None
        if offscreen:
            self.skipped += 1
            return None
        if rect is not None and rect.is_empty():
            self.skipped += 1
            return None
        actions = ROLE_ACTIONS.get(role, frozenset())
        value = self._value(control, role)
        if not name and not actions and not value:
            # A nameless, unusable, empty node is noise in the prompt.
            self.skipped += 1
            return None
        return Element(
            eid=eid or f"{role}:{name}",
            role=role,
            name=name,
            rect=rect,
            enabled=enabled,
            actions=actions,
            value=value,
            depth=depth,
        )

    def _value(self, control: Any, role: str) -> str:
        if role not in {"edit", "combobox", "document", "spinner", "text"}:
            return ""
        try:
            pattern = control.GetValuePattern()
            return str(pattern.Value or "")
        except Exception:
            return ""

    # -- output ------------------------------------------------------------

    def dump(self, path: str, root: Any = None) -> dict[str, object]:
        """Read the tree and write it as JSON, so any other box can render it."""
        elements = self.read(root)
        payload: dict[str, object] = json.loads(dump(elements))
        payload["skipped"] = self.skipped
        payload["errors"] = self.errors
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        return {"elements": len(elements), "skipped": self.skipped, "errors": self.errors, "path": path}


def _rect_of(control: Any) -> Rect | None:
    raw = getattr(control, "BoundingRectangle", None)
    if raw is None:
        return None
    try:
        left = int(raw.left)
        top = int(raw.top)
        right = int(raw.right)
        bottom = int(raw.bottom)
    except Exception:
        return None
    return Rect(left, top, max(0, right - left), max(0, bottom - top))


def read_elements(auto: Any = None, *, title_contains: str = "", max_depth: int = MAX_DEPTH) -> list[Element]:
    """Convenience: read one window's tree with a fresh reader."""
    reader = UiaReader(auto, max_depth=max_depth)
    return reader.read(reader.window(title_contains) if auto is not None else None)


def merge_children(elements: Iterable[Element]) -> list[Element]:
    """Drop depth indentation past the first level so a deep tree still reads."""
    merged: list[Element] = []
    for element in elements:
        merged.append(
            Element(
                eid=element.eid,
                role=element.role,
                name=element.name,
                rect=element.rect,
                enabled=element.enabled,
                actions=element.actions,
                value=element.value,
                depth=min(element.depth, 2),
            )
        )
    return merged
