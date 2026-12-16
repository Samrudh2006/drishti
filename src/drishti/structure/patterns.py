"""Which way to act on an element, and whether that way moves the pointer.

An element can be acted on two ways. Through its UI Automation pattern, which
tells the control itself to do the thing - Invoke on a button, SetValue on a
field, Select on a list item - and never touches the mouse. Or by sending a click
to its coordinates, which moves the system pointer and always works.

The patterns are better when they are there and wrong when they are assumed. A
control may expose a pattern and refuse it while disabled, a field may expose
SetValue and be read-only, and a search box may accept SetValue and never run its
search because it only listens for keystrokes. So this module reads what the
control actually offers, decides, and says why - and every decision carries
whether the pointer has to move, so nothing upstream can claim it did not.

Nothing here touches Windows: the caller probes the control for the patterns it
supports and passes the names in. That is what makes the decision testable on a
machine with no desktop.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

# The pattern names the reader reports, in the order it should trust them.
PATTERNS = ("invoke", "value", "selectionitem", "toggle", "expand")

# Roles whose SetValue is the whole interaction, and roles that only listen for
# keystrokes and so need a Return after the value is set.
_FIELD_ROLES = frozenset({"edit", "document", "combobox", "spinner", "text"})
_PRESSABLE_ROLES = frozenset({"button", "splitbutton", "hyperlink", "menuitem", "pane", "group"})
_SELECTABLE_ROLES = frozenset({"listitem", "tab", "radio", "option", "treeitem", "menuitem"})
_TOGGLE_ROLES = frozenset({"checkbox", "switch", "togglebutton"})


@dataclass(frozen=True)
class Plan:
    """How to act, and what it costs the pointer.

    `action` is also the label: it is what gets recorded against the step so the
    count of actions that still need the cursor is a measurement rather than a
    claim. `cursor` says whether the pointer moves for this path.
    """

    action: str  # invoke | set_value | select | toggle | expand | click | type | refuse
    cursor: bool
    why: str
    pattern: str | None = None
    follow_up: str | None = None  # a keystroke the value needs, never a pointer move


def _click(why: str) -> Plan:
    return Plan(action="click", cursor=True, why=why)


def choose_press(role: str, patterns: Iterable[str], *, disabled: bool = False) -> Plan:
    """How to press this element: a pattern when one fits, a click when none does.

    The order is deliberate. Invoke first, because a button that offers it is
    asking to be pressed that way. Then selection, then toggle, then expand, then
    a click, which always works and always moves the pointer.
    """
    offered = {name for name in patterns if name in PATTERNS}
    if disabled:
        return Plan(action="refuse", cursor=False, why="the control is disabled")
    if role in _PRESSABLE_ROLES and "invoke" in offered:
        return Plan(action="invoke", cursor=False, why=f"invoke pattern on a {role}", pattern="invoke")
    if role in _SELECTABLE_ROLES and "selectionitem" in offered:
        return Plan(
            action="select", cursor=False, why=f"selection pattern on a {role}", pattern="selectionitem"
        )
    if role in _TOGGLE_ROLES and "toggle" in offered:
        return Plan(action="toggle", cursor=False, why=f"toggle pattern on a {role}", pattern="toggle")
    if "expand" in offered and role in {"combobox", "treeitem", "splitbutton"}:
        return Plan(action="expand", cursor=False, why=f"expand pattern on a {role}", pattern="expand")
    if "invoke" in offered:
        # A role we did not expect still offered Invoke: trust the control over the
        # role table, because the control is the thing that will do the work.
        return Plan(action="invoke", cursor=False, why=f"invoke pattern on an unexpected {role}", pattern="invoke")
    return _click(f"no usable pattern on a {role}")


def choose_type(
    role: str, patterns: Iterable[str], *, disabled: bool = False, readonly: bool = False, needs_return: bool = False
) -> Plan:
    """How to put text in this element: SetValue when it is honest, keys otherwise.

    SetValue does not type. A search box that only listens for keystrokes will sit
    there with the text in it and never run the search, which is why the caller can
    ask for a Return afterwards - a keystroke, so the pointer still does not move.
    """
    offered = {name for name in patterns if name in PATTERNS}
    if disabled:
        return Plan(action="refuse", cursor=False, why="the control is disabled")
    if readonly:
        # Neither path types into a read-only field. Saying so is better than
        # sending keys that the control will ignore and reporting success.
        return Plan(action="refuse", cursor=False, why=f"a read-only {role} cannot be typed into")
    if "value" in offered and role in _FIELD_ROLES:
        return Plan(
            action="set_value",
            cursor=False,
            why=f"value pattern on a {role}",
            pattern="value",
            follow_up="return" if needs_return else None,
        )
    if "value" in offered:
        # The control offers a value and the role table did not expect it: take the
        # pattern, and let the caller ask for a Return if the app needs keystrokes.
        return Plan(
            action="set_value",
            cursor=False,
            why=f"value pattern on an unexpected {role}",
            pattern="value",
            follow_up="return" if needs_return else None,
        )
    return Plan(action="type", cursor=True, why=f"no value pattern on a {role}: keys at the element")


def needs_cursor(plans: Iterable[Plan]) -> int:
    """How many of these plans move the pointer. The honest count for a report."""
    return sum(1 for plan in plans if plan.cursor)
