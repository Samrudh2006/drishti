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
import os
import sys
import time
from typing import Any, Iterable

from .elements import Element, Rect, ROLE_ACTIONS, dump, without_its_own_id
from .reader_worker import Worker

# A breadcrumb for the one failure this module cannot catch. A UIA call on a window that has
# gone faults with an access violation, which is not an exception: no `except` sees it and
# faulthandler writes nothing, so the shard process simply disappears with 0xC0000005 and the
# journal stops mid-test (runs 50869089633, 50873491299, 50881934424). This writes the call
# about to be made to a file and flushes it before the call, so the last line that survives is
# the call that killed the process. Off unless DRISHTI_UIA_BREADCRUMB names a file.
BREADCRUMB_ENV = "DRISHTI_UIA_BREADCRUMB"


def breadcrumb(what: str) -> None:
    """Record the call about to be made, before it can take the process with it."""
    path = os.environ.get(BREADCRUMB_ENV)
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{time.time():.3f} pid={os.getpid()} {what}\n")
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:
        return


# How deep a walk goes, and how many elements it may return in total.
#
# Chrome/Edge place the page document node at depth 7 (verified on run 50618960799
# and on a real Windows 11 laptop with Drishti 0.2.0: 42 elements, deepest at 8,
# zero page text). Raising MAX_DEPTH to 16 reaches inside the DOM while MAX_ELEMENTS
# still bounds total walk work at 400 nodes.
MAX_DEPTH = 16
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


class UiaTimeout(RuntimeError):
    """The window stopped answering inside the budget.

    Raised instead of returning the part of the tree that did arrive: a partial
    list is still a list of elements, and acting on it would be acting on a
    window whose shape we only half know.
    """


def role_for(control_type_name: str) -> str:
    """`ButtonControl` -> `button`; anything unknown stays a pane."""
    name = (control_type_name or "").strip()
    if name.endswith("Control"):
        name = name[: -len("Control")]
    key = name.lower()
    return _ROLE_FIXUPS.get(key, key or "pane")


# Where a control's words can be, in the order a person's own words are likely to be
# there. `Name` is the label; `HelpText` is the tooltip or the label bound to the
# control, which some frameworks (Java, Qt, older WinForms) fill when `Name` is empty;
# `AutomationId` is a developer's handle, the last resort because it is rarely what the
# person said. Tk 8.6 fills none of the three, and that is a fact about the toolkit
# rather than about this reader: its widgets are in the tree with correct boxes and no
# words at all (win/tkWinX.c has no WM_GETOBJECT and no IAccessible).
NAME_PROPERTIES = (
    ("Name", "CachedName"),
    ("HelpText", "CachedHelpText"),
    ("AutomationId", "CachedAutomationId"),
)

CACHED_PROPERTIES = (
    "CachedName",
    "CachedControlTypeName",
    "CachedAutomationId",
    "CachedIsEnabled",
    "CachedIsOffscreen",
    "CachedBoundingRectangle",
)


def _prop(control: Any, live: str, cached: str, default: Any = None, *, use_cache: bool) -> Any:
    """One property, from the cache when it was read in bulk, else live.

    Reading a property live is a cross-process call per property per element,
    which is what makes a naive walk slow on a big window; a cache request
    fetches them for the whole subtree in one go. A control that has no cached
    property of that name falls back to the live one, so a client that does not
    support caching still reads.
    """
    if use_cache:
        value = getattr(control, cached, None)
        if value is not None:
            return value
    return getattr(control, live, default)


# True only inside the element helper process, set by `win_helper` when it starts.
#
# A UIA call on a window that has gone faults: `ControlFromHandle` raised an access
# violation on the Windows runner and took the whole run with it at 17%. A native fault is
# not an exception, so no `except` catches it and no check makes the call safe - the only
# thing that does is running it where a fault kills a child instead of the session. The
# helper is that place, and everything outside it asks the helper rather than building a
# control of its own.
IN_THE_HELPER = False


class UiaReader:
    """One read of the tree, capped in depth and size so it stays fast.

    `cache=True` asks the client for a cache request and reads the whole subtree
    from it when the client supports one: one bulk fetch instead of a property
    call per element. `timeout_s` runs the walk on its own thread and gives up on
    a window that stops answering, which is the other way a read of a real app
    hangs - a modal dialog, a debugger break, an app mid-crash. Both default to
    the behaviour this reader had before: live properties, no timeout.
    """

    def __init__(
        self,
        auto: Any = None,
        *,
        max_depth: int = MAX_DEPTH,
        max_elements: int = MAX_ELEMENTS,
        cache: bool = True,
        timeout_s: float | None = None,
    ) -> None:
        self._auto = auto
        self.max_depth = max(1, int(max_depth))
        self.max_elements = max(1, int(max_elements))
        self.skipped = 0
        self.errors = 0
        # How many elements the walk kept that have no words at all. A window can publish
        # structure and no names (every Tk 8.6 widget), and the caller needs the number to
        # say that instead of guessing the control is absent.
        self.unnamed = 0
        self.cache = cache
        self.timeout_s = timeout_s
        self.cached_read = False
        self.timed_out = False
        self._deadline: float | None = None
        self._worker = Worker(name="uia-read")

    def close(self) -> None:
        """Stop the reader's worker thread.

        The reader owns the worker, so it is the reader that ends it: a worker with
        nothing to do waits on its queue for ever, and a session that is finished with
        the screen should not leave one behind. Safe to call twice.
        """
        self._worker.stop()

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
        """The window to read: the foreground one, or the first whose title matches.

        A window the compositor is hiding is skipped when a title is what is being
        matched: a window on another virtual desktop, or a suspended app, reports
        itself visible, has a full tree, and is drawn nowhere. Reading it costs a
        walk and acting on it lands the click on whatever is really there.

        This runs in the element helper and nowhere else. Outside it the answer is a
        refusal, because the call below is the one that faulted: `ControlFromHandle` on a
        window that had gone raised an access violation on the Windows runner and killed
        the run at 17%. `reader.read_elements` asks the helper for the same read, and a
        fault there costs a child process.
        """
        if not IN_THE_HELPER and sys.platform == "win32" and self._auto is None:
            raise UiaUnavailable(
                "the window lookup runs in the element helper process, not here: a UIA call on a "
                "window that has gone faults instead of raising, and a fault in this process ends "
                "the session. Ask the helper through drishti.structure.reader.read_elements."
            )
        auto = self.auto()
        if not title_contains:
            breadcrumb("GetForegroundControl")
            return auto.GetForegroundControl()
        # The handle comes from user32, then UI Automation is asked for that window.
        # This used to walk `GetRootControl().GetChildren()` and match on Name, and that
        # walk is what crashed the Windows lane with an access violation - the dump's
        # current thread sits in uiautomation.GetNextSiblingControl inside GetChildren,
        # called from this function, while a window was being created. A native fault is
        # not an exception and no `except` catches it, so the fix is not to make the call:
        # EnumWindows already lists the top-level windows with their handles, and
        # `ControlFromHandle` is the same call `GetForegroundControl` makes rather than a
        # new hazard. It is also cheaper: no tree walk to find a window we already know.
        from .win_windows import _load, _title, list_windows

        # The title comes from user32, not from UI Automation's `CurrentName`, because a
        # window can be titled by user32 and publish no name at all. That is not a corner
        # case: the Windows click check asked for "Notepad", the window was there and the
        # check's own rectangle lookup found it seconds later, and this function returned
        # nothing because UIA's name for it was empty. The person who says "type in
        # Notepad" gets the same empty answer.
        #
        # `_title` is the one read in this tree that has been narrowed twice after two
        # aborts, and it still cannot be made safe in a process we care about: it asks the
        # window's message queue and a handle that has gone faults. That is why this runs
        # only in the helper (see IN_THE_HELPER): the fault kills a child and the caller
        # gets ReaderDied. If this reintroduces a fault, that is the next thing to look at.
        api = _load("user32")
        for found in list_windows(titles=False):
            breadcrumb(f"title hwnd={found.hwnd:#x}")
            try:
                title = _title(api, found.hwnd)
            except Exception:
                continue
            if title_contains.lower() not in title.lower():
                continue
            breadcrumb(f"ControlFromHandle hwnd={found.hwnd:#x}")
            try:
                return auto.ControlFromHandle(found.hwnd)
            except Exception:
                continue
        raise UiaUnavailable(f"no window title contains {title_contains!r}")

    # -- one window's name -------------------------------------------------

    @staticmethod
    def window_name(hwnd: int, auto: Any = None) -> str:
        """A window's name, asked of UI Automation rather than of the window.

        `GetWindowTextW` and `SendMessageTimeoutW` both fault in this process when the
        handle has gone - an access violation, which no `except` sees - and the Windows
        lane aborted inside the second of those twice. UI Automation answers a dead window
        with an error instead, so a window that has gone costs its name and not the run.
        """
        if auto is None:
            return ""
        try:
            breadcrumb(f"ControlFromHandle hwnd={hwnd:#x} (window)")
            element = auto.ControlFromHandle(hwnd)
            return str(getattr(element, "CurrentName", "") or "")
        except Exception:
            return ""

    # -- the walk ----------------------------------------------------------

    def read(self, root: Any = None) -> list[Element]:
        self.skipped = 0
        self.errors = 0
        self.unnamed = 0
        self.timed_out = False
        self.cached_read = False
        if self.timeout_s is None:
            return self._read(root)
        return self._read_with_deadline(root)

    def _read(self, root: Any) -> list[Element]:
        self._deadline = None if self.timeout_s is None else time.monotonic() + self.timeout_s
        start = self._start(root)
        found: list[Element] = []
        self._walk(start, depth=0, out=found)
        return found

    def _read_with_deadline(self, root: Any) -> list[Element]:
        """Run the walk off this thread, and stop waiting on it at the deadline.

        The whole read is inside the deadline, not only the walk: `_read` asks for the
        window itself when no root was given, and asking for the foreground window is
        the call that hangs - `GetForegroundControl` inside a provider that never
        answers. A deadline around the walk alone would wait for ever on the step
        before it.

        One worker per reader, reused. A daemon thread per read was the old shape: one
        abandoned thread is the price of a provider that hangs once, but a provider that
        hangs every time paid it on every read until the process died. The worker
        answers "degraded" inside its own window, and that is a timeout too, from the
        caller's side.
        """
        outcome = self._worker.submit(lambda: self._read(root), float(self.timeout_s or 0.0))
        if outcome.state in ("timeout", "degraded", "busy"):
            self.timed_out = True
            raise UiaTimeout(f"the window did not answer within {float(self.timeout_s or 0.0):.2f}s")
        if outcome.state == "error" and isinstance(outcome.error, BaseException):
            raise outcome.error
        elements = outcome.value
        return list(elements) if isinstance(elements, list) else []

    def _start(self, root: Any) -> Any:
        window = self.window() if root is None else root
        if not self.cache or window is None:
            return window
        # Only a window has a handle to build a cache from: a control handed in
        # from the middle of a tree is read live, which is what its caller wanted.
        cached = self._cached_root(window)
        return window if cached is None else cached

    def _cached_root(self, window: Any) -> Any:
        """The same window, read through one cache request for the whole subtree.

        A cache request is one cross-process fetch instead of a property call per
        element. It needs the window's handle and a client that supports it; when
        either is missing the live walk happens as it always did, so this can only
        make a read cheaper, never break one.
        """
        auto = self._auto
        if auto is None:
            return None
        hwnd = getattr(window, "NativeWindowHandle", None)
        make = getattr(auto, "CreateCacheRequest", None)
        from_handle = getattr(auto, "ElementFromHandleBuildCache", None)
        if not hwnd or make is None or from_handle is None:
            return None
        try:
            request = make()
            for cached in CACHED_PROPERTIES:
                add = getattr(request, "Add" + cached[len("Cached") :], None)
                if add is not None:
                    add()
            root = from_handle(hwnd, request)
        except Exception:
            self.errors += 1
            return None
        if root is None:
            return None
        self.cached_read = True
        return root

    def _walk(self, control: Any, *, depth: int, out: list[Element]) -> None:
        if len(out) >= self.max_elements or depth > self.max_depth:
            self.skipped += 1
            return
        if self._deadline is not None and time.monotonic() > self._deadline:
            self.timed_out = True
            raise UiaTimeout(f"the walk passed its {self.timeout_s:.2f}s budget at {len(out)} elements")
        try:
            element = self._element(control, depth)
            children = self._children(control)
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

    def _children(self, control: Any) -> list[Any]:
        """Children from the cache when the subtree was read in bulk."""
        if self.cached_read:
            cached = getattr(control, "GetCachedChildren", None)
            if cached is not None:
                # Breadcrumbed like the live call: it is a UI Automation call into another
                # process and it can fault the same way, and a walk that died here used to
                # leave the last line in the file from some earlier walk of another process.
                breadcrumb(f"GetCachedChildren {type(control).__name__}")
                return list(cached() or [])
        breadcrumb(f"GetChildren {type(control).__name__}")
        return list(control.GetChildren() or [])

    def _name_from(self, control: Any) -> tuple[str, str]:
        """The control's words and which property gave them.

        The source matters to one caller: a name that came from the Name property and is
        the control's own id read back is not a name, while a name that came from the id
        because Name and HelpText were both empty is this reader's own last-resort fallback
        and is deliberate ("a developer's handle is still a word to address the control
        by"). Comparing the strings alone cannot tell those two apart, so the property is
        returned with the value.
        """
        for live, cached in NAME_PROPERTIES:
            try:
                value = str(_prop(control, live, cached, "", use_cache=self.cached_read) or "").strip()
            except Exception:
                # One property a provider refuses is not the whole element.
                continue
            if value:
                return value, live
        return "", ""

    def _name(self, control: Any) -> str:
        """The control's words, from the first property that carries any.

        Empty is a real answer, and a window can publish nothing but empty answers:
        every Tk 8.6 widget is in the tree with a correct box and no name, no automation
        id and no help text, so "click Save" cannot resolve in such a window for any
        client. What this reader can do is say so - `unnamed` counts the elements left
        with no words - so the caller says "this window publishes no names" instead of
        "the control you named is not on the screen", which is a different and untrue
        sentence.
        """
        for live, cached in NAME_PROPERTIES:
            try:
                value = str(_prop(control, live, cached, "", use_cache=self.cached_read) or "").strip()
            except Exception:
                # One property a provider refuses is not the whole element.
                continue
            if value:
                return value
        return ""

    def _element(self, control: Any, depth: int) -> Element | None:
        # Every property below is a UI Automation call, and they are where a walk spends
        # most of its time. None of them was breadcrumbed, so a fault in one of them left
        # the file's last line from an earlier call in another process - which is exactly
        # how shard 4's abort read: a walk in flight, and a breadcrumb that named a pid the
        # journal never had. One line per element is cheap; the fault is not.
        breadcrumb(f"properties {type(control).__name__}")
        try:
            role = role_for(
                str(_prop(control, "ControlTypeName", "CachedControlTypeName", "", use_cache=self.cached_read) or "")
            )
            name, named_from = self._name_from(control)
            eid = str(_prop(control, "AutomationId", "CachedAutomationId", "", use_cache=self.cached_read) or "")
            # A captionless Win32 control comes back with its control id as its Name, and
            # for a standard control that id is the AutomationId too: the same string
            # twice, once as the thing to say and once as the thing it is. Saying it is
            # worse than saying nothing, because it reads as information. The id stays on
            # the element, where the gate reads it for the risk words.
            # Only when the Name property is where it came from. A control whose Name and
            # HelpText are both empty is named from its AutomationId by this reader on
            # purpose, and that fallback stays: "a developer's handle is still a word to
            # address the control by" is a test this change may not break.
            if named_from == "Name":
                name = without_its_own_id(name, eid)
            enabled = bool(_prop(control, "IsEnabled", "CachedIsEnabled", True, use_cache=self.cached_read))
            offscreen = bool(_prop(control, "IsOffscreen", "CachedIsOffscreen", False, use_cache=self.cached_read))
            rect = _rect_of(control, use_cache=self.cached_read)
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
        if not name:
            self.unnamed += 1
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
        payload["unnamed"] = self.unnamed
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        return {
            "elements": len(elements),
            "skipped": self.skipped,
            "errors": self.errors,
            "unnamed": self.unnamed,
            "path": path,
        }


def _cloaked(window: Any) -> bool:
    """Whether the compositor is hiding this window. Never raises."""
    try:
        hwnd = int(getattr(window, "NativeWindowHandle", 0) or 0)
    except Exception:
        return False
    if not hwnd:
        return False
    from .win_windows import is_cloaked

    return is_cloaked(hwnd)


def _rect_of(control: Any, *, use_cache: bool = False) -> Rect | None:
    raw = _prop(control, "BoundingRectangle", "CachedBoundingRectangle", use_cache=use_cache)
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


def focused_value(auto: Any = None) -> str | None:
    """What the focused control holds, or None when nothing could read it.

    Asked of the helper process when no automation object was handed in: reading another
    program's focused control is the same cross-process call the element walk was moved
    out of this process for (`structure/reader_process.py` says why). A caller that passes
    its own client - every test - is answered here, where the fake control is.

    The probe a locally typed line needs. `DesktopActor.read_text` is not it: that
    sends WM_GETTEXT to a classic edit control inside a window this process opened,
    so it answers for the easy cases and silently returns nothing for a browser, an
    Electron app or a modern control - which are the cases where a read-back matters.

    None is the answer for every "cannot tell": no UI Automation on this machine, no
    focused control, a control with no value pattern, a value pattern that refuses.
    None means not observed, and the caller must not read it as an empty field. A
    control that does not tell us what it holds is not a failure; it is silence.
    """
    if auto is None and sys.platform == "win32":
        from .reader import focused_value_now

        return focused_value_now()
    return _focused_value_here(auto)


def _focused_value_here(auto: Any = None) -> str | None:
    """`focused_value` in this process, for the helper that runs it and for a fake client.

    Kept apart from the public name so the helper can call the real read without asking
    itself over the pipe it is answering on.
    """
    try:
        if auto is None:
            auto = UiaReader().auto()
        control = auto.GetFocusedControl()
        if control is None:
            return None
        pattern = control.GetValuePattern()
        value = pattern.Value
        return value if isinstance(value, str) else None
    except Exception:
        return None


def read_elements(auto: Any = None, *, title_contains: str = "", max_depth: int = MAX_DEPTH) -> list[Element]:
    """Convenience: read one window's tree with a fresh reader.

    Outside the helper this asks the helper instead of building a control here, because
    the first thing the in-process path does is look a window up by handle and that call
    faults on a window that has gone. `auto` is answered here: a fake control cannot cross
    a process boundary, and a test that passes one is testing the walk's own rules.
    """
    if auto is None and not IN_THE_HELPER and sys.platform == "win32":
        from .reader import read_elements as read_via_helper

        return read_via_helper(None, title_contains=title_contains, max_depth=max_depth)
    reader = UiaReader(auto, max_depth=max_depth)
    # The title is honoured whether or not an automation object was handed in. It used to
    # be read only in the branch where `auto` was given, so a caller that named a window
    # and let the reader find UI Automation itself was silently handed the window in front
    # instead - which is what tests/test_elements_windows.py has been getting on the
    # Windows runner: the hosted agent's own window, read by a test that asked for its own.
    # `window("")` is the foreground window, so this changes nothing for the callers that
    # name no window.
    return reader.read(reader.window(title_contains))


def invoke(control: Any) -> tuple[bool, str]:
    """Ask a control to press itself, the way an accessibility client does.

    `InvokePattern` is the call a control publishes for exactly this: no pointer, no keys,
    no injected events, nothing taken from the person. Returns whether it was invoked, and
    why not when it was not - a control that publishes no pattern is an answer, not a fault.
    """
    try:
        pattern = control.GetInvokePattern()
    except Exception as exc:
        return False, f"the control publishes no invoke pattern ({type(exc).__name__}: {exc})"
    if pattern is None:
        return False, "the control publishes no invoke pattern"
    try:
        pattern.Invoke()
    except Exception as exc:
        return False, f"the control refused the invoke ({type(exc).__name__}: {exc})"
    return True, ""


def invoke_named(auto: Any, name: str, *, title_contains: str = "") -> tuple[bool, str]:
    """Invoke the first control in a window whose name is `name`, by its own pattern.

    The walk is the reader's own, so the control found here is the control the table
    named. A window with no such control is an answer, and the caller falls back to the
    pointer or refuses - it never guesses which control was meant.
    """
    wanted = (name or "").strip().casefold()
    if not wanted:
        return False, "no name was given"
    reader = UiaReader(auto)
    try:
        root = reader.window(title_contains)
    except UiaUnavailable as exc:
        return False, str(exc)
    queue: list[Any] = [root]
    seen = 0
    while queue and seen < MAX_ELEMENTS:
        control = queue.pop(0)
        seen += 1
        try:
            current = str(_prop(control, "Name", "CachedName", "", use_cache=False) or "").strip()
        except Exception:
            current = ""
        if current.casefold() == wanted:
            return invoke(control)
        try:
            breadcrumb(f"GetChildren {type(control).__name__} (walk)")
            queue.extend(list(control.GetChildren() or []))
        except Exception:
            continue
    return False, f"no control named {name!r} in the window"


def invoke_at_point(x: int, y: int, *, auto: Any = None) -> tuple[bool, str]:
    """Ask the control under a screen point to press itself.

    A line names a control by its box, so the box is where the invoke is aimed: no name
    to match against, and no foreground window to guess at. This is what replaces a
    posted mouse message - a WinForms control turns one into nothing, which is how a
    press that the log called "sent" left the app's own counter at zero - while
    InvokePattern is the call the control publishes for exactly this: no pointer, no
    keys, nothing taken from the person.

    A control that publishes no pattern is an answer, not a fault. The caller falls back
    to the pointer and says which route it took.
    """
    if not IN_THE_HELPER and sys.platform == "win32" and auto is None:
        raise UiaUnavailable(
            "the point lookup runs in the element helper process, not here: a UIA call on a "
            "control that has gone faults instead of raising, and a fault in this process ends "
            "the session. Ask the helper through drishti.structure.reader.invoke_at_point."
        )
    reader = UiaReader(auto)
    client = reader.auto()
    # The point lookup has two spellings in the wild, and this asked for one of them. The
    # `uiautomation` package - which is what `UiaReader.auto()` returns on Windows - names
    # it `ControlFromPoint`; run 51035529760 fell back to the pointer on every press with
    # "this UI Automation client cannot read a control at a point", because the name it
    # looked for was not there. Ask for both, in order, and let the breadcrumb say which
    # one answered so a log can never leave the spelling to be guessed.
    lookup = None
    for name in ("ElementFromPoint", "ControlFromPoint"):
        candidate = getattr(client, name, None)
        if callable(candidate):
            lookup = candidate
            break
    if lookup is None:
        return False, "this UI Automation client cannot read a control at a point"
    try:
        breadcrumb(f"{name} {int(x)},{int(y)}")
        control = lookup(int(x), int(y))
    except Exception as exc:
        return False, f"nothing could be read at ({x}, {y}) ({type(exc).__name__}: {exc})"
    if control is None:
        return False, f"no control is at ({x}, {y})"
    return invoke(control)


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
