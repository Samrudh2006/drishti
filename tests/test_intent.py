"""The intent gate: what gets acted on, and what gets answered instead."""

from __future__ import annotations

import json
from pathlib import Path

from drishti.intent import Intent, classify, detect_language, refusal, should_act

EVALS = Path("evals/tenglish_questions.json")


def load_evals() -> dict[str, list[dict[str, str]]]:
    return json.loads(EVALS.read_text(encoding="utf-8"))


def test_a_question_that_names_an_element_is_never_acted_on() -> None:
    intent = classify("why all this OBS?")
    assert intent.kind == "question"
    assert should_act(intent) is False
    assert "OBS" in "why all this OBS?"


def test_every_question_in_the_eval_set_is_refused() -> None:
    for case in load_evals()["questions"]:
        intent = classify(case["text"])
        assert intent.kind == "question", f"{case['text']!r} classified as {intent.kind}"
        assert should_act(intent) is False


def test_every_instruction_in_the_eval_set_is_acted_on() -> None:
    for case in load_evals()["instructions"]:
        intent = classify(case["text"])
        assert intent.kind == "instruction", f"{case['text']!r} classified as {intent.kind}"
        assert should_act(intent) is True


def test_every_aside_in_the_eval_set_is_not_acted_on() -> None:
    for case in load_evals()["asides"]:
        intent = classify(case["text"])
        assert intent.kind in ("aside", "uncertain"), case["text"]
        assert should_act(intent) is False


def test_dictation_is_not_an_action() -> None:
    for case in load_evals()["dictation"]:
        intent = classify(case["text"])
        assert intent.kind == "dictation", case["text"]
        assert should_act(intent) is False


def test_the_language_is_recognised() -> None:
    assert detect_language("ఈ బటన్ ఏమిటి") == "te"
    assert detect_language("kya yeh theek hai") == "hi"
    assert detect_language("enti idi") == "tenglish"
    assert detect_language("open chrome") == "en"


def test_the_clarifying_question_is_in_the_users_language() -> None:
    tenglish = classify("enti idi")
    assert tenglish.language == "tenglish"
    assert "adigutunnara" in refusal(tenglish) or "prashna" in refusal(tenglish)
    telugu = classify("ఈ బటన్ ఏమిటి")
    assert "ప్రశ్న" in refusal(telugu)


def test_an_empty_utterance_is_uncertain_not_an_instruction() -> None:
    intent = classify("   ")
    assert intent.kind == "uncertain"
    assert should_act(intent) is False


def test_something_unrecognised_is_uncertain_rather_than_guessed() -> None:
    intent = classify("the thing with the stuff")
    assert intent.kind in ("uncertain", "dictation")
    assert should_act(intent) is False


def test_a_low_confidence_instruction_is_not_acted_on() -> None:
    assert should_act(Intent("instruction", 0.4, "en", "weak")) is False


def test_the_refusal_for_a_question_says_why() -> None:
    assert "question" in refusal(classify("why all this OBS?")).lower()


def test_a_mixed_sentence_is_labelled_telugu_even_when_its_nouns_are_english() -> None:
    """The language decides which language the answer comes back in.

    "weather chudu, Delhi lo" is a Telugu sentence whose content words happen to
    be English; calling it English gets the user an answer in the wrong language.
    The comma matters too: "chudu," must still count as "chudu".
    """
    from drishti.intent import detect_language

    for text in (
        "weather chudu, Delhi lo",
        "ante, chuddam",
        "naa file ekkada undi",
        "chrome open chey and search flights to delhi",
        "idi tappu, correct chey",
    ):
        assert detect_language(text) == "tenglish", text


def test_plain_english_stays_english() -> None:
    from drishti.intent import detect_language

    for text in ("open chrome", "why is chrome hanging yaar", "take a note"):
        assert detect_language(text) == "en", text


def test_hindi_and_telugu_scripts_are_told_apart() -> None:
    from drishti.intent import detect_language

    assert detect_language("పాట ఆపు") == "te"
    assert detect_language("क्रोम खोलो") == "hi"
