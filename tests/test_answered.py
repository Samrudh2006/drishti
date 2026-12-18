"""A confirmation a person answered, not a prompt that was shown.

Row 30 of the audit, in his words. What the wire carried before this was
`{"approved": true}` and nothing else, so the brain could not tell a hardware click
on the Yes button from a headless runner, an unattended client, a timeout written
down as a yes, or a reply replayed from an earlier question. Each test here is one
of those shapes, and each one has to be refused.
"""

from __future__ import annotations

import pytest

from drishti.engine import answered
from drishti.engine.confirmation import Confirmation


def click(**over: object) -> dict:
    evidence = {
        "how": "click",
        "attested": True,
        "at": 12.0,
        "shown_at": 10.0,
        "point": [40, 60],
        "inside": True,
        "window": "q-1",
    }
    evidence.update(over)
    return {"approved": True, "confirm_id": "q-1", "evidence": evidence}


# ------------------------------------------------------------------ what counts


def test_a_hardware_click_inside_the_button_is_an_answer() -> None:
    ok, why, tier = answered.verdict(click(), confirm_id="q-1")
    assert ok is True
    assert tier == answered.ATTESTED
    assert why == "you confirmed it"


def test_a_click_on_no_is_a_no_not_a_refusal_to_answer() -> None:
    ok, why, tier = answered.verdict({**click(), "approved": False}, confirm_id="q-1")
    assert ok is False
    assert tier == answered.ATTESTED
    assert "did not confirm" in why


# ------------------------------------------------------------ what does not count


def test_a_prompt_that_was_shown_and_answered_with_nothing_is_not_an_answer() -> None:
    ok, why, tier = answered.verdict({"approved": True}, confirm_id="q-1")
    assert ok is False
    assert tier == answered.NONE
    assert "nothing shows a person answered" in why


def test_a_bare_bool_from_an_older_client_is_a_remote_answer() -> None:
    ok, why, tier = answered.verdict(True, require="any")
    assert ok is True
    assert tier == answered.REMOTE
    # The same bool is not enough for a mandatory approval on this desktop.
    assert answered.verdict(True)[0] is False


def test_an_input_windows_did_not_see_from_a_device_is_not_an_answer() -> None:
    ok, why, tier = answered.verdict(click(attested=False), confirm_id="q-1")
    assert ok is False and tier == answered.NONE
    assert "not from a person's mouse or keyboard" in why


def test_a_click_outside_the_buttons_is_not_an_answer() -> None:
    ok, why, tier = answered.verdict(click(inside=False), confirm_id="q-1")
    assert ok is False and tier == answered.NONE
    assert "outside the buttons" in why


def test_input_from_before_the_question_opened_is_not_an_answer() -> None:
    ok, why, tier = answered.verdict(click(at=9.0, shown_at=10.0), confirm_id="q-1")
    assert ok is False and tier == answered.NONE
    assert "before I asked" in why


def test_an_answer_to_another_question_is_not_an_answer_to_this_one() -> None:
    ok, why, tier = answered.verdict(click(), confirm_id="q-2")
    assert ok is False and tier == answered.NONE
    assert "different question" in why


def test_a_word_nobody_defined_is_not_a_way_of_answering() -> None:
    ok, why, tier = answered.verdict(click(how="script"), confirm_id="q-1")
    assert ok is False and tier == answered.NONE


def test_a_timeout_is_a_no_with_no_evidence() -> None:
    ok, why, tier = answered.verdict(None, confirm_id="q-1")
    assert ok is False and tier == answered.NONE


# --------------------------------------------------------- through the question


def test_the_question_itself_refuses_a_yes_nothing_attests() -> None:
    question = Confirmation(opened_at=10.0, require="attested", confirm_id="q-1")
    approved, why = question.answer({"approved": True, "confirm_id": "q-1"})
    assert approved is False
    assert "nothing shows a person answered" in why


def test_the_question_itself_takes_an_attested_yes() -> None:
    question = Confirmation(opened_at=10.0, require="attested", confirm_id="q-1")
    approved, why = question.answer(click(), now=12.0)
    assert approved is True
    assert why == "you confirmed it"


def test_an_ordinary_question_keeps_the_meaning_it_had() -> None:
    question = Confirmation(opened_at=10.0)  # require defaults to "any"
    assert question.answer({"approved": True, "source": "phone"})[0] is True


@pytest.mark.parametrize("how", ["click", "key"])
def test_both_ways_a_person_answers_are_answers(how: str) -> None:
    ok, _, tier = answered.verdict(click(how=how), confirm_id="q-1")
    assert ok is True and tier == answered.ATTESTED


def test_the_log_line_says_what_was_done() -> None:
    evidence = answered.Evidence.read(click()["evidence"])
    assert evidence is not None
    assert evidence.sentence() == "click at 40,60"
