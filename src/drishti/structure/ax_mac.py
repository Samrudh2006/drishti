"""The numbered element vocabulary on macOS, from the AX tree.

Windows reads its tree through UI Automation and Linux through AT-SPI; this is the
macOS third, emitting the same dump shape so `structure/elements.py` - the numbering,
the action grammar, the renderer - works unchanged, and an index from an old snapshot
can be refused on a Mac for the same reason it can on the other two.

What is genuinely different here, said rather than smoothed over:

* **The tree is asked of the focused application.** AX has no registry of
  applications the way AT-SPI has a bus, so the walk starts at
  `AXFocusedApplication` and descends through its focused window. A window that is
  not focused is not read: its elements would be clickable by name but a click would
  land on whatever is in front.
* **Actions are asked for, and that is safe.** AT-SPI's `Action.GetActions` killed
  the application it was asked about, so the Linux reader infers actions from the
  role instead. `AXUIElementCopyActionNames` answers from the element's own table and
  costs nothing, so this reader reports what each element says it can do and leaves
  the role fallback to `elements.py` for elements that report nothing.
* **A secure field is never described.** `AXSecureTextField` is skipped before its
  value is asked for, which is the same rule the Linux reader keeps for
  "password text".
* **There are no bus names.** The cache key a session holds a list against is the
  window element itself; the reader hands back the same object while the same window
  is focused, so a repeated read is cheap and a window change is a new key.

Every call fails soft. A tree that cannot be read answers `[]`, and the caller says
it could not read the screen rather than acting on an empty one.
"""

from __future__ import annotations

from typing import Any

from drishti.act import ax as reader

MAX_NODES = 120
MAX_DEPTH = 6
MAX_CHILDREN = 12

ROLES = {
    "AXButton": "button",
    "AXMenuButton": "button",
    "AXPopUpButton": "combobox",
    "AXCheckBox": "checkbox",
    "AXRadioButton": "radio",
    "AXTextField": "edit",
    "AXTextArea": "edit",
    "AXSearchField": "edit",
    "AXComboBox": "combobox",
    "AXMenuItem": "menuitem",
    "AXMenuBarItem": "menuitem",
    "AXMenu": "menu",
    "AXMenuBar": "toolbar",
    "AXTabGroup": "tab",
    "AXList": "list",
    "AXRow": "listitem",
    "AXOutline": "tree",
    "AXOutlineRow": "treeitem",
    "AXTable": "datagrid",
    "AXLink": "hyperlink",
    "AXSlider": "slider",
    "AXScrollBar": "scrollbar",
    "AXWindow": "window",
    "AXSheet": "window",
    "AXDialog": "window",
    "AXSystemDialog": "window",
    "AXGroup": "group",
    "AXScrollArea": "pane",
    "AXSplitGroup": "pane",
    "AXToolbar": "toolbar",
    "AXStaticText": "text",
    "AXImage": "image",
    "AXProgressIndicator": "progressbar",
}

# AX action name -> the verb the vocabulary uses. Anything not here is not invented:
# an element that reports an action we have no verb for simply does not advertise it.
ACTIONS = {
    "AXPress": "click",
    "AXConfirm": "click",
    "AXPick": "select",
    "AXShowMenu": "expand",
    "AXIncrement": "increment",
    "AXDecrement": "decrement",
}

# Never described, never read: the value of a secure field is the one thing on screen
# this product must not carry into a prompt.
NEVER_READ = frozenset({"AXSecureTextField"})

# Roles a person can type into. AX reports `AXPress` on a text field - it can be pressed
# to focus it - and nothing that says "text goes here", so the verbs a field has are
# added from its role. This is the same trade the Linux reader makes for the opposite
# reason: there, asking the element killed the application.
TYPEABLE = frozenset({"edit"})


def _name(raw_role: str, elem: Any) -> str:
    """What a person would call this control.

    Title first, then the description a well-built app gives, then the placeholder a
    text field shows before anything is typed - which is the only name an empty field
    has. A label's text is its value, so `AXStaticText` is named from it; a field's
    value is its contents, and naming a control after what has been typed into it is
    how a click goes to the wrong one.
    """
    for attribute in (reader.TITLE, reader.DESCRIPTION, reader.PLACEHOLDER):
        text = reader.text_attr(elem, attribute)
        if text:
            return text
    if raw_role == "AXStaticText":
        return reader.text_attr(elem, reader.VALUE)
    return ""


def walk(root: Any, limit: int = MAX_NODES) -> list[tuple[dict[str, Any], Any]]:
    """The tree under `root`, each element paired with the AX reference it came from.

    The reference is what a press uses: `AXPress` on the element is a real click on the
    control, and it works for a control that a coordinate click would miss because
    another window is over it.
    """
    if root is None:
        return []
    out: list[tuple[dict[str, Any], Any]] = []
    queue: list[tuple[Any, int, str]] = [(root, 0, "0")]
    while queue and len(out) < limit:
        elem, depth, path = queue.pop(0)
        raw_role = reader.text_attr(elem, reader.ROLE)
        if raw_role in NEVER_READ:
            continue
        role = ROLES.get(raw_role, raw_role.removeprefix("AX").lower() or "pane")
        actions = {ACTIONS[a] for a in reader.action_names(elem) if a in ACTIONS}
        if role in TYPEABLE:
            actions |= {"type", "focus"}
        entry: dict[str, Any] = {
            "eid": f"ax:{path}",
            "role": role,
            "name": _name(raw_role, elem),
            "depth": depth,
            "enabled": bool(reader.attr(elem, reader.ENABLED) is not False),
            "actions": sorted(actions),
        }
        box = reader.frame(elem)
        if box is not None:
            entry["rect"] = [int(value) for value in box]
        out.append((entry, elem))
        if depth >= MAX_DEPTH:
            continue
        for index, child in enumerate(reader.children(elem)[:MAX_CHILDREN]):
            queue.append((child, depth + 1, f"{path}.{index}"))
    return out


def elements(limit: int = MAX_NODES, root: Any = None) -> list[dict[str, Any]]:
    """A tree, in the shape `structure/elements.py` reads."""
    if root is None:
        root = focused_window()
    return [entry for entry, _ in walk(root, limit)]


def focused_window() -> Any:
    """The front window of the application the person is working in, or None."""
    return reader.focused_window(reader.focused_application())


def vocabulary(tree: list[dict[str, Any]] | None = None) -> list[Any]:
    """The same tree as the vocabulary's own `Element` objects, numbered by index."""
    from drishti.structure import elements as vocab

    return vocab.tree_from_json({"elements": elements() if tree is None else tree})


def press_named(name: str, limit: int = MAX_NODES) -> tuple[bool, str]:
    """Press the control with this name, through AX rather than through a pixel.

    Answers (pressed, what was hit or why nothing was). The match rule is the one the
    product's own resolver uses for a spoken name: an exact title first, then a title
    that starts with it, then one that contains it - and a name that matches nothing
    is a refusal that names nothing, never a click on the nearest control.
    """
    wanted = " ".join((name or "").casefold().split())
    if not wanted:
        return False, "no name to press"
    found = walk(focused_window(), limit)
    ranked: list[tuple[int, dict[str, Any], Any]] = []
    for entry, ref in found:
        label = " ".join(str(entry["name"]).casefold().split())
        if not label:
            continue
        if label == wanted:
            ranked.append((3, entry, ref))
        elif label.startswith(wanted):
            ranked.append((2, entry, ref))
        elif wanted in label:
            ranked.append((1, entry, ref))
    if not ranked:
        return False, f"no element on screen is named {name!r} (searched {len(found)})"
    ranked.sort(key=lambda row: -row[0])
    score, entry, ref = ranked[0]
    if not reader.perform(ref, "AXPress"):
        return False, (
            f"matched {entry['role']} {entry['name']!r} but AXPress was refused; "
            "the element reports no press action"
        )
    return True, f"pressed {entry['role']} {entry['name']!r} ({len(ranked)} element(s) carried the name)"


class AxReader:
    """The same tree, as an object that can be asked again.

    `UiaReader` on Windows and `AtspiReader` on Linux are built once per session and
    answer two questions: which window, and that window's elements. This is the macOS
    half, with the same two answers.

    The object it returns for a window is memoised: `AXUIElementCopyAttributeValue`
    hands back a new wrapper each time, so without this every read would be a new key
    and a session's cache would never be reused. A different window - or the same one
    after it moved or was retitled - is a different object and therefore a re-read,
    which is slower and never wrong.
    """

    def __init__(self, limit: int = MAX_NODES) -> None:
        self.limit = limit
        self._window: Any = None
        self._signature: tuple[Any, ...] | None = None

    def window(self, title_contains: str = "") -> Any:
        """The window to read. `title_contains` is unused: AX reads the focused window,
        and there is exactly one of those."""
        fresh = focused_window()
        if fresh is None:
            self._window, self._signature = None, None
            return None
        signature = (reader.text_attr(fresh, reader.TITLE), reader.frame(fresh))
        if self._window is not None and signature == self._signature:
            return self._window
        self._window, self._signature = fresh, signature
        return self._window

    def read(self, root: Any = None) -> list[Any]:
        from .elements import tree_from_json

        return tree_from_json({"elements": elements(limit=self.limit, root=root)})
