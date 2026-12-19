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
