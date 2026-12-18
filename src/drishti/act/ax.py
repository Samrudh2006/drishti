"""Accessibility (AX) helpers: the primitives a macOS tree read is built from.

Reading needs the Accessibility permission. Every call here fails soft - it answers
`None` or an empty list rather than raising - because the caller has to be able to say
"the tree could not be read" and carry on from pixels. The one place that must not
fail soft is `trusted()`: a session that is not trusted has to be refused in words,
not served an empty tree that looks like an empty screen.

What lives here is the OS call, not the vocabulary. `structure/ax_mac.py` walks the
tree and turns it into the numbered elements the model reads; this file only asks
ApplicationServices questions. `element_chain` and `press` are the older, point-based
helpers the brain still uses to describe what is under the cursor.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# Attribute names, spelled once. AXUIElementCopyAttributeValue takes the string.
ROLE = "AXRole"
SUBROLE = "AXSubrole"
TITLE = "AXTitle"
DESCRIPTION = "AXDescription"
PLACEHOLDER = "AXPlaceholderValue"
VALUE = "AXValue"
ENABLED = "AXEnabled"
CHILDREN = "AXChildren"
POSITION = "AXPosition"
SIZE = "AXSize"
FOCUSED = "AXFocused"
FOCUSED_UI_ELEMENT = "AXFocusedUIElement"
FOCUSED_WINDOW = "AXFocusedWindow"
FOCUSED_APPLICATION = "AXFocusedApplication"
PARENT = "AXParent"

# kAXValueCGPointType / kAXValueCGSizeType, from AXValue.h. Named because the module
# that defines them is only present on a Mac.
VALUE_POINT = 1
VALUE_SIZE = 2


def application_services() -> Any:
    """The ApplicationServices module, or None when this is not a Mac with pyobjc."""
    try:
        import ApplicationServices as AS
    except Exception:
        return None
    return AS


@dataclass
class AXElement:
    role: str = ""
    title: str = ""
    description: str = ""
    value: str = ""
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0
    ref: object = None

    def label(self) -> str:
        name = self.title or self.description or self.value
        name = (name or "").replace("\n", " ")[:60]
        return f"{self.role.removeprefix('AX') or 'element'} {name!r}".strip()


def _attr(AS: Any, elem: Any, name: str) -> Any:
    try:
        err, val = AS.AXUIElementCopyAttributeValue(elem, name, None)
    except Exception:
        return None
    return val if err == 0 else None


def attr(elem: Any, name: str) -> Any:
    """One attribute of one element, or None. The same call `_attr` makes, without
    the module argument, for the callers that are not holding one."""
    AS = application_services()
    if AS is None or elem is None:
        return None
    return _attr(AS, elem, name)


def text_attr(elem: Any, name: str) -> str:
    """An attribute as text: AX returns strings for most, numbers for a few."""
    value = attr(elem, name)
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return str(value)
    return ""


def _describe(AS: Any, elem: Any) -> AXElement:
    out = AXElement(ref=elem)
    for field, attribute in (
        ("role", ROLE),
        ("title", TITLE),
        ("description", DESCRIPTION),
        ("value", VALUE),
    ):
        v = _attr(AS, elem, attribute)
        if isinstance(v, (str, int, float)):
            setattr(out, field, str(v))
    pos = _attr(AS, elem, POSITION)
    size = _attr(AS, elem, SIZE)
    try:
        if pos is not None:
            ok, p = AS.AXValueGetValue(pos, VALUE_POINT, None)
            if ok:
                out.x, out.y = float(p.x), float(p.y)
        if size is not None:
            ok, s = AS.AXValueGetValue(size, VALUE_SIZE, None)
            if ok:
                out.w, out.h = float(s.width), float(s.height)
    except Exception:
        pass
    return out


def element_chain(gx: float, gy: float, depth: int = 4) -> list[AXElement]:
    """The element at a global point plus up to `depth` ancestors."""
    AS = application_services()
    if AS is None:
        return []
    try:
        system = AS.AXUIElementCreateSystemWide()
        err, elem = AS.AXUIElementCopyElementAtPosition(system, gx, gy, None)
    except Exception:
        return []
    if err != 0 or elem is None:
        return []
    chain = [_describe(AS, elem)]
    cur = elem
    for _ in range(depth):
        cur = _attr(AS, cur, PARENT)
        if cur is None:
            break
        d = _describe(AS, cur)
        if d.role in {"AXApplication"}:
            break
        chain.append(d)
    return chain


def perform(ref: Any, action: str = "AXPress") -> bool:
    """Ask an element to perform one of its own actions. True when AX accepted it.

    This is a real press of the control, not a click at its coordinates: it reaches a
    control another window is covering, and it is the same call VoiceOver makes.
    """
    AS = application_services()
    if AS is None or ref is None:
        return False
    try:
        return bool(AS.AXUIElementPerformAction(ref, action) == 0)
    except Exception:
        return False


def press(element: AXElement) -> bool:
    """AXPress the element (live mode only). True on success."""
    return perform(element.ref)


def is_trusted() -> bool:
    """Whether this process may read the accessibility tree at all."""
    AS = application_services()
    if AS is None:
        return False
    try:
        return bool(AS.AXIsProcessTrusted())
    except Exception:
        return False


# -- the tree, as elements rather than points ---------------------------------


def focused_application() -> Any:
    """The application the person is working in, or None.

    Asked of the system-wide element rather than of NSWorkspace, so this file needs
    no AppKit: `AXFocusedApplication` is the same answer the window server would give.
    """
    AS = application_services()
    if AS is None:
        return None
    try:
        system = AS.AXUIElementCreateSystemWide()
        err, app = AS.AXUIElementCopyAttributeValue(system, FOCUSED_APPLICATION, None)
    except Exception:
        return None
    return app if err == 0 else None


def application(pid: int) -> Any:
    """The AX element for a running process, or None.

    A window id from Quartz names an application by its pid; this is the bridge from
    that number to the AX tree, which is how a window found by CGWindowList is focused
    and read.
    """
    AS = application_services()
    if AS is None or pid <= 0:
        return None
    try:
        return AS.AXUIElementCreateApplication(pid)
    except Exception:
        return None


def windows(app: Any) -> list[Any]:
    """An application's windows, or an empty list."""
    got = attr(app, "AXWindows")
    if isinstance(got, (list, tuple)):
        return [window for window in got if window is not None]
    return []


def set_attribute(elem: Any, name: str, value: Any) -> bool:
    """Set one attribute, such as `AXFocusedWindow`. True when AX accepted it."""
    AS = application_services()
    if AS is None or elem is None:
        return False
    try:
        return bool(AS.AXUIElementSetAttributeValue(elem, name, value) == 0)
    except Exception:
        return False


def focused_window(app: Any) -> Any:
    """That application's front window, or None."""
    if app is None:
        return None
    return attr(app, FOCUSED_WINDOW)


def children(elem: Any) -> list[Any]:
    """An element's children, or an empty list. AX answers None for a leaf."""
    got = attr(elem, CHILDREN)
    if isinstance(got, (list, tuple)):
        return [child for child in got if child is not None]
    return []


def action_names(elem: Any) -> list[str]:
    """The actions this element says it supports, or an empty list.

    Unlike AT-SPI's `Action.GetActions`, which killed the application it was asked
    about, this call is answered from the element's own table and is safe per node.
    """
    AS = application_services()
    if AS is None or elem is None:
        return []
    try:
        err, names = AS.AXUIElementCopyActionNames(elem, None)
    except Exception:
        return []
    if err != 0 or not isinstance(names, (list, tuple)):
        return []
    return [str(name) for name in names]


def frame(elem: Any) -> tuple[float, float, float, float] | None:
    """Where the element is on screen, in points: (x, y, width, height)."""
    AS = application_services()
    if AS is None or elem is None:
        return None
    pos = attr(elem, POSITION)
    size = attr(elem, SIZE)
    if pos is None or size is None:
        return None
    try:
        ok_p, p = AS.AXValueGetValue(pos, VALUE_POINT, None)
        ok_s, s = AS.AXValueGetValue(size, VALUE_SIZE, None)
    except Exception:
        return None
    if not (ok_p and ok_s):
        return None
    return float(p.x), float(p.y), float(s.width), float(s.height)


def focused_text() -> str | None:
    """What the focused control shows, or None when it cannot be read.

    None means "not read" - no permission, nothing focused, a secure field - and the
    caller must treat it that way. An empty string is a reading: the field is there and
    holds nothing, which is how a caller tells "the window took nothing" from "I could
    not look". A secure field is never asked: `AXSecureTextField` is skipped by role
    before the value is requested, the same rule the Linux reader keeps.
    """
    AS = application_services()
    if AS is None:
        return None
    try:
        system = AS.AXUIElementCreateSystemWide()
        err, elem = AS.AXUIElementCopyAttributeValue(system, FOCUSED_UI_ELEMENT, None)
    except Exception:
        return None
    if err != 0 or elem is None:
        return None
    if text_attr(elem, ROLE) == "AXSecureTextField":
        return None
    value = attr(elem, VALUE)
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return str(value)
    return None
