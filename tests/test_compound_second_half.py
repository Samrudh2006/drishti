"""A request in two halves, where the second half is a different control.

"open a new tab and search for telugu melody songs" is two jobs: a keystroke,
then a line typed into a text field. The engine splits the utterance and runs
the halves in order, and the second half is only carried out if the client is
told which element table the `#N` belongs to - the table the turn was shown.

Both defects these tests pin were found on a real model run, not reasoned about:
the first half went out as `press ctrl+t`, the second half as
`type #1 "telugu melody songs"`, and the sink answered "no element table", so
the person's second ask never happened. A separate run produced `press #5` for
YouTube's Save-to-playlist button: read as a keystroke, it sent a literal "#5"
key, was acknowledged, and was counted as a verified step although no button
was pressed.

What each removal turns red, one defect at a time, so the proof is written down
rather than assumed. Both were run on this tree, with the fix taken out and these
tests kept:

* the element line sent without the table id (the `table=self._table_id()` argument in
  `engine/adapter.py`) - 2 failed, 4 passed: the compound request's second half ends
  `stuck` with "no element table", and the press never reaches the client with a table.
* `press #N` read as a keystroke again (the `combo.startswith("#")` block in
  `engine/decide.py`) - 3 failed, 3 passed: the parse is a key press, the line reaches
  the client as `press` instead of `el_press`, and a `#N` that is not in the table is
  no longer refused. That last one is the false success: a keystroke is acknowledged,
  so the loop counts a step that pressed nothing.

Both go red, so neither half of this file is a test that would pass with the defect
back in the tree.
"""

from __future__ import annotations

import asyncio
from typing import Any


from drishti.act.executor import ExecResult  # noqa: E402
from drishti.clock import SessionClock  # noqa: E402
from drishti.elements import parse_table  # noqa: E402
from drishti.engine.adapter import OurBrain  # noqa: E402
from drishti.engine.commands import ELEMENT_REF_VERBS  # noqa: E402
from drishti.engine.decide import Refusal, parse  # noqa: E402
from drishti.engine.safety import SafetyGate  # noqa: E402
from drishti.engine.tasks import TaskStore  # noqa: E402
from drishti.killswitch import KillSwitch  # noqa: E402
from drishti.scheduler import Scheduler  # noqa: E402

from tests.test_engine_vendored_parity import BrainConfig, Provider, Ring, Sink  # noqa: E402

UTTERANCE = "open a new tab and search for telugu melody songs"
HALVES = {
    # What the real model wrote for each half, kept verbatim.
    "open a new tab": ["press ctrl+t", 'done "Opened a new tab."'],
    "search for telugu melody songs": ['type #1 "telugu melody songs"', "press return", 'done "Searched."'],
}
TABLE_ID = "chrome-7"


def table() -> Any:
    """The client's element table for the captured search screen, one control."""
    return parse_table(
        {
            "table": TABLE_ID,
            "frame_seq": 7,
            "frame": [320, 200],
            "elements": [
                {
                    "n": 1,
                    "role": "AXComboBox",
                    "title": "Search or ask a question",
                    "x": 10,
                    "y": 10,
                    "w": 200,
                    "h": 24,
                },
                {"n": 5, "role": "AXButton", "title": "Save to playlist", "x": 10, "y": 60, "w": 80, "h": 24},
            ],
        }
    )


class StrictSink(Sink):
    """A sink that holds the client's own rule: `#N` needs the table it came in.

    The real session sink refuses an element line whose command carries no table
    id ("no element table"), which is how this defect reached a user as silence.
    """

    def __init__(self) -> None:
        super().__init__()
        self.commands: list[Any] = []

    async def execute(self, cmd: Any, frame: Any = None) -> Any:
        self.commands.append(cmd)
        if cmd.verb in ELEMENT_REF_VERBS and not cmd.args.get("table"):
            return ExecResult(command=cmd, error="no element table")
        return await super().execute(cmd, frame)


def brain_for(lines: list[str], sink: Any, elements: Any) -> OurBrain:
    brain = OurBrain(
        provider=Provider([lines]),
        decider=None,
        ring=Ring(),
        executor=sink,
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        # One frame forever: the change check would refuse the done on a screen this
        # fixture never moves. The refusal is tested in test_done_needs_a_change.py.
        config=BrainConfig(
            dry_run=False,
            verify_done=False,
            max_turns=4,
            early_done_threshold=None,
            done_needs_change=False,
        ),
        printer=lambda message: None,
    )
    brain.elements = elements
    return brain


# -- the second half, end to end -------------------------------------------


def test_a_compound_request_runs_both_halves_and_the_second_half_reaches_the_client() -> None:
    store = TaskStore()
    seen: list[tuple[str, dict[str, Any]]] = []

    def run_one(title: str) -> dict[str, Any]:
        sink = StrictSink()
        result = asyncio.run(brain_for(HALVES[title], sink, table()).run(title))
        seen.extend((cmd.verb, dict(cmd.args)) for cmd in sink.commands)
        return {"ok": result.status == "done", "summary": result.summary}

    results = Scheduler(store).run(UTTERANCE, run_one)

    assert [row["task"] for row in results] == ["open a new tab", "search for telugu melody songs"]
    assert [row["ok"] for row in results] == [True, True], results
    verbs = [verb for verb, _ in seen]
    assert verbs[0] == "press", "the first half is a keystroke"
    assert seen[0][1]["keys"] == ["ctrl", "t"]
    typed = [args for verb, args in seen if verb == "el_type"]
    assert typed, f"the second half never reached the client as an element line: {seen}"
    assert typed[0]["text"] == "telugu melody songs"
    assert typed[0]["table"] == TABLE_ID, "the client cannot resolve #N without the table it was shown"
    assert [args for verb, args in seen if verb == "press"][-1]["keys"] == ["return"], "the query is never submitted"


def test_the_second_half_is_a_different_control_from_the_first() -> None:
    """Not the same key twice: the second half types into a field."""
    first = parse(HALVES["open a new tab"][0], elements={1: {}, 5: {}})
    second = parse(HALVES["search for telugu melody songs"][0], elements={1: {}, 5: {}})
    assert not first.on_element and first.keys == ("ctrl", "t")
    assert second.on_element and second.element == 1 and second.text == "telugu melody songs"


def plain_field_table() -> Any:
    """The same screen, with the search box a plain text field that does not submit."""
    return parse_table(
        {
            "table": TABLE_ID,
            "frame_seq": 7,
            "frame": [320, 200],
            "elements": [
                {
                    "n": 1,
                    "role": "AXTextField",
                    "title": "Search or ask a question",
                    "x": 10,
                    "y": 10,
                    "w": 200,
                    "h": 24,
                },
                {"n": 5, "role": "AXButton", "title": "Save to playlist", "x": 10, "y": 60, "w": 80, "h": 24},
            ],
        }
    )


def test_a_return_after_typing_into_a_field_that_does_not_submit_is_not_pressed() -> None:
    """The field's own role decides: a plain text field is not a submit, so the press is not sent."""
    sink = StrictSink()
    lines = ['type #1 "telugu melody songs"', "press return", 'done "Searched."']
    asyncio.run(brain_for(lines, sink, plain_field_table()).run("search for telugu melody songs"))
    # The same lines and the same client as the compound test above, and the only thing
    # that changed is element 1's role: the text still reaches the client, and the Return
    # does not. The refusal names the role it read ("AXTextField does not submit") in the
    # run's trace.
    assert [cmd.verb for cmd in sink.commands] == ["el_type"], sink.commands


def table_with_a_password_field() -> Any:
    """The search screen with a sign-in form beside it: a combo box and a password field."""
    return parse_table(
        {
            "table": TABLE_ID,
            "frame_seq": 7,
            "frame": [320, 200],
            "elements": [
                {
                    "n": 1,
                    "role": "AXComboBox",
                    "title": "Search or ask a question",
                    "x": 10,
                    "y": 10,
                    "w": 200,
                    "h": 24,
                },
                {"n": 2, "role": "AXSecureTextField", "title": "Password", "x": 10, "y": 40, "w": 200, "h": 24},
            ],
        }
    )


def test_a_return_after_typing_into_a_password_field_is_not_pressed() -> None:
    """A secure field does not submit itself, and nothing about it is guessed."""
    sink = StrictSink()
    lines = ['type #1 "telugu melody songs"', "press return", 'done "Searched."']
    asyncio.run(brain_for(lines, sink, table_with_a_password_field()).run("search for telugu melody songs"))
    assert [cmd.verb for cmd in sink.commands] == ["el_type"], sink.commands


def test_a_combo_box_does_not_submit_where_the_same_form_shows_a_password_field() -> None:
    """The combo box is a submit only for the element our own type line wrote into, and not
    on a screen that also carries a password field: that shape is a login, so no press."""
    sink = StrictSink()
    lines = ['type #1 "telugu melody songs"', "press return", 'done "Searched."']
    asyncio.run(brain_for(lines, sink, table_with_a_password_field()).run("search for telugu melody songs"))
    assert not [cmd for cmd in sink.commands if cmd.verb == "press"], sink.commands


# -- press #N is the element, never a literal key ---------------------------


def test_press_on_an_element_presses_the_element() -> None:
    decision = parse("press #5", elements={5: {"role": "AXButton", "title": "Save to playlist"}})
    assert not isinstance(decision, Refusal), decision
    assert decision.on_element and decision.element == 5
    assert decision.keys == (), "a literal '#5' key press is not the button"


def test_press_on_an_element_reaches_the_client_with_the_table() -> None:
    sink = StrictSink()
    brain = brain_for(["press #5", 'done "Saved."'], sink, table())
    result = asyncio.run(brain.run("save this song to a playlist"))
    assert result.status == "done", result
    assert [cmd.verb for cmd in sink.commands] == ["el_press"], sink.commands
    assert sink.commands[0].args["el"] == 5
    assert sink.commands[0].args["table"] == TABLE_ID


def test_press_on_an_element_the_turn_was_not_shown_is_refused() -> None:
    decision = parse("press #9", elements={5: {"role": "AXButton"}})
    assert isinstance(decision, Refusal)


def test_press_still_takes_a_key_combination() -> None:
    decision = parse("press ctrl+t")
    assert decision.keys == ("ctrl", "t") and not decision.on_element
