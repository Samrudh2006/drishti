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
# What AT-SPI answers for an element that is not on screen.
NO_EXTENTS = -2147483648

MAX_NODES = 120
MAX_DEPTH = 6
# How many children of one node are asked for. The loop stops at the first index the bus
# says does not exist, so this is a ceiling and not a stride - and 12 was a guess that made
# the thirteenth control in a row invisible while the table read as complete. A control that
# exists and cannot be seen is worse than one that is missing: the product then reports it
# could not find something that is right there. MAX_NODES still bounds the whole walk.
MAX_CHILDREN = 64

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


MAX_APPLICATIONS = 64
MAX_WINDOWS = 16


def applications(address: str) -> list[tuple[str, str]]:
    """Every application the accessibility bus knows, in the order it registered."""
    out: list[tuple[str, str]] = []
    for index in range(MAX_APPLICATIONS):
        child = _child(address, reader.REGISTRY, reader.REGISTRY_ROOT, index)
        if child is None:
            break
        out.append(child)
    return out


def active_window() -> tuple[int, str]:
    """The desktop's focused window and its title, or (0, "") when it cannot say.

    `_NET_ACTIVE_WINDOW` is what a window manager publishes and it names the client
    window, so its title is the application's own. A session with no window manager
    sets nothing, and the X input focus is the window itself there; under a window
    manager the input focus can be the frame, whose title is the same title.
    """
    try:
        from drishti._x11 import X11Error, open_display
    except Exception:
        return 0, ""
    try:
        display = open_display()
    except X11Error:
        return 0, ""
    try:
        candidates: list[int] = []
        published = display.prop_cardinals(display.root, "_NET_ACTIVE_WINDOW")
        if published:
            candidates.append(int(published[0]))
        candidates.append(int(display.focused()))
        for window in candidates:
            # 0 is None and 1 is PointerRoot, X's two answers for "no window": a
            # display with no window manager has published nothing and answers
            # XGetInputFocus with PointerRoot. Asking either one for a title is a
            # BadWindow X error, and ctypes' Xlib ends the process on an X error rather
            # than raising it, so a session without a window manager died here - the
            # whole brain, at the first instruction - instead of reading its tree.
            if window < 2:
                continue
            title = display.title(window)
            if title:
                return window, title
        return 0, ""
    except Exception:
        return 0, ""
    finally:
        display.close()


def _window_titles(address: str, app: tuple[str, str]) -> list[str]:
    """The names of an application's top-level windows, as the bus reports them."""
    titles: list[str] = []
    for index in range(MAX_WINDOWS):
        child = _child(address, app[0], app[1], index)
        if child is None:
            break
        name = _property(address, child[0], child[1], "Name")
        if isinstance(name, str) and name:
            titles.append(name)
    return titles


def _match(address: str, apps: list[tuple[str, str]], title: str) -> tuple[str, str] | None:
    """The application with a window of this title, when exactly one has one."""
    if not title:
        return None
    matches = [app for app in apps if title in _window_titles(address, app)]
    if len(matches) == 1:
        return matches[0]
    return None


def focused_application_exact() -> tuple[str, str] | None:
    """The focused application, or None when the desktop cannot say which it is.

    Nothing is guessed here: no match means None, so a caller that must not act on
    the wrong application can ask this and stop.
    """
    address = reader._address()
    if address is None:
        return None
    apps = applications(address)
    if not apps:
        return None
    _, title = active_window()
    return _match(address, apps, title)


def focused_application() -> tuple[str, str] | None:
    """The application the desktop has focused, as (bus name, path).

    This is the key a session's cache is held against: the bus name changes with the
    application, so a window that changed is a different key, and a cache cannot go on
    serving the previous application's tree under the new one's name.

    The focused application used to be child 0 of the registry root - the first
    application that registered, not the one in front. With one application on the
    desktop those are the same, which is why every test passed; with a window manager
    and a second application they are not, and a client that reads and clicks the first
    application's controls while the person looks at another is worse than one that
    does nothing at all. So the active window's title is matched against each
    application's own window titles (`ProcessId` is not served by every AT-SPI
    version, and this one does not serve it), and only when nothing matches does this
    answer at all when there is more than one application and no title matches: with
    one application the answer is not a choice, and with several it would be a guess,
    and a guess here reads and clicks another program's controls.
    """
    address = reader._address()
    if address is None:
        return None
    apps = applications(address)
    if not apps:
        return None
    _, title = active_window()
    found = _match(address, apps, title)
    if found is not None:
        return found
    if len(apps) == 1:
        # One application on the desktop is not a choice, so answering it is not a
        # guess. This is the bare-session case: Xvfb, a minimal desktop, or a window
        # manager that publishes no active window.
        return apps[0]
    # More than one application and no window whose title matches any of them. The
    # first registered application would be a guess, and a guess here reads and clicks
    # another program's controls - the confident-wrong-application failure this
    # function exists to end. No answer is the honest one: the caller says it cannot
    # tell which application is in front instead of acting on the wrong one.
    return None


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
        known = applications(address)
        if known:
            # The bus has applications and none of them is the one in front: more than
            # one is open and no window title matched. Saying so is the point - a person
            # who reads "I cannot tell which application you mean" learns something, and
            # a person whose click lands in another program learns to stop trusting the
            # product. This is a deliberate refusal, not a failure to read.
            from .reader import ReaderUnavailable

            raise ReaderUnavailable(
                "cannot tell which application is in front: the accessibility bus lists "
                f"{len(known)} applications and none of their windows carries the active "
                "window's title, so nothing was read and nothing will be clicked"
            )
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
                box = [int(value) for value in extents[0]]
            except (TypeError, ValueError):
                box = []
            # A control that is not on screen has no box, and AT-SPI says so with
            # INT_MIN coordinates - a hidden copy of a toolbar's buttons carries the
            # same name as the visible one, and handing both to the resolver turned
            # "press Save" into "two controls are called Save, which one?". No box
            # means not on screen, so it is not a candidate to press.
            if box and NO_EXTENTS not in box[:2] and box[2] > 0 and box[3] > 0:
                entry["rect"] = box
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
