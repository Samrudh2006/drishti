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
    assert set(KNOWN_GAPS) == {"task add"}
    assert "task" not in VERB_FOR_SINK, "the task verb can now be sent: take it out of KNOWN_GAPS"


# -- ink and note: the drawing grammar and a note to the task list -------------
#
# Ours types every drawing line as `ink` with the shape in `target`, because that is
# what the overlay painter reads; the vendored parse names the shape as the verb. The
# comparison is therefore on the geometry and the words, which is what the client
# needs, not on the internal verb.

INK = [
    # line, shape, the geometry and label the client must receive
    ('box 10 20 30 40 "Send"', "box", {"x": 10, "y": 20, "w": 30, "h": 40, "label": "Send"}),
    ("box 10 20 30 40", "box", {"x": 10, "y": 20, "w": 30, "h": 40}),
    ("ellipse 10 10 30 20", "ellipse", {"x": 10, "y": 10, "w": 30, "h": 20}),
    ("circle 100 100 40", "circle", {"x": 100, "y": 100, "r": 40}),
    ("arrow 5 5 40 40", "arrow", {"x1": 5, "y1": 5, "x2": 40, "y2": 40}),
    ('step 3 100 100 "Third"', "step", {"x": 100, "y": 100, "n": 3, "label": "Third"}),
    ('label 50 60 "Here"', "label", {"x": 50, "y": 60, "text": "Here"}),
    ('answer "the answer"', "answer", {"text": "the answer"}),
    ("clear", "clear", {}),
]


def _wire_ink(line: str) -> tuple[str, dict[str, Any]]:
    from drishti.engine.commands import parse_line

    parsed = parse_line(line, width=W, height=H, elements=TABLE)
    assert not isinstance(parsed, WireRejected), (line, parsed)
    return parsed.verb, dict(parsed.args)


def _ours_ink(line: str) -> tuple[str, dict[str, Any]]:
    from drishti.engine.adapter import _ink_command

    parsed = parse(line, elements=ELS)
    assert not isinstance(parsed, (Refusal, type(None))), (line, parsed)
    shape = str(parsed.target).split()[0]
    return shape, dict(_ink_command(parsed, shape).args)


@pytest.mark.parametrize("line,shape,args", INK)
def test_a_drawing_line_carries_the_same_geometry(line: str, shape: str, args: dict[str, Any]) -> None:
    wire_shape, wire_args = _wire_ink(line)
    ours_shape, ours_args = _ours_ink(line)
    assert ours_shape == wire_shape == shape
    assert wire_args == args, f"vendored {wire_args}"
    assert ours_args == args, f"ours {ours_args}"


@pytest.mark.parametrize(
    "line",
    ["arrow 5 5", "circle 10 10", "box 1 2 3", "ellipse 1 2", "label 5", "step 1 2"],
)
def test_a_malformed_drawing_is_refused_not_dropped(line: str) -> None:
    """A line that was meant as a drawing must come back with a reason, not vanish.

    The vendored parse rejects each of these with the shape it needs; ours used to
    return "prose", which the loop drops in silence, so the model was never told and
    the person saw nothing drawn.
    """
    from drishti.engine.commands import parse_line

    assert isinstance(parse_line(line, width=W, height=H, elements=TABLE), WireRejected)
    ours = parse(line, elements=ELS)
    assert isinstance(ours, Refusal), f"{line!r} was dropped instead of refused: {ours!r}"


@pytest.mark.parametrize("line", ['erase "x1"', "erase x1"])
def test_erase_names_the_mark_without_its_quotes(line: str) -> None:
    """The id the overlay gets is the mark's id, not a string with quotes in it."""
    from drishti.engine.adapter import _ink_command

    parsed = parse(line, elements=ELS)
    assert not isinstance(parsed, (Refusal, type(None))), parsed
    command = _ink_command(parsed, "erase")
    assert command.args["id"] == "x1", command.args


@pytest.mark.parametrize("line", ['note "call the bank"', "note call the bank"])
def test_a_note_reaches_the_client_with_its_text(line: str) -> None:
    from drishti.engine.commands import parse_line

    wire = parse_line(line, width=W, height=H, elements=TABLE)
    assert not isinstance(wire, WireRejected), wire
    ours = parse(line, elements=ELS)
    assert not isinstance(ours, (Refusal, type(None))), ours
    assert wire.args["text"] == ours.text == "call the bank"


def test_a_bare_answer_is_refused_here_and_prose_upstream() -> None:
    """A deliberate difference: an empty answer card is a mistake worth telling the model about.

    The vendored parse treats `answer` with no text as prose and drops it; ours refuses
    it with the reason, so the model hears about it instead of the person seeing nothing.
    """
    from drishti.engine.commands import parse_line

    assert parse_line("answer", width=W, height=H, elements=TABLE) is None
    assert isinstance(parse("answer", elements=ELS), Refusal)


# -- the done verdict, re-cut on this tree -----------------------------------


def test_a_claim_the_table_does_not_support_is_refused_end_to_end() -> None:
    """The wiring test: the tier must be reachable from a real run, not just importable.

    A model that presses Save to playlist and then claims the dialog opened, with the
    element table unchanged, must not come back done. This fails on a tree where the
    verdict is only a function and nothing calls it.
    """
    import asyncio

    from drishti.clock import SessionClock
    from drishti.elements import parse_table
    from drishti.engine.adapter import OurBrain
    from drishti.engine.safety import SafetyGate
    from drishti.engine.tasks import TaskStore
    from drishti.killswitch import KillSwitch

    from tests.test_engine_vendored_parity import BrainConfig, Provider, Sink

    class Advancing:
        """A ring whose newest frame really is new, and really says it changed.

        The parity double hands back one frame forever, so the change check answers
        "unreadable" and the run would fail before the verdict was asked. This test is
        about the verdict, so the screen has to be readable and moving.
        """

        def __init__(self) -> None:
            self.seq = 0

        def newest(self):  # noqa: ANN201
            from drishti.engine.types import Frame as VendoredFrame

            self.seq += 1
            return VendoredFrame(
                jpeg=b"", width=320, height=200, t=float(self.seq), seq=self.seq, changed=True,
                meta={"windows": 1, "changed_rect": [0, 0, 320, 200]},
            )

        def latest(self, n: int = 1):  # noqa: ANN201
            return [self.newest()]

        async def wait_first(self, timeout: float = 5.0):  # noqa: ANN201
            return self.newest()

    table = parse_table(
        {
            "table": "chrome-7",
            "frame_seq": 7,
            "frame": [320, 200],
            "elements": [
                {"n": 1, "role": "AXButton", "title": "Play (k)", "x": 10, "y": 10, "w": 40, "h": 20},
                {"n": 5, "role": "AXButton", "title": "Save to playlist", "x": 10, "y": 60, "w": 80, "h": 24},
            ],
        }
    )
    brain = OurBrain(
        provider=Provider([["press #5", 'done "Opened the Save to playlist dialog."']]),
        decider=None,
        ring=Advancing(),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(dry_run=False, verify_done=False, max_turns=4, early_done_threshold=None),
        printer=lambda message: None,
    )
    brain.elements = table
    result = asyncio.run(brain.run("save this song to a playlist"))
    assert result.status != "done", f"an unsupported claim was accepted: {result}"
    assert result.status == "unverified", result
    # The refusal has to be visible where a person reads it, not only in the loop's
    # trace: this is the sentence the client shows and the History note keeps.
    from drishti.server.session import failure_message, failure_note

    shown = failure_message(result)
    assert "without verification" in shown, shown
    assert "did not mark it done" in shown, shown
    assert failure_note(result, shown).startswith("Not verified:"), failure_note(result, shown)


def _vt(rows: list[tuple[int, str, str | None]]) -> object:
    from drishti.elements import parse_table

    elements = []
    for number, name, value in rows:
        element = {"n": number, "role": "AXButton", "title": name, "x": 10, "y": 10, "w": 40, "h": 20}
        if value is not None:
            element["value"] = value
        elements.append(element)
    return parse_table({"table": "t1", "frame_seq": 1, "frame": [320, 200], "elements": elements})


def test_the_table_tier_answers_the_four_common_claims() -> None:
    from drishti.engine.adapter import deterministic_verdict

    assert deterministic_verdict(_vt([(1, "Play (k)", None)]), _vt([(1, "Pause keyboard shortcut k", None)]),
                                 "play the song", "Started playing.") is True
    assert deterministic_verdict(_vt([(1, "Save to playlist", None)]),
                                 _vt([(1, "Save to playlist", None), (2, "New playlist", None)]),
                                 "save this song", "Opened the dialog.") is True
    assert deterministic_verdict(_vt([(1, "Search", "")]), _vt([(1, "Search", "telugu melody songs")]),
                                 'search for "telugu melody songs"', "Searched.") is True
    same = [(1, "Save to playlist", None), (2, "Play (k)", None)]
    assert deterministic_verdict(_vt(same), _vt(same), "save this song",
                                 "Opened the Save to playlist dialog.") is False


def test_the_table_tier_answers_none_when_it_cannot_tell() -> None:
    from drishti.engine.adapter import deterministic_verdict

    assert deterministic_verdict(None, None, "do it", "done") is None
    assert deterministic_verdict(_vt([(1, "Play (k)", None)]), _vt([(1, "Subscribe", None)]), "play it",
                                 "Played.") is None
    assert deterministic_verdict(_vt([(1, "Save to playlist", None), (2, "New playlist", None)]),
                                 _vt([(1, "Save to playlist", None)]), "save it", "Saved it.") is None
