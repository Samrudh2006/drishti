"""The three edges of the name rungs: two scripts, a label in front, a word said twice.

The ladder reads a name four ways - exact, variant, contained, beside - and each of the
edges below is a case the ordinary tests do not reach. They were named in the complaints
table as "check what happens", so what is written here is what happens, and the two that
were misses now have a fix:

* two controls whose names normalise to one string. NFKC and case folding already merge
  a fullwidth name with a plain one, and the ladder asks when both are on screen rather
  than picking one. What did not merge was a Cyrillic or Greek letter drawn like a Latin
  one: a control titled "Ѕave" was not found at all when a person said "Save", although
  the two are the same word on screen. The variant rung now reads lookalikes with the
  same table the risk gate uses, and a Russian word stays Russian.
* a label in front of the control rather than after it. This already worked - the rung
  reads geometry, and left, right, above and below are the same distance - and it is
  pinned here so it stays working.
* an OCR line with the name twice. A control titled "Save Save" was found, but an
  unnamed control beside a label reading "Save Save" was not, because the label had to
  equal the name exactly. OCR does repeat a word on one line, so a label now counts when
  every word of it is the name. A toolbar line that carries the name among others still
  does not count: "File Edit Save" is a line, not a button's label.
"""

from __future__ import annotations

from typing import Any

import pytest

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


def text(n: int, name: str, x: int, y: int, w: int = 40, h: int = 20) -> ladder.Row:
    return ladder.Row(number=n, role="AXStaticText", name=name, rect=(x, y, w, h))


# -- one name, two scripts -------------------------------------------------------


def test_two_controls_that_normalise_to_one_name_are_a_question() -> None:
    """Fullwidth and plain read the same, so the ladder does not choose between them."""
    answer = ladder.resolve([row(1, "\uff33ave", x=10), row(2, "Save", x=200)], "ＳAVE")
    assert answer.state == ladder.ASK, answer
    assert [candidate.number for candidate in answer.candidates] == [1, 2]
    assert "2 controls could be" in answer.question


def test_a_micro_sign_and_a_greek_mu_are_one_name() -> None:
    """The two characters are different code points and the same glyph."""
    answer = ladder.resolve([row(1, "5\u00b5m", x=10), row(2, "5\u03bcm", x=200)], "5\u039cm")
    assert answer.state == ladder.ASK, answer
    assert len(answer.candidates) == 2


def test_the_exact_spelling_still_wins_over_one_that_only_normalises_to_it() -> None:
    answer = ladder.resolve([row(1, "\uff33ave", x=10), row(2, "Save", x=200)], "Save")
    assert answer.state == ladder.FOUND
    assert (answer.rung, answer.row.number) == (ladder.EXACT, 2)


def test_a_control_titled_with_a_lookalike_is_found_by_the_word_a_person_reads() -> None:
    """Cyrillic Ѕ is drawn like an S. The person says "Save" and means this button."""
    answer = ladder.resolve([row(1, "\u0405ave")], "Save")
    assert answer.state == ladder.FOUND, answer
    assert (answer.rung, answer.row.number) == (ladder.VARIANT, 1)


def test_a_lookalike_and_the_real_word_are_a_question_when_neither_is_spelled_as_asked() -> None:
    answer = ladder.resolve([row(1, "\u0405ave", x=10), row(2, "Save", x=200)], "SAVE")
    assert answer.state == ladder.ASK, answer
    assert len(answer.candidates) == 2


def test_a_russian_word_does_not_become_an_english_one() -> None:
    """The letters without a Latin twin are left alone: "Стоп" is not "Stop"."""
    answer = ladder.resolve([row(1, "\u0421\u0442\u043e\u043f")], "Stop")
    assert answer.state == ladder.NONE, answer


# -- a label in front of the control --------------------------------------------


@pytest.mark.parametrize(
    ("label", "control", "why"),
    [
        ((10, 10), (56, 10), "the label is to the left, before the control in reading order"),
        ((56, 10), (10, 10), "the label is to the right, as a right-to-left app draws it"),
        ((10, 10), (10, 36), "the label is above the control"),
        ((10, 36), (10, 10), "the label is below the control"),
    ],
)
def test_a_label_beside_the_control_names_it_whichever_side_it_is_on(
    label: tuple[int, int], control: tuple[int, int], why: str
) -> None:
    answer = ladder.resolve([text(1, "Save", *label), row(2, "", x=control[0], y=control[1], w=20)], "Save")
    assert answer.state == ladder.FOUND, why
    assert (answer.rung, answer.row.number, answer.row.ancestor) == (ladder.BESIDE, 2, "Save"), why


def test_a_label_that_is_not_next_to_the_control_does_not_name_it() -> None:
    """Geometry still gates the rung: the word has to be beside it to belong to it."""
    answer = ladder.resolve([text(1, "Save", 10, 400), row(2, "", x=10, y=10, w=20)], "Save")
    assert answer.state == ladder.NONE, answer


# -- a name said twice on one line ----------------------------------------------


@pytest.mark.parametrize("label", ["Save Save", "Save  Save", "save save", "Save"])
def test_a_label_that_repeats_the_name_names_the_control(label: str) -> None:
    answer = ladder.resolve([text(1, label, 10, 10), row(2, "", x=56, y=10, w=20)], "Save")
    assert answer.state == ladder.FOUND, label
    assert (answer.rung, answer.row.ancestor) == (ladder.BESIDE, label)


def test_a_toolbar_line_that_carries_the_name_does_not_name_the_control() -> None:
    """ "File Edit Save" is a row of a menu bar. Naming a button after it would be a guess."""
    answer = ladder.resolve([text(1, "File Edit Save", 10, 10, w=200), row(2, "", x=10, y=40, w=20)], "Save")
    assert answer.state == ladder.NONE, answer
    assert answer.alternatives == ("statictext 'File Edit Save'",)


def test_a_control_titled_with_the_name_twice_is_still_that_control() -> None:
    answer = ladder.resolve([row(1, "Save Save")], "Save")
    assert answer.state == ladder.FOUND, answer
    assert (answer.rung, answer.row.number) == (ladder.CONTAINED, 1)


def test_two_unnamed_controls_each_beside_their_own_repeated_label_are_a_question() -> None:
    answer = ladder.resolve(
        [
            text(1, "Save Save", 10, 10),
            row(2, "", x=56, y=10, w=20),
            text(3, "Save Save", 10, 60),
            row(4, "", x=56, y=60, w=20),
        ],
        "Save",
    )
    assert answer.state == ladder.ASK, answer
    assert [candidate.number for candidate in answer.candidates] == [2, 4]
