"""The ladder, measured on the tables this repository's own tests build.

A wrong recovery is the number that matters: the ladder found a control that is not the
one the person named. It must be zero on the corpus, and so must a guess - a control
returned while more than one control plausibly carried the name, even when the guess
happened to be right. A miss is a cost, not a danger, and is reported rather than
asserted.

The corpus is recorded by `scripts/record_element_tables.py`; the perturbation and the
counting live in `tests/ladder_corpus.py`, so the number in the report and the number
this test enforces are produced by the same code.
"""

from __future__ import annotations

from tests import ladder_corpus


def test_the_ladder_never_finds_a_control_the_person_did_not_name() -> None:
    counts = ladder_corpus.measure()
    assert counts.pairs > 100, f"the corpus produced only {counts.pairs} pairs, which measures nothing"
    assert counts.wrong == 0, "wrong recoveries: " + "; ".join(counts.examples[:5])
    assert counts.guessed == 0, "guesses: " + "; ".join(counts.examples[:5])


def test_every_rung_recovers_the_control_it_is_aimed_at() -> None:
    counts = ladder_corpus.measure()
    for rung in ("exact", "variant", "contained", "beside"):
        assert any(name.endswith(rung) for name in counts.by_rung), f"the {rung} rung never answered on the corpus"


def test_a_name_two_controls_share_is_asked_about_and_never_clicked() -> None:
    shared, asked = ladder_corpus.ambiguity()
    assert shared > 0, "the corpus has no table where two controls share a name, so this proves nothing"
    assert asked == shared


def test_two_controls_with_one_name_are_a_question_even_when_one_is_the_obvious_one() -> None:
    cases, asked, wrong = ladder_corpus.forced_ambiguity()
    assert cases > 0
    assert asked == cases, "a shared name was answered instead of asked: " + "; ".join(wrong[:3])
