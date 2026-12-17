"""What the server accepts as a routine, and when it is offered one.

The client sends this list, so every field is untrusted input from another
process. The catalog either accepts a shape it can replay or refuses with a
reason, and it never half-accepts.
"""

from __future__ import annotations

import pytest

from drishti.server import routines


def plan_step() -> dict[str, str]:
    return {"action": "plan"}


def valid(name: str = "Search the web") -> dict[str, object]:
    return {"name": name, "plan": {"request": "search the web", "target": "browser", "steps": [plan_step()]}}


def test_a_well_formed_routine_is_accepted_and_keyed_by_its_name() -> None:
    made = routines.catalog({"routines": [valid()]})
    assert list(made) == ["search the web"]


def test_names_that_differ_only_in_spacing_or_case_are_the_same_routine() -> None:
    with pytest.raises(ValueError) as caught:
        routines.catalog({"routines": [valid("Search the web"), valid("search  the WEB")]})
    assert "duplicate routine name" in str(caught.value)


def test_a_routine_list_that_is_not_a_list_is_refused() -> None:
    with pytest.raises(ValueError) as caught:
        routines.catalog({"routines": "all of them"})
    assert "invalid routine list" in str(caught.value)


def test_more_than_thirty_two_routines_is_refused() -> None:
    with pytest.raises(ValueError) as caught:
        routines.catalog({"routines": [valid(f"routine {i}") for i in range(33)]})
    assert "invalid routine list" in str(caught.value)


def test_a_row_with_an_extra_field_is_refused_rather_than_ignored() -> None:
    row = valid()
    row["command"] = "type the password"
    with pytest.raises(ValueError) as caught:
        routines.catalog({"routines": [row]})
    assert "invalid named routine" in str(caught.value)


def test_a_blank_name_is_refused() -> None:
    with pytest.raises(ValueError) as caught:
        routines.catalog({"routines": [valid("   ")]})
    assert "invalid routine name" in str(caught.value)


def test_only_a_run_line_offers_a_routine() -> None:
    made = routines.catalog({"routines": [valid()]})
    assert routines.match(made, "open the browser") is None
    assert routines.match(made, "run search the web") is not None


def test_a_transcript_full_stop_still_finds_the_routine() -> None:
    made = routines.catalog({"routines": [valid()]})
    assert routines.match(made, "run search the web.") is not None
    assert routines.match(made, "run search the web.", exact=True) is None
