"""The text in a field reaches the done-verdict, and ends a typed task as done.

On 19 December, on a real Windows desktop, `type hello into Notepad` ended
`unverified` with "the screen does not show it yet, so I did not mark it done" -
with the word in the field. The reader had read it: `uia_win._value` asks
GetValuePattern for edit, combobox, document, spinner and text roles. The table
did not carry it: `client.ax.table_payload` copied the title and the dialog and
never the value, and `deterministic_verdict` looks for the requested word among
the table's `value` keys. Every key was absent, so a real action was refused.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.client.ax import table_payload
from drishti.engine.adapter import deterministic_verdict
from drishti.engine.gate import Frame


def field(*, value: str, title: str = "", x: int = 100, y: int = 100) -> Any:
    return SimpleNamespace(role="edit", title=title, value=value, x=x, y=y, w=200, h=30)


def payload_of(elements: list[Any]) -> dict[str, Any]:
    return table_payload(
        elements,
        frame=Frame(width=1280, height=720, t=0.0),
        display=None,
        frame_seq=1,
        table_id="uia-1",
    )


def test_the_table_carries_the_text_inside_a_field() -> None:
    payload = payload_of([field(value="hello")])
    assert payload["elements"][0]["value"] == "hello"


def test_a_field_with_no_text_carries_no_value_key() -> None:
    """An empty field is not a field holding the empty string: the key is absent."""
    payload = payload_of([field(value="")])
    assert "value" not in payload["elements"][0]


def test_a_long_value_is_cut_at_the_same_bound_as_a_title() -> None:
    payload = payload_of([field(value="x" * 400)])
    assert len(payload["elements"][0]["value"]) == 120


def test_typed_text_ends_a_run_done_because_the_table_now_shows_it() -> None:
    """The whole chain: the reader's value, the table's key, the verdict's answer."""
    before = {1: {"role": "edit", "title": ""}}
    after = payload_of([field(value="hello")])["elements"]
    rows = {item["n"]: item for item in after}
    assert deterministic_verdict(before, rows, "type hello into Notepad", "typed hello") is True


def test_the_same_table_without_the_value_still_refuses_the_claim() -> None:
    """What the old payload did: the word is on screen and the verdict cannot see it."""
    before = {1: {"role": "edit", "title": ""}}
    after = {1: {"role": "edit", "title": "", "n": 1}}
    assert deterministic_verdict(before, after, "type hello into Notepad", "typed hello") is False


def test_the_drop_count_says_where_the_missing_elements_went() -> None:
    """`the table carries 19 of 35` left sixteen unexplained; this names them.

    The reader found 35 and the table carried 19 on a real desktop, and the log
    said so without saying why. `numbered` and `dropped` now share one decision,
    so the count cannot drift from the drop.
    """
    from drishti.client.ax import dropped, numbered

    frame = Frame(width=1280, height=720, t=0.0)
    elements = [
        field(value="", x=100, y=100),
        SimpleNamespace(role="", title="no role", x=10, y=10, w=5, h=5),
        SimpleNamespace(role="button", title="no box"),
        SimpleNamespace(role="button", title="zero", x=10, y=10, w=0, h=10),
        SimpleNamespace(role="button", title="far away", x=5000, y=5000, w=10, h=10),
    ]
    counts = dropped(elements, frame=frame, display=None)
    assert counts == {"no role": 1, "no box": 1, "empty box": 1, "outside the frame": 1}
    assert len(numbered(elements, frame=frame, display=None)) == 1


def test_the_report_names_the_numbers_behind_an_outside_the_frame_drop() -> None:
    """16 of 35 dropped for one reason said where; this says how far off it is.

    A coordinate mismatch is a ratio: the frame's size, the display's, the scale
    between them, and one dropped element's box in both spaces. Without the four
    numbers next to each other, "outside the frame" could be a smaller capture, a
    different scale or a different display, and nothing chose between them.
    """
    from drishti.client.ax import frame_and_element_report

    frame = Frame(width=1280, height=720, t=0.0)
    display = SimpleNamespace(width_pt=1920, height_pt=1080)
    report = frame_and_element_report(
        [field(value="hello", x=4000, y=4000)], frame=frame, display=display
    )
    assert "the frame is 1280x720" in report
    assert "the display is 1920x1080" in report
    assert "the scale is 1.500x1.500" in report
    assert "screen box at 4000,4000" in report
    assert "outside 1280x720" in report


def test_a_missing_display_record_does_not_drop_an_element_at_the_edge() -> None:
    """The fault the runner found: a 2x downscale read as 1:1 drops every edge element.

    On 19 December a 960x540 capture of a 1920x1080 desktop had no display record, so
    the scale fell back to 1.0 and a button at screen x=938 width 46 had its centre at
    961 - one pixel outside a 960-wide frame - and was dropped, along with fifteen
    others. The frame's own meta carries the scale the capture used, so the element
    belongs at 469 in frame space and its centre is well inside.
    """
    from drishti.client.ax import frame_and_element_report, numbered
    from drishti.engine.framespace import scale_for

    frame = Frame(width=960, height=540, t=0.0, meta={"scale": 2.0})
    edge = SimpleNamespace(role="button", title="edge", value="", x=938, y=38, w=46, h=40)

    assert scale_for(frame, None) == (2.0, 2.0)
    assert numbered([edge], frame=frame, display=None) == [edge]

    report = frame_and_element_report([edge], frame=frame, display=None)
    assert "the display record is missing" in report


def test_an_element_genuinely_outside_the_frame_is_still_dropped() -> None:
    """The fallback must not turn the frame check off: only the scale changes."""
    from drishti.client.ax import numbered

    frame = Frame(width=960, height=540, t=0.0, meta={"scale": 2.0})
    far = SimpleNamespace(role="button", title="far", value="", x=5000, y=5000, w=10, h=10)
    assert numbered([far], frame=frame, display=None) == []
