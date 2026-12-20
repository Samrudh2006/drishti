"""The intent gate: what gets acted on, and what gets answered instead."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from drishti import intent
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


MACOS_TEMP_PATH = (
    "/private/var/folders/td/609dj45d7gl546wl1mn7dsbh0000gn/T/pytest-of-runner/pytest-0/"
    "test_the_replacement_can_be_written_for_0/app.py"
)
WINDOWS_PATH = r"C:\Users\Samrudh\Documents\Projects\drishti\src\drishti\intent.py"


@pytest.mark.parametrize("path", [MACOS_TEMP_PATH, WINDOWS_PATH, "/tmp/app.py"])
def test_a_long_path_does_not_make_an_edit_a_dictation(path: str) -> None:
    """"change <file> so that ..." is work, however many segments the path has.

    This is the macos runner's own string: five edit tests were refused with "That
    sounded like text to keep rather than a task", because the length rule counted the
    path's ten segments as ten words. A Windows path is just as long, so the same
    refusal waited on the platform the product is for.
    """
    said = f"change {path} so that total handles an empty list"

    assert intent.classify(said).kind == "instruction", intent.classify(said).reason
    assert intent.lane(said) == "task"


@pytest.mark.parametrize("verb", ["change", "edit", "update", "modify", "refactor"])
def test_the_edit_verbs_are_imperatives(verb: str) -> None:
    """The verbs an edit arrives in, each one on its own, with nothing else to go on."""
    said = f"{verb} the parser so it reads the second column"

    assert intent.classify(said).kind == "instruction", f"{verb!r} is not an imperative: {intent.classify(said).reason}"


def test_a_long_sentence_with_no_verb_is_still_text_to_keep() -> None:
    """The rule the two above must not spend: a long thought with no action in it."""
    said = (
        "the thing i was thinking about earlier was that the report should probably be a bit shorter and clearer "
        "for the meeting tomorrow morning because the last one ran long and nobody read past the second page "
        "which is a shame given how much work went into it"
    )

    assert intent.classify(said).kind == "dictation"
    assert intent.lane(said) == "sentence"


def test_a_long_path_alone_does_not_turn_a_sentence_into_text_to_keep() -> None:
    """A path is one thing named: it must not push a short sentence over the length rule.

    This sentence is 25 words when a path is split on its slashes and 11 when it is
    said, and the rule that calls anything long "text to keep" is about a person
    rambling, not about a deep folder.
    """
    said = (
        "the numbers in /Users/samrudh/Documents/Projects/drishti/src/drishti/engine/provider/"
        "vendored/loop/adapters/ollama/report.csv look wrong to me again today please"
    )

    assert len(intent._words(said)) >= 25, "the fixture no longer has enough words to test the rule"
    assert len(intent._tokens(said)) < 25, "the path is no longer the reason the count is high"
    assert intent.classify(said).kind != "dictation", intent.classify(said).reason


def test_a_verb_second_in_the_sentence_is_still_a_task() -> None:
    """"the file app.py, change it so that ..." is a task with the verb second."""
    said = "the file app.py, change it so that total handles an empty list"

    assert intent.classify(said).kind == "instruction", intent.classify(said).reason
    assert intent.lane(said) == "task"


def test_a_bare_file_name_is_enough_for_an_edit() -> None:
    said = "change app.py so that total handles an empty list"

    assert intent.classify(said).kind == "instruction"
    assert intent.lane(said) == "task"


def test_a_long_sentence_that_names_a_file_that_exists_is_not_text_to_keep(tmp_path: Path) -> None:
    """One stat is the strongest signal there is, and it cannot be faked by a long note."""
    target = tmp_path / "app.py"
    target.write_text("def total(xs):\n    return sum(xs)\n", encoding="utf-8")
    said = (
        f"the numbers in {target} look wrong to me again today and the totals are off by a lot "
        "in the second column which is the one i care about most right now"
    )

    assert len(intent._tokens(said)) >= 25, "the fixture is no longer long enough to test the rule"
    assert intent._a_named_path_exists(said), "the fixture no longer names a file that is there"
    assert intent.classify(said).kind == "instruction", intent.classify(said).reason


def test_a_long_sentence_that_says_what_the_result_should_be_is_not_text_to_keep() -> None:
    """A connective is the shape of a request, whatever its length and whatever its verb."""
    said = (
        "the totals in the second column of the sheet are off by a lot for the last few weeks and "
        "nobody has looked at them since the import changed so that the rounding happens twice "
        "instead of once per row"
    )

    assert len(intent._tokens(said)) >= 25, "the fixture is no longer long enough to test the rule"
    assert intent._has_task_connective(said.lower()), "the fixture no longer carries a connective"
    assert intent.classify(said).kind == "instruction", intent.classify(said).reason


def test_a_note_that_says_to_keep_it_is_text_to_keep_however_long() -> None:
    """The rule's real job, kept: a note is a note when the person says it is one."""
    said = (
        "keep this note, the meeting moved to Thursday and the room is the small one on the second "
        "floor by the stairs, and the person to ask is the one who ran the last review"
    )

    assert intent.classify(said).kind == "dictation"
    assert intent.lane(said) == "sentence"
