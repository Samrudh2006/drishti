"""A lane the client will refuse is not offered to the planner.

The element commands are the fastest way to press a control, and the prompt tells the
model to prefer them: "Prefer these over coordinates whenever the element you need is
in the list". The client that reads this tree cannot carry any of them out - its
dispatcher answers `press #3` with "this client cannot act on element #3 yet" - so a
task that followed the prompt's own advice failed on our gap, where a coordinate click
through the same dispatcher succeeds. `supports_elements` is never true anywhere in the
tree, so the capability was never advertised either, and the brain had no way to know.

The fix is the one `draw` already had: the client says what it can carry out, and the
prompt's element section is gated on that answer. Both halves are proved here - a
client that advertises nothing gets a prompt with no element section and a coordinate
line that works, and a client that advertises the capability still gets the section.

The `point` line is the same rule at a smaller scale: a mark this client has no overlay
to show was acknowledged as "nothing to post", which told the brain it was shown.
"""

from __future__ import annotations

import asyncio
from typing import Any

from drishti.brain.loop import BrainConfig
from drishti.client import selection as selection_client
from drishti.client.app import Client
from drishti.client.dispatch import Dispatcher
from drishti.server.session import Session

from tests.test_config_fields_reach_the_brain import frame, ours

# One control, in the shape the reader hands over: a name, a role and a box.
ROWS = [{"id": 3, "role": "button", "title": "Save", "x": 10, "y": 20, "w": 80, "h": 30}]


class Actor:
    """A desktop that answers the way the real one does: it carried the line out."""

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        return {"via": "actor", "did": f"{cmd.get('line')}"}


def client(dispatcher: Dispatcher, selection_source: Any = None) -> Any:
    """A client with only the parts `capabilities()` reads. No socket, no desktop."""
    made = Client.__new__(Client)
    made.dispatcher = dispatcher
    made.selection = selection_source or selection_client.NoSource()
    made.on_confirm = None
    made.mode = "drive"
    made.desktop_confirmations = False
    return made


def dispatcher(**kwargs: Any) -> Dispatcher:
    kwargs.setdefault("mode", "drive")
    return Dispatcher(actor=Actor(), beat_ms=0, **kwargs)


def prompt(elements_actionable: bool, rows: Any = ROWS) -> str:
    brain = ours(BrainConfig(elements_actionable=elements_actionable))
    brain.elements = rows
    return str(brain._messages(frame(), "save the file", [])[0].content)


# -- the client's half: what it says about itself -------------------------------


def test_a_client_that_cannot_act_on_elements_advertises_nothing_about_them() -> None:
    """`supports_elements` is false today, so the answer is an empty promise list."""
    said = client(dispatcher()).capabilities()
    assert "elements" not in said, said


def test_a_client_that_can_act_on_elements_says_so() -> None:
    said = client(dispatcher(supports_elements=True)).capabilities()
    assert "elements" in said, said


def test_the_advertised_list_still_names_what_the_client_really_has() -> None:
    """Nothing here drops a capability that was already promised."""
    drawings = type("Drawings", (), {"draw": lambda self, line: {}})()
    said = client(dispatcher(drawings=drawings)).capabilities()
    assert "draw" in said, said


# -- the brain's half: what the prompt says -------------------------------------


def test_the_prompt_has_no_element_section_when_nothing_can_act_on_it() -> None:
    system = prompt(elements_actionable=False)
    assert "press #N" not in system, "the planner was taught a lane the client refuses"
    assert "Prefer these over coordinates" not in system, "the planner was told to prefer it"


def test_the_same_table_is_still_offered_when_the_client_can_act_on_it() -> None:
    """The other half: the gate is what removed the section, not an empty table."""
    system = prompt(elements_actionable=True)
    assert "press #N" in system, "a client that can act on elements lost the lane"
    assert "Prefer these over coordinates" in system


def test_the_table_reaches_the_prompt_at_all_with_the_gate_on() -> None:
    """Without rows there is nothing to render, so the section is absent either way."""
    system = prompt(elements_actionable=True, rows=[])
    assert "press #N" not in system


# -- the session's half: where the answer comes from ----------------------------


def bare(local: bool, capabilities: set[str]) -> Session:
    session = Session.__new__(Session)
    session.local = local
    session.capabilities = capabilities
    return session


def test_a_local_session_acts_on_element_lines_itself() -> None:
    assert bare(True, set()).elements_actionable() is True


def test_a_client_has_to_say_it_carries_element_lines() -> None:
    assert bare(False, set()).elements_actionable() is False
    assert bare(False, {"elements"}).elements_actionable() is True


# -- the seam: a task finishes by coordinates instead of failing ----------------
# The two lines below are what the same dispatcher answers. The first is why the gate
# exists; the second is the line the prompt now points the model at.


def test_the_element_line_is_refused_and_the_coordinate_click_is_carried_out() -> None:
    d = dispatcher()
    refused = asyncio.run(d.run({"line": "press #3", "element": {"table": "t1", "n": 3}, "mode": "drive"}))
    assert refused.ok is False
    assert "cannot act on element" in refused.error, refused.error
    worked = asyncio.run(d.run({"line": "click 640 400", "mode": "drive"}))
    assert worked.ok is True, worked.error
    assert worked.did == "click 640 400"


# -- the point line: refused, not acknowledged ----------------------------------


def test_a_point_line_is_refused_in_words_because_nothing_here_can_show_it() -> None:
    outcome = asyncio.run(dispatcher().run({"line": 'point 640,400 "Save"', "mode": "drive"}))
    assert outcome.ok is False, "a mark this client cannot show was acknowledged as shown"
    assert "cannot show a pointer mark" in outcome.error, outcome.error
    assert "point" in outcome.error, outcome.error


def test_a_point_line_is_refused_in_a_dry_run_too() -> None:
    """A dry run says what it would do; it would never do this."""
    outcome = asyncio.run(dispatcher(mode="dry-run").run({"line": 'point 640,400 "Save"'}))
    assert outcome.ok is False, outcome.did


def test_the_lines_that_need_nothing_on_screen_are_still_acknowledged() -> None:
    """The refusal is about the pointer mark, not about the lane it used to share."""
    d = dispatcher()
    for line in ('say "hello"', 'note "remember this"', 'done "finished"', "task"):
        outcome = asyncio.run(d.run({"line": line, "mode": "drive"}))
        assert outcome.ok is True, (line, outcome.error)


def test_a_dry_run_still_says_what_it_would_do() -> None:
    outcome = asyncio.run(dispatcher(mode="dry-run").run({"line": "click 640 400"}))
    assert outcome.ok is True, outcome.error
    assert outcome.did == "would run click 640 400"


# -- element action: pressing the control the line names -------------------------
# The client presses the control at the centre of the box the brain re-read, which is
# the point the line was checked against. What it cannot do here is prove the control
# acted: that is the brain's change check, and these tests only assert what the client
# was told to do and what it reported.


class Recorder:
    """An actor that writes down each line it was handed."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]:
        self.lines.append(str(cmd.get("line")))
        return {"via": "actor", "did": str(cmd.get("line"))}


def control(**over: Any) -> dict[str, Any]:
    row = {"table": "t1", "n": 3, "role": "button", "title": "Save", "x": 10, "y": 20, "w": 80, "h": 30}
    row.update(over)
    return row


def no_pattern(x: int, y: int) -> tuple[bool, str]:
    """The control publishes no invoke pattern, so the press is the pointer's.

    Pinned rather than left to the machine: since the press tries the control's own
    action first, on a real Windows desktop the invoke answers and no click is posted,
    so this test measured the runner's desktop instead of the client. Run 51053576164's
    windows-shard (2) failed here with `actor.lines == []`. The invoke route has its own
    tests in `test_a_press_takes_the_route_it_says_it_took.py`.
    """
    return False, "the control publishes no invoke pattern"


def test_an_element_press_is_a_click_at_the_centre_of_its_box(monkeypatch: Any) -> None:
    monkeypatch.setattr("drishti.structure.reader.invoke_at_point", no_pattern)
    actor = Recorder()
    d = Dispatcher(actor=actor, mode="drive", beat_ms=0, supports_elements=True)
    outcome = asyncio.run(d.run({"line": "press #3", "element": control(), "mode": "drive"}))
    assert outcome.ok is True, outcome.error
    assert actor.lines == ["click 50 35"], actor.lines
    assert outcome.did == "pressed #3 'Save' at (50,35)", outcome.did


def test_typing_into_an_element_focuses_it_first_and_then_types(monkeypatch: Any) -> None:
    monkeypatch.setattr("drishti.structure.reader.invoke_at_point", no_pattern)
    actor = Recorder()
    d = Dispatcher(actor=actor, mode="drive", beat_ms=0, supports_elements=True)
    outcome = asyncio.run(d.run({"line": 'type #3 "hello"', "element": control(), "mode": "drive"}))
    assert outcome.ok is True, outcome.error
    assert actor.lines == ["click 50 35", 'type "hello"'], actor.lines
    assert outcome.did.startswith("typed into #3"), outcome.did


def test_focusing_an_element_is_the_click_and_nothing_else() -> None:
    actor = Recorder()
    d = Dispatcher(actor=actor, mode="drive", beat_ms=0, supports_elements=True)
    outcome = asyncio.run(d.run({"line": "focus #3", "element": control(), "mode": "drive"}))
    assert outcome.ok is True, outcome.error
    assert actor.lines == ["click 50 35"], actor.lines


def test_an_element_with_no_box_is_refused_rather_than_guessed_at() -> None:
    actor = Recorder()
    d = Dispatcher(actor=actor, mode="drive", beat_ms=0, supports_elements=True)
    outcome = asyncio.run(d.run({"line": "press #3", "element": control(w=0, h=0), "mode": "drive"}))
    assert outcome.ok is False, "a control with no box was pressed anyway"
    assert "without its box" in outcome.error, outcome.error
    assert actor.lines == [], actor.lines


def test_the_centre_is_the_middle_of_the_box_and_nothing_else() -> None:
    from drishti.client.dispatch import element_centre

    assert element_centre({"x": 10, "y": 20, "w": 80, "h": 30}) == (50, 35)
    assert element_centre({"x": 0, "y": 0, "w": 1, "h": 1}) == (0, 0)
    assert element_centre({"x": 10, "y": 20}) is None
    assert element_centre({"x": 10, "y": 20, "w": 0, "h": 30}) is None
    assert element_centre({"x": "a", "y": 20, "w": 80, "h": 30}) is None


def test_a_client_with_no_actor_advertises_nothing_it_cannot_do() -> None:
    """The rule is what this client can do here: no actor, no element lane.

    The packaged client builds its dispatcher with `supports_elements=True` on every
    platform, because the flag is about what the dispatcher would do with a line, not
    what the box has. The actor is the other half: without one nothing can be pressed,
    so a client on a machine that cannot drive advertises nothing and the brain keeps
    teaching coordinates.
    """
    said = client(Dispatcher(actor=None, mode="dry-run", supports_elements=True)).capabilities()
    assert "elements" not in said, said


def test_a_downscaled_frame_still_clicks_the_control_on_screen() -> None:
    """The table carries the box in two spaces, and the click reads the screen one.

    This is the fault the audit found: the table was built in frame pixels and the click
    read them as screen pixels, so on a 1280x720 capture of a 1920x1080 screen every
    press landed at two thirds of where the control was - and any control past the frame
    was dropped from the table entirely.
    """
    from types import SimpleNamespace

    from drishti.client.ax import table_payload
    from drishti.client.dispatch import element_centre
    from drishti.structure.elements import Rect

    element = SimpleNamespace(role="button", name="Save", rect=Rect(1500, 900, 100, 40))
    frame = SimpleNamespace(width=1280, height=720)
    display = SimpleNamespace(width_pt=1920, height_pt=1080)
    payload = table_payload([element], frame=frame, display=display, frame_seq=1, table_id="t")
    item = payload["elements"][0]

    # The model's view is the frame it was shown.
    assert (item["x"], item["y"]) == (1000, 600)
    # The click's view is the screen the pointer moves in.
    assert (item["sx"], item["sy"]) == (1500, 900)
    assert element_centre(item) == (1550, 920), "the press must land on the control, not on the frame's idea of it"
