"""A pixel click on a control the table already numbers is refused, and names it.

`_landed` has reported what a coordinate click hit since it was written, after the
fact. This is the same lookup asked before the line goes out: if the control under the
point is one the table can press by name, the pixel line is not sent and the model is
told the number. Without that rule, "acts by name" is a prompt preference - the model
may name a control or may aim at a pixel, and nothing in the product notices which.

The four escape cases are here too, because an enforcement that fired on a canvas, on a
client with no element lane, or on a `move` would turn a working task into a failed one.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from drishti.brain.loop import BrainConfig
from drishti.clock import SessionClock
from drishti.elements import ElementTable
from drishti.engine.adapter import OurBrain
from drishti.engine.decide import Decision
from drishti.engine.journal import records
from drishti.engine.safety import SafetyGate
from drishti.engine.tasks import TaskStore
from drishti.killswitch import KillSwitch
from tests.test_engine_vendored_parity import Ring, Sink

ROWS = {
    1: {"role": "button", "title": "Search", "x": 200, "y": 10, "w": 80, "h": 24},
    2: {"role": "button", "title": "Save", "x": 300, "y": 10, "w": 60, "h": 24},
}
# A window's body: named, and not a control anything can press.
PANE = {1: {"role": "pane", "title": "Canvas", "x": 100, "y": 0, "w": 600, "h": 400}}


def brain(
    rows: dict[int, dict[str, Any]] | None = ROWS,
    *,
    actionable: bool = True,
    table: str = "t1",
) -> tuple[OurBrain, Sink]:
    """Our engine with a table the turn was shown, and the sink it would send to."""
    built = OurBrain(
        provider=None,
        decider=None,
        ring=Ring(),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(elements_actionable=actionable),
    )
    if rows is not None:
        held = ElementTable(table=table, frame_seq=1, width=1280, height=720, elements=rows)
        built.elements = SimpleNamespace(latest=held)
    sink = built.executor
    assert isinstance(sink, Sink)
    return built, sink


def test_a_pixel_click_on_a_named_button_is_refused_and_says_the_number() -> None:
    built, sink = brain()
    outcome = built._execute(Decision("click", x=320, y=20, raw="click 320 20"))
    assert outcome.ok is False
    assert outcome.refused is True, "a line refused before the client saw it must say so"
    assert outcome.replan is True, "the model has to get another turn, with the number in it"
    assert sink.seen == [], f"the pixel click reached the client: {sink.seen}"
    assert "#2" in outcome.detail and "Save" in outcome.detail
    assert "click #2" in outcome.note


def test_a_double_click_is_refused_with_the_verb_it_should_have_used() -> None:
    built, sink = brain()
    outcome = built._execute(Decision("double", x=320, y=20, raw="double 320 20"))
    assert outcome.ok is False
    assert sink.seen == []
    assert "double #2" in outcome.note


def test_a_pixel_click_that_lands_on_nothing_named_is_still_sent() -> None:
    """The rule is about a control the table can name, not about clicking pixels."""
    built, sink = brain()
    outcome = built._execute(Decision("click", x=900, y=900, raw="click 900 900"))
    assert sink.seen == ["click 900 900"], sink.seen
    assert outcome.refused is False


def test_a_pixel_click_on_a_window_body_is_still_sent() -> None:
    """A pane, a cell, a document and a terminal have no press to name."""
    built, sink = brain(PANE)
    built._execute(Decision("click", x=200, y=100, raw="click 200 100"))
    assert sink.seen == ["click 200 100"], sink.seen


def test_a_move_over_a_named_control_is_still_sent() -> None:
    """`move` has no name form in the grammar, so a pixel is the only way to write it."""
    built, sink = brain()
    built._execute(Decision("move", x=320, y=20, raw="move 320 20"))
    assert sink.seen == ["move 320 20"], sink.seen


def test_a_client_that_cannot_act_on_elements_is_not_asked_to() -> None:
    """Refusing here would leave the model with no route at all."""
    built, sink = brain(actionable=False)
    built._execute(Decision("click", x=320, y=20, raw="click 320 20"))
    assert sink.seen == ["click 320 20"], sink.seen


def test_a_table_the_client_cannot_resolve_numbers_in_is_not_enough() -> None:
    """A number without its table is a line the client refuses; the pixel is the route."""
    built, sink = brain(table="")
    built._execute(Decision("click", x=320, y=20, raw="click 320 20"))
    assert sink.seen == ["click 320 20"], sink.seen


def test_a_named_line_is_not_touched_by_the_rule() -> None:
    built, sink = brain()
    outcome = built._execute(Decision("click", element=2, raw="click #2"))
    assert sink.seen == ["click #2"], sink.seen
    assert outcome.refused is False
    assert "el_press #2" in outcome.detail


def test_a_run_writes_how_each_line_aimed_into_its_journal(tmp_path: Path) -> None:
    """The count is only real if a run's own journal carries it."""
    built, _ = brain()
    built.cfg.runs_dir = str(tmp_path)
    asyncio.run(built.run_with_plan("save the file", ["click #2"]))
    asyncio.run(built.run_with_plan("look around", ["move 10 10"]))
    rows = list(records(tmp_path / "journal.jsonl"))
    assert [row.get("by") for row in rows] == ["name", "pixel"], rows
