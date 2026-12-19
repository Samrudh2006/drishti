"""The ladder: every rung finds the right control, and every rung refuses to guess.

Two directions per rung. The recovery: the control the person named is on screen under
a different name, or with no name and a label beside it, and the ladder finds exactly
it. The refusal: two controls could be the one they meant, and the ladder stops and
asks - it never picks, ranks or falls through to a weaker rung for a better-looking
answer.

The last group is the one that matters most: a recovered target must cost what an
exact one costs. A recovered "Delete" is irreversible and asks at every permission
level; an unnamed control stays an unnamed click; nothing a recovery does can make a
line cheaper.
"""

from __future__ import annotations

from typing import Any

from drishti.elements import ElementStore, parse_table
from drishti.engine import tiers
from drishti.engine.commands import parse_line
from drishti.structure import ladder


def row(
    n: int,
    name: str = "Save",
    role: str = "AXButton",
    x: int = 0,
    y: int = 0,
    w: int = 80,
    h: int = 24,
    **rest: Any,
) -> ladder.Row:
    return ladder.Row(number=n, role=role, name=name, rect=(x, y, w, h), **rest)


def ask(rows: list[ladder.Row], name: str, **kw: Any) -> ladder.Answer:
    return ladder.resolve(rows, name, **kw)


# --------------------------------------------------------------- rung 1: exact


def test_an_exact_name_is_found_and_beats_a_longer_one() -> None:
    answer = ask([row(1, "Save as", x=0), row(2, "Save", x=100)], "Save")
    assert answer.state == ladder.FOUND and answer.row is not None
    assert answer.row.number == 2 and answer.rung == ladder.EXACT


def test_an_exact_name_is_not_found_when_the_control_says_something_else() -> None:
    answer = ask([row(1, "Save as"), row(2, "Save all")], "Discard")
    assert answer.state == ladder.NONE and answer.row is None
    assert answer.alternatives, "a miss has to name what was on screen"


# ------------------------------------------------------------- rung 2: variant


def test_case_whitespace_a_mnemonic_and_a_trailing_colon_are_the_same_name() -> None:
    for name in ("save", "SAVE", "&Save", "Save:", "Save (Ctrl+S)", "Save\u2026"):
        answer = ask([row(1, name)], "Save")
        assert answer.state == ladder.FOUND, name
        assert answer.rung == ladder.VARIANT, name
    assert ask([row(1, "Save  ")], "Save").rung == ladder.EXACT, "trailing space is trimmed, not recovered"


def test_a_variant_is_not_a_different_word() -> None:
    """ "Saved searches" is not "Save": the letters continue, so the word is another."""
    answer = ask([row(1, "Saved searches"), row(2, "Saves")], "Save")
    assert answer.state == ladder.NONE, answer


# ----------------------------------------------------------- rung 3: contained


def test_a_name_that_contains_the_asked_one_is_recovered() -> None:
    answer = ask([row(1, "Save changes")], "Save")
    assert answer.state == ladder.FOUND and answer.row is not None
    assert answer.row.number == 1 and answer.rung == ladder.CONTAINED


def test_a_name_inside_the_asked_one_is_recovered() -> None:
    answer = ask([row(1, "Save")], "save changes")
    assert answer.state == ladder.FOUND and answer.rung == ladder.CONTAINED


def test_two_controls_that_both_carry_the_name_are_a_question_not_a_pick() -> None:
    answer = ask([row(1, "Save as"), row(2, "Save changes")], "Save")
    assert answer.state == ladder.ASK and answer.row is None
    assert {c.number for c in answer.candidates} == {1, 2}
    assert "2 controls" in answer.question


# -------------------------------------------------------------- rung 4: beside


def test_a_label_beside_an_unnamed_control_names_it() -> None:
    rows = [row(1, "Save", role="AXStaticText", x=0, y=0, w=40, h=24), row(2, "", role="AXButton", x=48, y=0)]
    answer = ask(rows, "Save")
    assert answer.state == ladder.FOUND and answer.row is not None
    assert answer.row.number == 2 and answer.rung == ladder.BESIDE
    assert answer.row.ancestor == "Save", "the word that identified it has to travel with it"


def test_a_label_above_an_unnamed_control_names_it() -> None:
    rows = [row(1, "Save", role="AXStaticText", x=0, y=0, w=80, h=20), row(2, "", role="AXButton", x=0, y=28)]
    answer = ask(rows, "Save")
    assert answer.state == ladder.FOUND and answer.row is not None and answer.row.number == 2


def test_a_label_beside_two_unnamed_controls_is_a_question() -> None:
    rows = [
        row(1, "Save", role="AXStaticText", x=0, y=0, w=40, h=60),
        row(2, "", role="AXButton", x=48, y=0, h=24),
        row(3, "", role="AXButton", x=48, y=32, h=24),
    ]
    answer = ask(rows, "Save")
    assert answer.state == ladder.ASK and {c.number for c in answer.candidates} == {2, 3}


def test_a_named_control_never_takes_its_neighbours_label() -> None:
    rows = [row(1, "Save", role="AXStaticText", x=0, y=0, w=40, h=24), row(2, "Cancel", role="AXButton", x=48, y=0)]
    answer = ask(rows, "Save")
    assert answer.state == ladder.NONE, "a control with a word of its own is never given another's"


def test_an_unnamed_control_alone_in_a_group_named_for_it_is_found() -> None:
    rows = [row(1, "", role="AXButton", ancestor="Save")]
    answer = ask(rows, "Save")
    assert answer.state == ladder.FOUND and answer.row is not None and answer.row.number == 1


def test_an_unnamed_control_in_a_group_with_others_is_a_question() -> None:
    rows = [row(1, "", role="AXButton", ancestor="Save"), row(2, "", role="AXButton", ancestor="Save")]
    answer = ask(rows, "Save")
    assert answer.state == ladder.ASK


# --------------------------------------------------------------- rung 5: reread


def test_the_frame_is_read_again_when_the_first_list_does_not_have_it() -> None:
    calls = []
    fresh = [row(1, "Save changes")]

    def reread() -> list[ladder.Row]:
        calls.append(1)
        return fresh

    answer = ask([row(9, "Cancel")], "Save", reread=reread)
    assert answer.state == ladder.FOUND and answer.row is not None and answer.row.number == 1
    assert answer.rung.startswith(ladder.REREAD) and len(calls) == 1


def test_the_frame_is_read_again_only_once() -> None:
    calls = []

    def reread() -> list[ladder.Row]:
        calls.append(1)
        return [row(1, "Cancel")]

    answer = ask([row(9, "Cancel")], "Save", reread=reread)
    assert answer.state == ladder.NONE and len(calls) == 1, "a second read is a loop"


def test_a_stale_list_is_never_trusted_even_when_it_matches_exactly() -> None:
    """An exact match on a three-second-old table is an old answer, not an exact one."""
    stale = [row(1, "Save")]
    fresh = [row(4, "Save changes")]

    answer = ask(stale, "Save", stale=True, reread=lambda: fresh)
    assert answer.state == ladder.FOUND and answer.row is not None
    assert answer.row.number == 4, "the stale exact match was used"
    assert answer.rung.startswith(ladder.REREAD)


def test_a_stale_list_with_no_way_to_read_again_asks() -> None:
    answer = ask([row(1, "Save")], "Save", stale=True)
    assert answer.state == ladder.ASK and answer.row is None


# ------------------------------------------------------------- the hard rules


def test_a_disabled_control_is_reported_and_not_routed_around() -> None:
    rows = [row(1, "Save", enabled=False), row(2, "Save changes")]
    answer = ask(rows, "Save")
    assert answer.state == ladder.ASK and answer.row is None
    assert "greyed out" in answer.question


def test_a_line_that_only_looks_may_point_at_a_disabled_control() -> None:
    answer = ask([row(1, "Save", enabled=False)], "Save", acting=False)
    assert answer.state == ladder.FOUND and answer.row is not None


def test_the_role_a_caller_needs_is_kept() -> None:
    rows = [row(1, "Save", role="AXStaticText"), row(2, "Save changes", role="AXButton")]
    assert ask(rows, "Save", roles=frozenset({"button"})).row is not None
    assert ask(rows, "Save", roles=frozenset({"edit"})).state == ladder.NONE


def test_an_empty_name_finds_nothing_rather_than_the_first_control() -> None:
    answer = ask([row(1, "Save")], "   ")
    assert answer.state == ladder.NONE and answer.row is None


# --------------------------------------------------- a recovered target costs the same


def table(*elements: dict[str, Any]) -> Any:
    rows = []
    for n, el in enumerate(elements, 1):
        entry: dict[str, Any] = {"n": n, "role": el.get("role", "AXButton"), "x": el.get("x", n * 100), "y": 0, "w": 80, "h": 24}
        for key in ("title", "label", "ancestor", "dialog"):
            if key in el:
                entry[key] = el[key]
        if el.get("enabled") is False:
            entry["enabled"] = False
        rows.append(entry)
    return parse_table({"table": "t1", "frame_seq": 1, "frame": [1000, 800], "elements": rows})


def pressed(table_: Any, wanted: str) -> Any:
    answer = ladder.resolve(ladder.rows_of(table_), wanted)
    assert answer.state == ladder.FOUND and answer.row is not None, answer
    element = ladder.element_for(answer.row, table_)
    cmd = parse_line(f"press #{answer.row.number}", width=1000, height=800, elements=table_)
    cmd.args["element"] = element
    return cmd, answer


def test_a_recovered_delete_is_irreversible_and_asks_at_every_level() -> None:
    recovered, answer = pressed(table({"title": "Delete record"}), "Delete")
    assert answer.rung == ladder.CONTAINED
    tier, _ = tiers.of(recovered)
    assert tier == tiers.IRREVERSIBLE, f"a recovered delete was priced as {tier}"
    for level in ("read_only", "confirm", "free"):
        assert tiers.before(tier, level) == (tiers.DENY if level == "read_only" else tiers.CONFIRM), level


def test_a_recovered_delete_costs_exactly_what_a_typed_one_costs() -> None:
    exact = table({"title": "Delete"})
    recovered = table({"title": "Delete record"})
    typed, _ = pressed(exact, "Delete")
    found, _ = pressed(recovered, "Delete")
    assert tiers.of(typed)[0] == tiers.of(found)[0] == tiers.IRREVERSIBLE


def test_a_label_that_says_delete_raises_an_unnamed_control() -> None:
    recovered, _ = pressed(
        table({"title": "Delete", "role": "AXStaticText", "x": 0}, {"title": "", "x": 90}), "Delete"
    )
    assert tiers.of(recovered)[0] == tiers.IRREVERSIBLE


def test_a_label_that_says_nothing_risky_leaves_an_unnamed_control_changing() -> None:
    """Recovery may raise what a line costs and never lower it."""
    recovered, answer = pressed(
        table({"title": "Options", "role": "AXStaticText", "x": 0}, {"title": "", "x": 90}), "Options"
    )
    assert answer.rung == ladder.BESIDE
    assert tiers.of(recovered)[0] == tiers.CHANGING, "an unnamed control was made to look named"


def test_a_recovered_ordinary_button_is_local_like_a_typed_one() -> None:
    recovered, _ = pressed(table({"title": "Save changes"}), "Save")
    assert tiers.of(recovered)[0] == tiers.LOCAL


def test_a_recovered_close_is_a_close_and_asks_like_one() -> None:
    """The case that looked like a hole: "Close" recovered as "Close all tabs".

    The commitment classes landed with the tiers, and a control that closes something
    is one of them, so the word does not have to be in the risk list for the line to be
    irreversible. A name that had to be inferred is priced exactly like a name that was
    given: both ask at every permission level, and neither is a quiet click.
    """
    recovered, answer = pressed(table({"title": "Close all tabs"}), "Close")
    assert answer.rung == ladder.CONTAINED
    assert tiers.of(recovered)[0] == tiers.IRREVERSIBLE
    exact, _ = pressed(table({"title": "Close"}), "Close")
    assert tiers.of(recovered)[0] == tiers.of(exact)[0] == tiers.IRREVERSIBLE
    for level in ("read_only", "confirm", "free"):
        assert tiers.before(tiers.IRREVERSIBLE, level) == (tiers.DENY if level == "read_only" else tiers.CONFIRM), level


def test_a_pixel_click_is_still_changing() -> None:
    cmd = parse_line("click 40 60", width=1000, height=800)
    assert tiers.of(cmd)[0] == tiers.CHANGING


def test_the_store_hands_the_ladder_the_rows_of_the_newest_table() -> None:
    store = ElementStore()
    store.put(table({"title": "Save changes"}))
    assert store.latest is not None
    answer = ladder.resolve(ladder.rows_of(store.latest), "Save")
    assert answer.state == ladder.FOUND
