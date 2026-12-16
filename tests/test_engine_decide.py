"""What the decider package answers, pinned before it moves into our tree.

A decider answers small typed questions about what is on screen and what the
user meant. Two things about it are load-bearing and both are testable without a
network: the offline decider's idea of what is risky (it decides whether the
safety gate asks before acting), and the validation of a remote backend's reply
(a malformed answer must be refused, never read as "no risk").

The package is named once, so pointing DECIDE at our package runs the same tests.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
from typing import Any

import pytest

DECIDE = os.environ.get("DRISHTI_DECIDE_PACKAGE", "drishti.decide")


def sub(name: str) -> Any:
    return importlib.import_module(f"{DECIDE}.{name}")


def pkg() -> Any:
    return importlib.import_module(DECIDE)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# ------------------------------------------------------------------ the contract


def test_the_contract_names_what_a_backend_must_do() -> None:
    base = sub("base")
    assert base.Decider is not None
    assert issubclass(base.MalformedDecision, ValueError)


def test_a_question_has_a_name_a_kind_and_instructions() -> None:
    base = sub("base")
    q = base.Question(name="step_done", kind="predicate", instructions="did it happen?")
    assert (q.name, q.kind, q.options, q.levels) == ("step_done", "predicate", None, None)


def test_the_five_standard_questions_keep_their_names_and_kinds() -> None:
    base = sub("base")
    assert base.addressed_to_agent().kind == "predicate"
    assert base.step_done().kind == "predicate"
    assert base.needs_replan().kind == "predicate"
    assert base.target(["a", "b"]).kind == "choice"
    assert base.target(["a", "b"]).options == ["a", "b"]
    assert base.risk().kind == "score"
    assert base.risk().levels == 5
    assert base.risk(levels=9).levels == 9


def test_the_risk_question_says_which_actions_are_high_risk() -> None:
    """The wording is the model's only instruction; it has to list the cases."""
    instructions = sub("base").risk().instructions
    for word in ("send", "email", "delet", "purchase", "password"):
        assert word in instructions.lower()
    assert "Everything else is low" in instructions


def test_the_risk_question_leaves_ordinary_editing_out_of_the_risky_list() -> None:
    instructions = sub("base").risk().instructions.lower()
    assert "opening" in instructions and "scrolling" in instructions


# --------------------------------------------------------------------- offline


@pytest.mark.parametrize(
    "text",
    [
        "Send the email",
        "click Delete",
        "Delete Report 12",
        "Buy now",
        "Place your order",
        "transfer the money",
        "type my password",
        "sign in",
        "log in to the account",
        "Cancel subscription",
        "empty the trash",
        "rm -rf the folder",
    ],
)
def test_an_irreversible_action_is_risky(text: str) -> None:
    assert sub("local").risky(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "open the browser",
        "scroll down",
        "type hello into the box",
        "save the file",
        "click Cancel",
        "postcard from Spain",
        "a payload of data",
        "Deleted Items",
        "spending report",
    ],
)
def test_an_ordinary_action_is_not_risky(text: str) -> None:
    """Words that merely start like a risky one must not match."""
    assert sub("local").risky(text) is False


def test_a_risk_word_hidden_by_fullwidth_letters_is_still_read() -> None:
    assert sub("local").risky("Ｓｅｎｄ the report") is True


def test_a_risk_word_with_a_dotted_i_is_still_read() -> None:
    """Casefolding Turkish İ leaves a combining dot inside the word."""
    assert sub("local").risky("submi̇t the form") is True


def test_a_risk_word_drawn_with_cyrillic_lookalikes_is_still_read() -> None:
    assert sub("local").risky("Ѕеnd it") is True


def test_a_risk_word_with_invisible_characters_inside_it_is_still_read() -> None:
    assert sub("local").risky("Sen\u200bd the report") is True


def test_a_safe_accented_word_is_not_read_as_a_risky_one() -> None:
    """ "pagó" (paid) is not "pago" (payment); the accented copy is left alone."""
    assert sub("local").risky("el cliente pagó ayer") is False


def test_a_risky_word_in_another_language_is_read() -> None:
    local = sub("local")
    assert local.risky("envía el correo") is True
    assert local.risky("lösche die Datei") is True
    assert local.risky("отправь сообщение") is True


def test_a_risky_word_in_a_script_without_spaces_is_read() -> None:
    local = sub("local")
    assert local.risky("发送邮件") is True
    assert local.risky("送信する") is True


def test_a_request_to_the_assistant_reads_as_addressed_to_it() -> None:
    assert sub("local").imperative("can you open the browser") is True


def test_a_line_that_names_the_assistant_reads_as_addressed_to_it() -> None:
    assert sub("local").imperative("drishti, open the browser") is True


def test_background_talk_does_not_read_as_addressed_to_it() -> None:
    assert sub("local").imperative("so anyway I told him about the weather") is False


def test_a_risky_line_scores_the_top_of_the_scale() -> None:
    assert sub("local").risk_level("Send it", 5) == 4.0
    assert sub("local").risk_level("Send it", 9) == 8.0


def test_a_mild_line_scores_the_middle_and_a_plain_one_zero() -> None:
    local = sub("local")
    assert local.risk_level("save the file", 5) == 2.0
    assert local.risk_level("look at the picture", 5) == 0.0


def test_a_button_that_backs_out_of_a_dialog_is_recognised_in_any_language() -> None:
    backs_out = sub("local").BACKS_OUT
    for name in ("Cancel", "Not now", "Don't save", "Close", "Cancelar", "Abbrechen", "取消", "キャンセル"):
        assert backs_out.search(name), name


def test_a_button_name_that_is_itself_risky_is_not_a_back_out() -> None:
    assert sub("local").BACKS_OUT.search("Cancel subscription") is None


def test_the_offline_decider_answers_each_kind_of_question() -> None:
    base, local = sub("base"), sub("local")
    questions = [base.addressed_to_agent(), base.risk(), base.target(["Send", "Search"])]
    answers = run(local.LocalDecider().decide(questions, text="send the email now"))
    assert [a.name for a in answers] == ["addressed_to_agent", "risk", "target"]
    assert answers[0].probability == 0.85
    assert answers[1].score == 4.0
    assert answers[2].choice == "Send", "the option sharing words with the text wins"


def test_the_offline_decider_calls_background_talk_unlikely_to_be_addressed() -> None:
    base = sub("base")
    answers = run(sub("local").LocalDecider().decide([base.addressed_to_agent()], text="he said hello"))
    assert answers[0].probability == 0.3


def test_the_offline_decider_leaves_an_unknown_predicate_at_half() -> None:
    base = sub("base")
    q = base.Question(name="something_new", kind="predicate", instructions="?")
    assert run(sub("local").LocalDecider().decide([q], text="anything"))[0].probability == 0.5


def test_choice_probabilities_add_up_and_carry_the_backend_name() -> None:
    base = sub("base")
    answers = run(sub("local").LocalDecider().decide([base.target(["Send", "Search"])], text="search please"))
    answer = answers[0]
    assert abs(sum(answer.probabilities.values()) - 1.0) < 1e-9
    assert answer.backend == "local"
    assert answer.latency_ms >= 0


def test_a_choice_with_no_options_has_no_choice() -> None:
    base = sub("base")
    q = base.Question(name="target", kind="choice", instructions="?", options=None)
    assert run(sub("local").LocalDecider().decide([q], text="x"))[0].choice is None


def test_the_offline_decider_needs_no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """It is the fallback for a machine with no key and no connection."""
    base = sub("base")
    local = sub("local")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    answers = run(local.LocalDecider().decide([base.risk()], text="send it"))
    assert answers[0].score == 4.0


def test_the_offline_decider_is_created_from_a_spec() -> None:
    assert sub("local").create("", None).name == "local"


# ------------------------------------------------------------------ the script


def test_the_scripted_decider_answers_what_it_was_given_and_records_the_call() -> None:
    base, fake = sub("base"), sub("fake")
    decider = fake.FakeDecider({"addressed_to_agent": 0.9})
    answers = run(decider.decide([base.addressed_to_agent()], text="open it"))
    assert answers[0].probability == 0.9
    assert decider.calls == [{"questions": ["addressed_to_agent"], "text": "open it", "images": 0}]


def test_the_scripted_decider_falls_back_to_a_neutral_answer() -> None:
    base, fake = sub("base"), sub("fake")
    answers = run(fake.FakeDecider().decide([base.addressed_to_agent(), base.risk(), base.target(["a", "b"])]))
    assert answers[0].probability == 0.5
    assert answers[1].score == 0.0
    assert answers[2].choice == "a", "the first option"


def test_the_scripted_decider_is_configured_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = sub("fake")
    monkeypatch.setenv("DRISHTI_FAKE_ANSWERS", json.dumps({"risk": 3}))
    monkeypatch.setenv("DRISHTI_FAKE_DECIDE_MS", "0")
    decider = fake.create("", None)
    assert decider.answers == {"risk": 3}


# ------------------------------------------------------------- reply validation


def test_a_duplicate_question_name_is_refused() -> None:
    base, structured = sub("base"), sub("structured")
    with pytest.raises(ValueError):
        structured.validate([base.risk(), base.risk()])


def test_a_question_with_an_unknown_kind_is_refused() -> None:
    base, structured = sub("base"), sub("structured")
    with pytest.raises(ValueError):
        structured.validate([base.Question(name="x", kind="essay", instructions="?")])


def test_a_choice_question_needs_two_distinct_options() -> None:
    base, structured = sub("base"), sub("structured")
    with pytest.raises(ValueError):
        structured.validate([base.Question(name="t", kind="choice", instructions="?", options=["a"])])
    with pytest.raises(ValueError):
        structured.validate([base.Question(name="t", kind="choice", instructions="?", options=["a", "a"])])


def test_a_score_question_allows_two_to_ten_levels() -> None:
    base, structured = sub("base"), sub("structured")
    for levels in (2, 10):
        structured.validate([base.Question(name="r", kind="score", instructions="?", levels=levels)])
    for levels in (1, 11):
        with pytest.raises(ValueError):
            structured.validate([base.Question(name="r", kind="score", instructions="?", levels=levels)])


def test_a_score_level_is_described_as_a_point_on_the_scale() -> None:
    base, structured = sub("base"), sub("structured")
    assert structured.levels(base.risk(levels=3)) == [
        "Level 0 on a scale from 0 to 2",
        "Level 1 on a scale from 0 to 2",
        "Level 2 on a scale from 0 to 2",
    ]


def test_a_number_outside_its_range_or_of_the_wrong_type_is_refused() -> None:
    structured = sub("structured")
    assert structured.number(0.5) == 0.5
    assert structured.number(1) == 1.0
    for bad in (-0.1, 1.1, "0.5", True, None):
        with pytest.raises(ValueError):
            structured.number(bad)


def test_a_reply_that_is_not_an_answers_object_is_refused() -> None:
    structured = sub("structured")
    for raw in ("", "not json", "[]", '{"answers": 3}', '{"other": []}'):
        with pytest.raises(ValueError):
            structured._rows(raw)


def test_a_complete_answer_set_becomes_answers_in_question_order() -> None:
    base, structured = sub("base"), sub("structured")
    questions = [base.addressed_to_agent(), base.target(["Send", "Search"])]
    rows = [
        {"name": "target", "type": "choice", "choice": "Send", "probabilities": {"Send": 0.7, "Search": 0.3}},
        {"name": "addressed_to_agent", "type": "predicate", "probability": 0.9},
    ]
    answers = structured.answers(questions, rows, "test", 0.0)
    assert [a.name for a in answers] == ["addressed_to_agent", "target"]
    assert answers[0].probability == 0.9
    assert answers[1].choice == "Send" and answers[1].probabilities == {"Send": 0.7, "Search": 0.3}


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [{"name": "addressed_to_agent", "type": "predicate", "probability": 0.9}],
        [{"name": "addressed_to_agent", "probability": 0.9}, {"name": "addressed_to_agent", "probability": 0.1}],
        [{"name": "addressed_to_agent", "probability": "high"}, {"name": "risk", "score": 1}],
        [{"name": "addressed_to_agent", "type": "choice", "probability": 0.9}, {"name": "risk", "score": 1}],
        ["not a row", {"name": "risk", "score": 1}],
    ],
)
def test_an_incomplete_or_wrong_answer_set_is_refused(rows: list[Any]) -> None:
    """Never read a bad reply as "no risk": the safety gate asks instead."""
    base, structured = sub("base"), sub("structured")
    questions = [base.addressed_to_agent(), base.risk()]
    with pytest.raises(ValueError):
        structured.answers(questions, rows, "test", 0.0)


def test_a_choice_outside_the_options_is_refused() -> None:
    base, structured = sub("base"), sub("structured")
    rows = [{"name": "target", "type": "choice", "choice": "Delete", "probabilities": {"Send": 1, "Search": 0}}]
    with pytest.raises(ValueError):
        structured.answers([base.target(["Send", "Search"])], rows, "test", 0.0)


def test_choice_probabilities_must_cover_every_option() -> None:
    base, structured = sub("base"), sub("structured")
    rows = [{"name": "target", "type": "choice", "choice": "Send", "probabilities": {"Send": 1.0}}]
    with pytest.raises(ValueError):
        structured.answers([base.target(["Send", "Search"])], rows, "test", 0.0)


def test_probabilities_given_as_a_list_of_pairs_are_accepted() -> None:
    base, structured = sub("base"), sub("structured")
    rows = [
        {
            "name": "target",
            "type": "choice",
            "choice": "Send",
            "probabilities": [{"value": "Send", "probability": 0.8}, {"value": "Search", "probability": 0.2}],
        }
    ]
    answers = structured.answers([base.target(["Send", "Search"])], rows, "test", 0.0)
    assert answers[0].probabilities == {"Send": 0.8, "Search": 0.2}


def test_a_reported_confidence_is_kept() -> None:
    base, structured = sub("base"), sub("structured")
    rows = [{"name": "target", "type": "choice", "choice": "Send", "confidence": 0.6}]
    assert structured.answers([base.target(["Send", "Search"])], rows, "test", 0.0)[0].confidence == 0.6


def test_a_score_above_the_top_level_is_refused() -> None:
    base, structured = sub("base"), sub("structured")
    rows = [{"name": "risk", "type": "score", "score": 5}]
    with pytest.raises(ValueError):
        structured.answers([base.risk(levels=5)], rows, "test", 0.0)


# ------------------------------------------------------------- System One shape


def test_system_one_asks_a_predicate_as_a_noul() -> None:
    base, jev = sub("base"), sub("jev")
    asked = jev.systemone_questions([base.addressed_to_agent()])
    assert asked["addressed_to_agent"]["type"] == "noul"
    assert "instructions" in asked["addressed_to_agent"]


def test_system_one_asks_a_choice_with_its_options_as_criteria() -> None:
    base, jev = sub("base"), sub("jev")
    asked = jev.systemone_questions([base.target(["Send", "Search"])])
    assert asked["target"]["criteria"] == {"Send": "Send", "Search": "Search"}


def test_system_one_asks_a_score_with_its_levels_as_criteria() -> None:
    base, jev = sub("base"), sub("jev")
    asked = jev.systemone_questions([base.risk(levels=3)])
    assert asked["risk"]["criteria"] == [
        "Level 0 on a scale from 0 to 2",
        "Level 1 on a scale from 0 to 2",
        "Level 2 on a scale from 0 to 2",
    ]


def test_a_noul_answer_becomes_a_probability() -> None:
    base, jev = sub("base"), sub("jev")
    reply = {"answers": {"addressed_to_agent": {"type": "noul", "noul": 0.75}}}
    answers = jev.systemone_answers([base.addressed_to_agent()], reply, "typesafe:test", 0.0)
    assert answers[0].probability == 0.75


def test_a_system_one_reply_without_an_answers_object_is_refused() -> None:
    base, jev = sub("base"), sub("jev")
    for reply in ({}, {"answers": []}, None, "no"):
        with pytest.raises(ValueError):
            jev.systemone_answers([base.addressed_to_agent()], reply, "typesafe:test", 0.0)


def test_a_noul_answer_without_its_number_is_refused() -> None:
    base, jev = sub("base"), sub("jev")
    with pytest.raises(ValueError):
        jev.systemone_answers(
            [base.addressed_to_agent()], {"answers": {"addressed_to_agent": {"type": "noul"}}}, "t", 0.0
        )


def test_the_jev_decider_names_where_it_went() -> None:
    jev = sub("jev")
    assert jev.JevDecider().name == "typesafe:jev-latest"
    assert jev.JevDecider("jev-1.14", openrouter=True).name == "openrouter:jev-1.14"


def test_the_nemotron_decider_says_it_reads_text_only() -> None:
    nemotron = sub("nemotron")
    decider = nemotron.NemotronDecider()
    assert decider.text_only is True
    assert decider.name.startswith("nemotron:")


def test_the_nemotron_decider_refuses_a_question_that_is_only_a_screenshot() -> None:
    base, nemotron = sub("base"), sub("nemotron")
    frame = importlib.import_module("drishti.engine.types").Frame(jpeg=b"", width=10, height=10, t=0.0)
    with pytest.raises(ValueError):
        run(nemotron.NemotronDecider().decide([base.risk()], images=[frame]))


def test_the_openai_decisions_backend_asks_a_choice_as_values_and_a_score_as_levels() -> None:
    base, openai = sub("base"), sub("openai_decisions")
    asked = openai.question(base.target(["Send", "Search"]))
    assert asked["choices"] == [{"value": "Send"}, {"value": "Search"}]
    scored = openai.question(base.risk(levels=2))
    assert [level["label"] for level in scored["levels"]] == ["0", "1"]


def test_the_openai_decisions_backend_only_runs_its_one_model() -> None:
    openai = sub("openai_decisions")
    with pytest.raises(ValueError):
        openai.create("gpt-5", None)


# -------------------------------------------------------------------- the registry


def test_every_known_spec_names_a_module_in_the_package() -> None:
    registry = pkg()
    for kind, module in registry.DECIDERS.items():
        assert importlib.import_module(f"{DECIDE}.{module}"), kind


def test_an_unknown_decider_is_refused_by_name() -> None:
    registry = pkg()
    with pytest.raises(ValueError) as caught:
        registry.get_decider("gpt-9")
    assert "unknown decider" in str(caught.value)


def test_the_default_specs_all_reach_the_offline_decider() -> None:
    registry = pkg()
    for spec in ("local", "heuristic", "none"):
        assert registry.get_decider(spec).name == "local"


def test_a_decider_whose_module_is_missing_says_so_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = pkg()
    monkeypatch.setitem(registry.DECIDERS, "ghost", "no_such_module")
    with pytest.raises(ValueError) as caught:
        registry.get_decider("ghost")
    assert "not available in this build" in str(caught.value)


def test_a_spec_is_read_as_its_kind_before_the_first_colon() -> None:
    """`jev:openrouter:typesafe/jev-1.14` is the jev backend with a model spec."""
    registry = pkg()
    assert registry.DECIDERS["jev"] == "jev"
    assert registry.DECIDERS["typesafe"] == "jev"
