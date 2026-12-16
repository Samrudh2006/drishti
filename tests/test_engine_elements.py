"""What the element table does, pinned before it moves into our tree.

The table is what lets the agent act on an element by id instead of guessing a
pixel, and it is also a privacy boundary: a model only ever sees elements whose
centre is inside the frame it was shown. Both halves are pinned here.

The module is named once, so pointing ELEMENTS at our module runs the same tests.
"""

from __future__ import annotations

import asyncio
import importlib
import os
from typing import Any

import pytest

ELEMENTS = os.environ.get("DRISHTI_ELEMENTS_MODULE", "vendored.elements")


def mod() -> Any:
    return importlib.import_module(ELEMENTS)


def element(n: int = 1, role: str = "AXButton", x: int = 0, y: int = 0, w: int = 10, h: int = 10, **rest: Any) -> dict:
    return dict(n=n, role=role, x=x, y=y, w=w, h=h, **rest)


def payload(**rest: Any) -> dict:
    data: dict[str, Any] = {"table": "t1", "frame_seq": 3, "frame": [100, 50], "elements": [element()]}
    data.update(rest)
    return data


def table(**rest: Any) -> Any:
    return mod().parse_table(payload(**rest))


# ------------------------------------------------------------- one line of text


def test_a_text_field_is_reduced_to_one_printable_line() -> None:
    clean = mod()._clean_text
    assert clean("  Search   the   web  ") == "Search the web"
    assert clean("two\nlines") == "two lines"
    assert clean("tab\there") == "tab here"


def test_a_format_character_is_dropped_rather_than_spaced() -> None:
    """ "Se\u200bnd" must read as Send to the safety gate, not "Se nd"."""
    assert mod()._clean_text("Se\u200bnd") == "Send"


def test_a_control_character_becomes_a_space() -> None:
    assert mod()._clean_text("a\x00b") == "a b"


def test_text_that_is_empty_or_not_text_is_nothing() -> None:
    clean = mod()._clean_text
    assert clean("") is None
    assert clean("   ") is None
    assert clean(None) is None
    assert clean(7) is None


def test_a_long_label_is_capped() -> None:
    assert len(mod()._clean_text("x" * 500)) == 200


def test_only_a_plain_integer_is_a_number() -> None:
    whole = mod()._int
    assert whole(3) == 3
    assert whole(True) is None, "a bool is not an element id"
    assert whole("3") is None
    assert whole(2**31) is None
    assert whole(-(2**31)) == -(2**31)


# ----------------------------------------------------------------- the table


def test_a_table_answers_by_id_and_length_and_frame_size() -> None:
    t = table()
    assert len(t) == 1
    assert t.get(1)["role"] == "AXButton"
    assert t.get(99) is None
    assert t.fits(100, 50) is True
    assert t.fits(101, 50) is False


def test_a_prompt_line_names_the_element_and_its_centre_in_pixels() -> None:
    t = table(elements=[element(n=2, role="AXButton", x=10, y=20, w=10, h=10, title="Search")])
    assert t.lines() == ['#2 button "Search" @15,25']


def test_a_prompt_line_carries_the_value_when_it_differs_from_the_name() -> None:
    t = table(elements=[element(n=1, role="AXTextField", title="Search", value="shoes")])
    assert t.lines() == ['#1 textfield "Search" = "shoes" @5,5']


def test_a_prompt_line_does_not_repeat_a_value_that_is_the_name() -> None:
    t = table(elements=[element(n=1, role="AXTextField", title="shoes", value="shoes")])
    assert t.lines() == ['#1 textfield "shoes" @5,5']


def test_a_disabled_element_says_so() -> None:
    t = table(elements=[element(n=1, enabled=False, title="Send")])
    assert t.lines() == ['#1 button "Send" (disabled) @5,5']


def test_a_prompt_line_can_be_in_the_thousand_unit_grid() -> None:
    t = table(elements=[element(n=1, x=40, y=20, w=20, h=10, title="A")])
    assert t.lines(space="norm1000") == ['#1 button "A" @500,500']


def test_prompt_lines_stop_at_the_limit_they_are_given() -> None:
    t = table(elements=[element(n=i, x=i, y=0) for i in range(1, 6)])
    assert len(t.lines(limit=2)) == 2


def test_the_state_text_joins_named_elements_and_skips_empty_ones() -> None:
    t = table(
        elements=[
            element(n=1, role="AXButton", title="Send"),
            element(n=2, role="AXGroup", x=20),
            element(n=3, role="AXTextField", x=40, title="Search", value="shoes"),
        ]
    )
    assert t.state_text() == 'button "Send"; textfield "Search" = "shoes"'


# ---------------------------------------------------------- reading a payload


def test_a_well_formed_payload_becomes_a_table() -> None:
    t = table()
    assert (t.table, t.frame_seq, t.width, t.height) == ("t1", 3, 100, 50)
    assert t.truncated is False


@pytest.mark.parametrize(
    "bad",
    [
        {"table": ""},
        {"table": "x" * 65},
        {"table": 7},
        {"frame_seq": -1},
        {"frame_seq": "3"},
        {"frame": [100]},
        {"frame": [0, 50]},
        {"frame": [100, -1]},
        {"elements": "no"},
    ],
)
def test_a_malformed_payload_is_refused(bad: dict) -> None:
    with pytest.raises(ValueError):
        mod().parse_table(payload(**bad))


def test_an_oversized_wire_table_is_refused_outright() -> None:
    many = [element(n=i, x=i % 90) for i in range(1, 302)]
    with pytest.raises(ValueError):
        mod().parse_table(payload(elements=many))


@pytest.mark.parametrize(
    "bad",
    [
        element(n=0),
        element(n=1, role=None),
        element(n=1, x="10"),
        "not a dict",
    ],
)
def test_a_malformed_element_is_refused(bad: Any) -> None:
    with pytest.raises(ValueError):
        mod().parse_table(payload(elements=[bad]))


def test_an_element_with_no_size_is_dropped_rather_than_refused() -> None:
    """A zero-width element has nothing to click; it is left out, not an error."""
    t = table(elements=[element(n=1, x=10), element(n=2, w=0, x=20), element(n=3, h=-1, x=40)])
    assert sorted(t.elements) == [1]


def test_a_duplicate_id_is_refused() -> None:
    with pytest.raises(ValueError):
        mod().parse_table(payload(elements=[element(n=1), element(n=1, x=30)]))


def test_an_element_the_frame_does_not_show_is_dropped() -> None:
    """Its centre outside the frame means the model never saw it."""
    t = table(elements=[element(n=1, x=0, y=0), element(n=2, x=95, y=0, w=20, h=10)])
    assert sorted(t.elements) == [1]


def test_an_element_straddling_the_edge_is_kept_when_its_centre_is_inside() -> None:
    t = table(elements=[element(n=1, x=95, y=0, w=8, h=10)])
    assert sorted(t.elements) == [1]


def test_the_text_keys_are_kept_and_cleaned() -> None:
    t = table(elements=[element(n=1, title="  Send  ", label="L", placeholder="P", id="i", value="v", help="h")])
    el = t.get(1)
    assert el["title"] == "Send"
    assert (el["label"], el["placeholder"], el["id"], el["value"], el["help"]) == ("L", "P", "i", "v", "h")


def test_an_unknown_key_on_an_element_is_not_kept() -> None:
    t = table(elements=[element(n=1, secret="do not carry this")])
    assert "secret" not in t.get(1)


def test_a_table_is_capped_and_marked_truncated_when_elements_are_left_out() -> None:
    many = [element(n=i, x=i % 90) for i in range(1, 200)]
    t = mod().parse_table(payload(elements=many))
    assert len(t) == 150
    assert t.truncated is True


def test_a_payload_that_says_it_is_truncated_is_kept_truncated() -> None:
    assert table(truncated=True).truncated is True


# ---------------------------------------------------------------- the store


def test_the_store_keeps_the_newest_table() -> None:
    store = mod().ElementStore()
    assert store.for_frame(100, 50) is None
    t = table()
    store.put(t)
    assert store.latest is t
    assert store.received == 1
    assert store.for_frame(100, 50) is t
    assert store.for_frame(101, 50) is None
    store.clear()
    assert store.latest is None


def test_an_unchanged_update_advances_the_frame_of_the_table_it_names() -> None:
    store = mod().ElementStore()
    store.put(table(frame_seq=3))
    store.receive({"unchanged": True, "table": "t1", "frame_seq": 9, "frame": [100, 50]})
    assert store.latest.frame_seq == 9
    assert store.received == 2


def test_an_unchanged_update_for_another_table_or_frame_is_ignored() -> None:
    store = mod().ElementStore()
    store.put(table(frame_seq=3))
    store.receive({"unchanged": True, "table": "other", "frame_seq": 9, "frame": [100, 50]})
    store.receive({"unchanged": True, "table": "t1", "frame_seq": 9, "frame": [10, 10]})
    assert store.latest.frame_seq == 3


def test_an_unchanged_update_with_no_table_yet_is_ignored() -> None:
    store = mod().ElementStore()
    store.receive({"unchanged": True, "table": "t1", "frame_seq": 1, "frame": [100, 50]})
    assert store.latest is None


def test_a_full_payload_replaces_the_table() -> None:
    store = mod().ElementStore()
    store.put(table(frame_seq=1))
    store.receive(payload(table="t2", frame_seq=5))
    assert (store.latest.table, store.latest.frame_seq) == ("t2", 5)


def test_waiting_for_new_contents_returns_the_next_table() -> None:
    async def go() -> Any:
        store = mod().ElementStore()
        first = table(frame_seq=1)
        store.put(first)

        async def later() -> None:
            await asyncio.sleep(0.01)
            store.put(table(frame_seq=2))

        task = asyncio.create_task(later())
        found = await store.next_table(first)
        await task
        return found

    assert asyncio.run(go()).frame_seq == 2


def test_waiting_for_a_frame_returns_the_table_for_that_size() -> None:
    async def go() -> Any:
        store = mod().ElementStore()
        store.put(table(frame_seq=5))
        return await store.wait_for(5, 100, 50)

    assert asyncio.run(go()).frame_seq == 5


def test_waiting_for_a_frame_gives_up_when_the_table_is_older_than_asked() -> None:
    """A client that has sent nothing is not waited on for its full timeout."""

    async def go() -> Any:
        store = mod().ElementStore()
        store.put(table(frame_seq=1))
        return await store.wait_for(9, 100, 50, timeout=0.05)

    assert asyncio.run(go()).frame_seq == 1, "the newest table is returned even when it is older"


def test_waiting_for_a_frame_with_no_table_returns_nothing() -> None:
    async def go() -> Any:
        return await mod().ElementStore().wait_for(1, 100, 50, timeout=0.01)

    assert asyncio.run(go()) is None
