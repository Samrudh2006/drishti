"""Every spelling that reaches a delete key asks, because the consequence is the same.

Measured on the tree before this change: `press delete` asked once and `press backspace`
asked nobody, even though `engine/keys.ALIASES` maps `backspace` to `delete`, so the gate
was comparing the same key both times. The ask came from the offline risk scorer, which
reads the words in the line: "delete" is in its vocabulary and "backspace" is not. A word
list deciding whether a person is asked is the same shape as the recovery that pressed
Backspace with no gate - the answer came from the text rather than from the keys.

THE TWO MAPS STAY SEPARATE, and this file holds both facts rather than one:

* `engine/keys.ALIASES` is the gate's reading of what a line names, and `act/windows.py`
  is what the executor presses. They keep Backspace and Delete apart because they are
  different physical keys: measured, the executor presses 0x08 for `backspace` and `delete`
  and 0x2E for `forwarddelete`. On Windows the parser rewrites a line's `delete` to
  `forwarddelete` first, because that is the key a Windows user means by the word.
* What both keys share is the consequence, and that is what `gate_rules.DESTRUCTIVE_KEYS`
  answers. It is a set of spellings on purpose: the gate must not depend on either map
  staying the way it is today, and collapsing the two maps into one would press the wrong
  key.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.act.windows import VK_NAMES as WINDOWS_KEYS
from drishti.engine.keys import ALIASES
from drishti.engine.commands import Command
from drishti.engine.safety import SafetyGate
from drishti.engine.types import Frame

JPEG = b"\xff\xd8\xff\xd9"


def asks(keys: list[str]) -> int:
    """How many times a bare `press` of these keys asks a person."""
    gate = SafetyGate(decider=None, live=True)
    asked: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        asked.append(cmd.raw)
        gate.confirm_how = "terminal"
        return True

    gate.confirm = hook
    cmd = Command(verb="press", args={"keys": list(keys)}, raw="press " + "+".join(keys))
    asyncio.run(gate.check(cmd, Frame(jpeg=JPEG, width=320, height=200, t=0.0), targets=[]))
    return len(asked)


def test_every_delete_spelling_asks_once() -> None:
    """Mutation: read one raw token instead of the set and `backspace` and `del` read 0.

    Red on the tree before this change for `backspace`, `del`, `forwarddelete` and
    `bksp`; `delete` already asked, which is what made the gap invisible.
    """
    for keys in ("backspace", "delete", "del", "forwarddelete", "bksp"):
        assert asks([keys]) == 1, keys


def test_a_shifted_delete_asks_however_it_is_spelled() -> None:
    """The asymmetry closes: `shift+delete` asked through CONFIRM_COMBOS, `shift+del` did not.

    Mutation: consult the set only for a bare press and the shifted spelling reads 0.
    """
    for keys in (["shift", "delete"], ["shift", "del"], ["shift", "forwarddelete"], ["shift", "backspace"]):
        assert asks(keys) == 1, keys


def test_a_chord_that_deletes_nothing_does_not_ask() -> None:
    """Mutation: match any modifier-plus-key and `ctrl+a` asks, which would be noise."""
    for keys in (["ctrl", "a"], ["ctrl", "z"], ["tab"], ["escape"]):
        assert asks(keys) == 0, keys


def test_the_executor_presses_the_key_the_line_named() -> None:
    """The measurement behind the split: the two keys are two keys at the wire.

    `backspace` and `delete` are the backward one, `forwarddelete` is the forward one,
    which is what the parser produces for a Windows line's `delete`.
    """
    # The gate's spellings, and the executor's names for the keys they reach.
    assert ALIASES["backspace"] == "delete"
    assert ALIASES["del"] == "forwarddelete"
    assert WINDOWS_KEYS["delete"] == 0x08  # the key that rubs out backwards
    assert WINDOWS_KEYS["forwarddelete"] == 0x2E  # the key labelled Delete
