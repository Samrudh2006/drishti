"""The element table as a live session hands it over: a store, not a dict.

The first background run failed with "ElementStore object is not iterable":
the engine was given the session's store and read it as a list of ids. A store
with no table yet is no table, not an empty one, and that distinction decides
whether an element line is refused or crashes.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.engine.decide import parse
from drishti.engine.flight import target_rect


class Store:
    """The shape of the session's element store, with nothing else on it."""

    def __init__(self, table: Any = None) -> None:
        self.latest = table


def table(rows: dict[int, Any]) -> SimpleNamespace:
    return SimpleNamespace(table="t1", frame_seq=1, width=640, height=400, elements=rows)


def test_a_store_with_no_table_is_no_table() -> None:
    assert parse("click 10 20", elements=Store()) is not None
    assert parse("click #3", elements=Store()) is not None  # parsed, then refused later
    assert target_rect(parse("click 10 20"), Store()) is not None


def test_a_store_with_a_table_resolves_its_numbers() -> None:
    store = Store(table({3: {"x": 10, "y": 20, "w": 30, "h": 40, "role": "button", "name": "OK"}}))
    parsed = parse("click #3", elements=store)
    assert parsed is not None
    assert getattr(parsed, "element", 0) == 3


def test_a_plain_dict_still_works() -> None:
    assert parse("click #3", elements={3: {"x": 1, "y": 2, "w": 3, "h": 4}}) is not None
    assert parse("click #3", elements=[3]) is not None
