"""The decision layer's contracts: what a question looks like on the wire, what it
refuses, and what a malformed answer does.

This layer decides whether an action is safe, so its refusals are the product's
behaviour rather than an implementation detail.
"""

from __future__ import annotations

import asyncio

import pytest

from drishti.decide import openai_decisions, structured
from drishti.decide.base import Question


def test_a_choice_question_carries_its_options_as_values() -> None:
    item = openai_decisions.question(
        Question(name="risk", kind="choice", instructions="is it risky?", options=["low", "high"])
    )
    assert item["type"] == "choice"
    assert item["choices"] == [{"value": "low"}, {"value": "high"}]


def test_a_score_question_carries_one_level_per_point() -> None:
    item = openai_decisions.question(Question(name="how", kind="score", instructions="how bad?", levels=4))
    assert [level["label"] for level in item["levels"]] == ["0", "1", "2", "3"]


def test_this_adapter_only_serves_the_model_it_is_written_for() -> None:
    with pytest.raises(ValueError) as caught:
        openai_decisions.create("gpt-5", None)
    assert "gpt-6-luna" in str(caught.value)


def test_no_questions_means_no_request_at_all() -> None:
    decisions = openai_decisions.OpenAIDecisions(api_key="unused")
    assert asyncio.run(decisions.decide([])) == []


def test_two_questions_with_one_name_are_refused_before_anything_is_sent() -> None:
    questions = [
        Question(name="risk", kind="predicate", instructions="a"),
        Question(name="risk", kind="predicate", instructions="b"),
    ]
    with pytest.raises(ValueError) as caught:
        structured.validate(questions)
    assert "Duplicate question name" in str(caught.value)


def test_a_choice_with_fewer_than_two_distinct_options_is_refused() -> None:
    with pytest.raises(ValueError) as caught:
        structured.validate([Question(name="k", kind="choice", instructions="x", options=["only"])])
    assert "at least two distinct options" in str(caught.value)


def test_a_score_outside_two_to_ten_levels_is_refused() -> None:
    with pytest.raises(ValueError):
        structured.validate([Question(name="k", kind="score", instructions="x", levels=1)])


def test_a_probability_outside_zero_to_one_is_refused() -> None:
    assert structured.number(0.5) == 0.5
    with pytest.raises(ValueError):
        structured.number(1.5)
    with pytest.raises(ValueError):
        structured.number(True)


def test_answers_that_do_not_cover_every_question_are_refused() -> None:
    questions = [Question(name="risk", kind="predicate", instructions="a")]
    with pytest.raises(ValueError) as caught:
        structured.answers(questions, [{"name": "other", "type": "predicate"}], "test", 0.0)
    assert "Incomplete or duplicate decision answers" in str(caught.value)


def test_an_answer_that_is_not_a_row_is_refused_with_a_sentence() -> None:
    with pytest.raises(ValueError) as caught:
        structured.answers([Question(name="risk", kind="predicate", instructions="a")], "not a list", "test", 0.0)
    assert "must be a list" in str(caught.value)
