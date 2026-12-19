"""What the key grammar does, pinned before we replace it.

Same shape as the command language's characterization: the module under test is
chosen in one place, so these tests run against the vendored module now and against
ours after the swap, unchanged.

The grammar decides what `press ctrl+t` means, so a change here is a change in every
plan the model writes. The platform branch is pinned on purpose: on Windows the key
called "delete" is forward delete, and that is not a detail anyone should rediscover
by shipping.
"""

from __future__ import annotations

import importlib
import os

import sys

import pytest

TARGET = os.environ.get("DRISHTI_KEYS_MODULE", "drishti.engine.keys")
keys = importlib.import_module(TARGET)


# The codes are the platform's, not a design choice: pin the anchors that other
# modules and the wire depend on, not all sixty.
@pytest.mark.parametrize(
    "name,code",
    [("a", 0), ("t", 17), ("0", 29), ("return", 36), ("tab", 48), ("space", 49), ("escape", 53), ("f1", 122), ("left", 123)],
)
def test_the_anchors_of_the_key_table_do_not_move(name: str, code: int) -> None:
    assert keys.KEY_CODES[name] == code


@pytest.mark.parametrize(
    "written,canonical",
    [
        ("a", "a"),
        ("A", "a"),
        (" t ", "t"),
        ("enter", "return"),
        ("ret", "return"),
        ("↩", "return"),
        ("esc", "escape"),
        ("backspace", "delete"),
        ("del", "forwarddelete"),
        ("pgup", "pageup"),
        ("pgdn", "pagedown"),
        ("arrowleft", "left"),
        ("arrowdown", "down"),
        ("spacebar", "space"),
        ("minus", "-"),
        ("plus", "+"),
        ("period", "."),
        ("command", "cmd"),
        ("meta", "cmd"),
        ("super", "cmd"),
        ("win", "cmd"),
        ("⌘", "cmd"),
        ("⇧", "shift"),
        # The function keys are names, not codes: the table stops at F12 because
        # macOS does, and the grammar accepts the whole range on every platform.
        ("f5", "f5"),
        ("F13", "f13"),
        ("f24", "f24"),
    ],
)
def test_a_key_is_named_the_way_the_grammar_names_it(written: str, canonical: str) -> None:
    assert keys.normalize_key(written) == canonical


@pytest.mark.parametrize("written", ["", "   ", "nosuchkey", "f99", "control+"])
def test_a_key_that_is_not_a_key_is_none(written: str) -> None:
    assert keys.normalize_key(written) is None


def test_on_windows_the_delete_key_is_forward_delete() -> None:
    """Backspace stays backspace; the key labelled Delete deletes forwards.

    The platform asked is the client's, not the brain's: monkeypatching
    sys.platform no longer moves this, because a Linux brain driving a Windows
    client has to read "delete" the Windows way.
    """
    keys.declare_platform("windows")
    try:
        assert keys.normalize_key("delete") == "forwarddelete"
        assert keys.normalize_key("backspace") == "delete"
    finally:
        keys.declare_platform(None)
    # Undeclared reads the brain's own OS, so the answer differs by the box.
    assert keys.normalize_key("delete") == ("forwarddelete" if sys.platform == "win32" else "delete")


@pytest.mark.parametrize(
    "written,combo",
    [
        ("ctrl+t", ["control", "t"]),  # "ctrl" is an alias for the control modifier
        ("cmd + shift + t", ["cmd", "shift", "t"]),
        ("cmd++", ["cmd", "+"]),
        ("return", ["return"]),
        ("cmd+Space", ["cmd", "space"]),
        ("ctrl+f13", ["control", "f13"]),
    ],
)
def test_a_combination_is_split_into_its_keys(written: str, combo: list[str]) -> None:
    assert keys.parse_combo(written) == combo


@pytest.mark.parametrize("written", ["+", "", "cmd+", "cmd+nosuchkey", "a++b"])
def test_a_combination_with_a_key_that_is_not_a_key_is_none(written: str) -> None:
    assert keys.parse_combo(written) is None


def test_the_modifier_flags_are_the_platform_bits() -> None:
    assert keys.flags_for(["cmd"]) == 0x00100000
    assert keys.flags_for(["cmd", "shift"]) == 0x00100000 | 0x00020000
    assert keys.flags_for(["a"]) == 0
    assert keys.flags_for(set()) == 0


def test_the_modifier_names_are_exactly_the_ones_that_carry_a_flag() -> None:
    assert keys.MODIFIERS == frozenset(keys.MODIFIER_FLAGS)
    for name in ("cmd", "shift", "control", "option", "fn"):
        assert name in keys.MODIFIERS
    assert "t" not in keys.MODIFIERS
