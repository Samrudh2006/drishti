"""The numbered element vocabulary on Linux, from the AT-SPI tree.

Windows reads its tree through UI Automation. This is the same idea through AT-SPI,
emitting the same dump shape, so `structure/elements.py` - the numbering, the action
grammar, the renderer - works unchanged, and an index from an old snapshot can be
refused on Linux for the same reason it can on Windows.

Four facts about AT-SPI2 cost a session to find and explain the shape of this file:

* `Name` and `ChildCount` are D-Bus PROPERTIES, not methods. `Accessible.GetName` is
  an unknown method, and asking for it reads as "this element has no name".
* gdbus prints a property as a variant - `(<'Save'>,)` - with single angle brackets.
  `act/atspi_linux.py`'s `parse` reads it; `ast.literal_eval` does not.
* A child index past the end does not fail. It answers
  `(':1.0', objectpath '/org/a11y/atspi/null')`, a well-formed reference to nothing.
  A walk that trusts it invents eight panes per container and never reaches the
  control it was looking for. The null path is the only signal.
* `Action.GetActions` is not asked for. Asking it once per node killed the GTK test
  application here - the process was gone by the next call, and every later node
  answered nothing, which reads as a tree full of anonymous panes. What can be done
  to an element is therefore inferred from its role, exactly as `structure/elements.py`
  already does when an element reports no actions of its own. That is a real trade:
  an application with a custom action on a role this table does not know will not
  advertise it.

The walk is bounded in depth and node count, so a window with a thousand controls
costs a bounded number of calls.
"""

from __future__ import annotations

from typing import Any

from drishti.act import atspi_linux as reader

ACCESSIBLE = "org.a11y.atspi.Accessible"
COMPONENT = "org.a11y.atspi.Component"
PROPERTIES = "org.freedesktop.DBus.Properties"
NULL_PATH = "/org/a11y/atspi/null"

MAX_NODES = 120
MAX_DEPTH = 6
MAX_CHILDREN = 12

ROLES = {
    "push button": "button",
    "toggle button": "button",
    "entry": "edit",
    "text": "edit",
    "password text": "edit",
    "check box": "checkbox",
    "radio button": "radio",
    "combo box": "combobox",
    "menu item": "menuitem",
    "menu": "menu",
    "page tab": "tabitem",
    "page tab list": "tab",
    "list": "list",
    "list item": "listitem",
    "tree": "tree",
    "tree item": "treeitem",
    "table": "table",
    "link": "hyperlink",
    "slider": "slider",
    "scroll bar": "scrollbar",
    "document text": "document",
    "document frame": "document",
    "frame": "pane",
    "panel": "pane",
    "filler": "pane",
    "label": "text",
    "static": "text",
}

PRESSABLE = frozenset({"button", "checkbox", "radio", "menuitem", "tabitem", "hyperlink", "listitem"})
TYPEABLE = frozenset({"edit"})


def _property(address: str, dest: str, path: str, name: str) -> object | None:
    got: object = reader._call(address, dest, path, f"{PROPERTIES}.Get", ACCESSIBLE, name)
    if isinstance(got, tuple) and got:
        first: object = got[0]
        return first
    return None


def _child(address: str, dest: str, path: str, index: int) -> tuple[str, str] | None:
    got = reader._call(address, dest, path, f"{ACCESSIBLE}.GetChildAtIndex", str(index))
    # A reference arrives as a struct inside a variant; the parser unwraps the variant
    # and leaves the struct as a one-element tuple.
    if isinstance(got, tuple) and len(got) == 1 and isinstance(got[0], tuple):
        got = got[0]
    if not (isinstance(got, tuple) and len(got) == 2 and got[0]):
        return None
    if str(got[1]) == NULL_PATH:
        return None
    return str(got[0]), str(got[1])


def _actions_for(role: str) -> list[str]:
    actions: list[str] = []
    if role in PRESSABLE:
        actions.append("click")
    if role in TYPEABLE:
        actions.extend(["type", "click", "focus"])
    return actions


def focused_application() -> tuple[str, str] | None:
    """The application the desktop has focused, as (bus name, path).

    This is the key a session's cache is held against: the bus name changes with the
    application, so a window that changed is a different key, and a cache cannot go on
    serving the previous application's tree under the new one's name.
    """
    address = reader._address()
    if address is None:
        return None
    return _child(address, reader.REGISTRY, reader.REGISTRY_ROOT, 0)


def elements(limit: int = MAX_NODES, root: tuple[str, str] | None = None) -> list[dict[str, Any]]:
    """A tree, in the shape `structure/elements.py` reads.

    `root` is `(bus name, path)` from `focused_application()`; the default asks for the
    focused application, which is what a one-shot read wants. A live reader passes the
    root it already holds, so a read follows the window it was attached to instead of
    whatever is focused at the moment of the read.
    """
    address = reader._address()
    if address is None:
        return []
    if root is None:
        root = focused_application()
    if root is None:
        return []

    out: list[dict[str, Any]] = []
    queue: list[tuple[str, str, int]] = [(root[0], root[1], 0)]
    while queue and len(out) < limit:
        dest, path, depth = queue.pop(0)
        raw_role = reader._role(address, dest, path)
        if raw_role in reader.NEVER_READ:
            continue  # a password field is never described, never mind read
        role = ROLES.get(raw_role, raw_role or "pane")
        name = _property(address, dest, path, "Name")
        entry: dict[str, Any] = {
            "eid": f"atspi:{path}",
            "role": role,
            "name": name if isinstance(name, str) else "",
            "depth": depth,
            "enabled": True,
            "actions": _actions_for(role),
        }
        extents = reader._call(address, dest, path, f"{COMPONENT}.GetExtents", "0")
        if isinstance(extents, tuple) and extents and isinstance(extents[0], tuple) and len(extents[0]) == 4:
            try:
                entry["rect"] = [int(value) for value in extents[0]]
            except (TypeError, ValueError):
                pass
        out.append(entry)
        if depth >= MAX_DEPTH:
            continue
        for index in range(MAX_CHILDREN):
            child = _child(address, dest, path, index)
            if child is None:
                break
            queue.append((child[0], child[1], depth + 1))
    return out


class AtspiReader:
    """The same tree, as an object that can be asked again.

    `UiaReader` on Windows is built once per session and answers two questions: which
    window, and that window's elements. The session's cache holds a list against the
    window key, so a live read is cheap and a changed window is noticed. This is the
    AT-SPI half of that, with the same two answers, because a session that cannot read
    its screen's tree mid-run is a session that cannot check anything it did.
    """

    def __init__(self, limit: int = MAX_NODES) -> None:
        self.limit = limit

    def window(self, title_contains: str = "") -> tuple[str, str] | None:
        """The application to read. AT-SPI has no window title to match here, so this
        is the focused application and `title_contains` is unused."""
        return focused_application()

    def read(self, root: tuple[str, str] | None = None) -> list[Any]:
        from .elements import tree_from_json

        return tree_from_json(elements(limit=self.limit, root=root))


def vocabulary(tree: list[dict[str, Any]] | None = None) -> list[Any]:
    """The same tree as the vocabulary's own `Element` objects, numbered by index.

    A tree already read can be passed in: every walk is a subprocess per call, and a
    caller that has just read the tree should not pay for it twice.
    """
    from drishti.structure import elements as vocab

    return vocab.tree_from_json({"elements": elements() if tree is None else tree})
