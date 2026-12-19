"""The selection events in the wire protocol, and what they promise.

The client cannot read a selection today, so a transform has nothing to act on. This
patch adds the four events that close that gap and the two capabilities that gate
them, and the tests here hold the one promise that makes the whole feature safe: a
replacement carries the text it expects to find, so a client that finds anything else
selected changes nothing.

The Python side names the same events in `drishti.engine.selectionwire`, and one test
checks the two never drift.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from drishti.engine import selectionwire

SCHEMA = Path(__file__).resolve().parent.parent / "protocol" / "drishti-protocol.v1.json"


def schema() -> dict[str, Any]:
    return json.loads(SCHEMA.read_text(encoding="utf-8"))


def definition(name: str) -> dict[str, Any]:
    return schema()["$defs"][name]


def test_the_four_events_exist_and_point_the_right_way() -> None:
    expected = {
        "SelectionRead": ("selection.read", "brain-to-client"),
        "SelectionResult": ("selection.result", "client-to-brain"),
        "SelectionReplace": ("selection.replace", "brain-to-client"),
        "SelectionReplaced": ("selection.replaced", "client-to-brain"),
    }
    for name, (event, direction) in expected.items():
        got = definition(name)
        assert got["x-events"] == [event], name
        assert got["x-direction"] == direction, name


def test_the_events_are_in_the_envelope() -> None:
    envelope = definition("Envelope")
    listed = envelope["properties"]["type"]["enum"]
    for name in ("SelectionRead", "SelectionResult", "SelectionReplace", "SelectionReplaced"):
        event = definition(name)["x-events"][0]
        assert event in listed, event
        assert any(
            branch.get("if", {}).get("properties", {}).get("type", {}).get("const") == event
            for branch in envelope["allOf"]
        ), event


def test_the_capabilities_gate_the_events() -> None:
    capabilities = schema()["x-capabilities"]
    assert "selection.read" in capabilities
    assert "selection.replace" in capabilities


def test_a_replacement_carries_the_text_it_expects_to_find() -> None:
    """The identity check lives in the message, so the client can refuse on its own."""
    replace = definition("SelectionReplace")
    assert set(replace["required"]) == {"query_id", "text", "expect"}
    assert "expect" in replace["properties"]


def test_a_result_may_say_nothing_is_selected() -> None:
    """Nothing selected is not an error: it is a null text."""
    result = definition("SelectionResult")
    assert result["properties"]["text"]["type"] == ["string", "null"]
    assert set(result["required"]) == {"query_id", "text"}


def test_a_refused_replacement_says_why() -> None:
    replaced = definition("SelectionReplaced")
    assert set(replaced["required"]) == {"query_id", "ok"}
    assert "reason" in replaced["properties"]


def test_the_python_names_match_the_protocol() -> None:
    for name in ("SelectionRead", "SelectionResult", "SelectionReplace", "SelectionReplaced"):
        event = definition(name)["x-events"][0]
        assert selectionwire.EVENTS[event.replace(".", "_")] == event


@pytest.mark.parametrize(
    ("event", "payload"),
    [
        ("selection.read", {"query_id": "sel_1"}),
        ("selection.result", {"query_id": "sel_1", "text": None}),
        ("selection.replace", {"query_id": "sel_2", "text": "a", "expect": "b"}),
        ("selection.replaced", {"query_id": "sel_2", "ok": False, "reason": "selection_changed"}),
    ],
)
def test_each_example_validates_against_its_definition(event: str, payload: dict[str, Any]) -> None:
    for name in ("SelectionRead", "SelectionResult", "SelectionReplace", "SelectionReplaced"):
        if definition(name)["x-events"] == [event]:
            required = set(definition(name)["required"])
            assert required <= set(payload), (name, required - set(payload))
            return
    raise AssertionError(f"no definition for {event}")
