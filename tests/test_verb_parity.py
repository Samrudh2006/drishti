"""Every verb the model can write, through both parsers, asserted rather than tabulated.

The replacement engine dropped four guarantees quietly (`press #N` became a
keystroke, `copy` and `inspect` lost their rectangle, and the done rule lost its
verification), and each was found by accident. This file is the thing that finds
the fifth: one case per verb, the same line through the vendored wire parse
(engine/commands.py parse_line) and through ours (engine/decide.py parse), with the
claim for that verb written down and checked.

A case is one of:
  parity   - both parsers agree on the verb and on what the client needs;
  stricter - ours deliberately refuses something the vendored parse accepts;
  gap      - ours is missing something, named here so the count is visible.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.elements import parse_table  # noqa: E402
from drishti.engine.adapter import VERB_FOR_SINK  # noqa: E402
from drishti.engine.commands import Rejected as WireRejected  # noqa: E402
from drishti.engine.commands import parse_line  # noqa: E402
from drishti.engine.decide import Refusal, parse  # noqa: E402

W, H = 320, 200
TABLE = parse_table(
    {
        "table": "chrome-7",
        "frame_seq": 7,
        "frame": [W, H],
        "elements": [
            {"n": 1, "role": "AXComboBox", "title": "Search or ask a question", "x": 10, "y": 10, "w": 100, "h": 20},
            {"n": 5, "role": "AXButton", "title": "Save to playlist", "x": 10, "y": 60, "w": 80, "h": 24},
        ],
    }
)
ELS = {1: {"role": "AXComboBox", "title": "Search or ask a question"}, 5: {"role": "AXButton", "title": "Save to playlist"}}

# The wire parse names an element action after what the client does (el_press);
# ours names it after the word the model wrote. Same action.
WIRE_TO_OURS = {"el_press": "press", "el_type": "type", "el_focus": "focus", "el_point": "point"}
# The vendored parse normalises key names; ours leaves them as written and the
# client aliases them (client/lines.py KEY_ALIASES). Compare after the alias.
KEY_ALIASES = {"ctrl": "control", "enter": "return", "ret": "return", "esc": "escape", "cmd": "win", "del": "forwarddelete"}


def aliased(keys: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(KEY_ALIASES.get(key.lower(), key.lower()) for key in keys)


def wire_shape(line: str) -> dict[str, Any]:
    parsed = parse_line(line, width=W, height=H, elements=TABLE)
    if isinstance(parsed, WireRejected):
        return {"refused": True}
    args = dict(parsed.args)
    verb = WIRE_TO_OURS.get(parsed.verb, parsed.verb)
    if verb == "drag":
        return {"verb": "drag", "el": None, "keys": (), "text": None,
                "x1": args.get("x1"), "y1": args.get("y1"), "x2": args.get("x2"), "y2": args.get("y2")}
    return {
        "verb": verb,
        "el": args.get("el"),
        "keys": aliased(tuple(args.get("keys") or ())),
        "text": args.get("text"),
        "x": args.get("x"),
        "y": args.get("y"),
        "w": args.get("w"),
        "h": args.get("h"),
        "ms": args.get("ms"),
    }


def ours_shape(line: str) -> dict[str, Any]:
    parsed = parse(line, elements=ELS)
    if parsed is None or isinstance(parsed, Refusal):
        return {"refused": True}
    verb = parsed.verb
    if verb == "click" and parsed.element:
        verb = "press"  # `click #N` is the same client action as `press #N`
    if verb == "drag":
        return {"verb": "drag", "el": None, "keys": (), "text": None,
                "x1": parsed.x, "y1": parsed.y, "x2": parsed.x2, "y2": parsed.y2}
    return {
        "verb": verb,
        "el": parsed.element or None,
        "keys": aliased(tuple(parsed.keys)),
        "text": parsed.text or None,
        "x": parsed.x if (parsed.x or parsed.y or parsed.x2 or parsed.y2) else None,
        "y": parsed.y if (parsed.x or parsed.y or parsed.x2 or parsed.y2) else None,
        "w": parsed.x2 or None,
        "h": parsed.y2 or None,
        "ms": parsed.ms or None,
    }


PARITY = [
    "click 10 20",
    "double 10 20",
    "move 5 5",
    "drag 1 1 2 2",
    "scroll 100 100 0 5",
    'type "hello"',
    "press ctrl+t",
    "press return",
    "press enter",
    "press #5",
    "click #1",
    'type #1 "telugu melody songs"',
    "focus #1",
    "point #1",
    "wait 800",
    'say "hi"',
    'open "chrome"',
    "copy 0 0 10 10",
    "inspect 1 2 3 4",
    "hold ctrl",
    "release ctrl",
]

# Refused by both, for the same reason: the element is not in the table shown.
REFUSED_BY_BOTH = ["press #9", 'type #9 "x"', "click #9", "wait 11000", "copy 10 20", "inspect 1 2"]

# Ours refuses what the vendored parse lets through, on purpose. Empty today: every
# strictness I expected turned out to be shared, which is the better answer and is
# why the cases moved to REFUSED_BY_BOTH.
STRICTER: list[tuple[str, str]] = []

# Ours is missing this. One place, so the count is visible.
KNOWN_GAPS = {
    "task add": "ours parses it, but VERB_FOR_SINK has no entry, so the engine cannot send it",
    "ink": "drawing verbs are not diffed yet",
    "note": "not diffed yet",
}


@pytest.mark.parametrize("line", PARITY)
def test_ours_and_the_vendored_parse_agree(line: str) -> None:
    assert ours_shape(line) == wire_shape(line), f"{line!r}: ours={ours_shape(line)} vendored={wire_shape(line)}"


@pytest.mark.parametrize("line", REFUSED_BY_BOTH)
def test_both_refuse_an_element_that_was_not_shown(line: str) -> None:
    assert wire_shape(line) == {"refused": True}
    assert ours_shape(line) == {"refused": True}


@pytest.mark.skipif(not STRICTER, reason="no verb where ours is stricter than the vendored parse today")
@pytest.mark.parametrize("line,why", STRICTER)
def test_ours_is_deliberately_stricter(line: str, why: str) -> None:
    assert ours_shape(line) == {"refused": True}, why
    assert wire_shape(line) != {"refused": True}, f"the vendored parse also refuses {line!r}: update the claim"


def test_the_known_gaps_are_the_ones_we_know() -> None:
    """Removing a gap is a deliberate act: this test is where it gets recorded."""
    assert set(KNOWN_GAPS) == {"task add", "ink", "note"}
    assert "task" not in VERB_FOR_SINK, "the task verb can now be sent: take it out of KNOWN_GAPS"
