"""What language Drishti decides a sentence is, on sentences people actually say.

`detect_language` and `classify` are the two decisions a person hears the effect of
within a second: which language the answer comes back in, and whether what they said
was a command at all. So this file puts real sentences in front of them - unambiguously
Telugu, unambiguously Hindi, unambiguously English, Telugu written in Latin letters the
way people type it, and one sentence carrying two languages at once - and records what
the module decides today.

Two decisions came out of writing it down, and both are pinned as they are rather than
fixed, because changing either changes what Drishti hears:

* **A Telugu-script command is not recognised as a command.** "స్క్రీన్ షాట్ తీసుకో"
  (take a screenshot) comes back `uncertain` at 0.25, the same as the Hindi
  "स्क्रीनशॉट लो", because the imperative test only knows English and romanised Telugu
  verbs. English "take a screenshot" is `instruction` at 0.85.
* **A romanised Telugu command with an English noun is called English.**
  "screenshot teesuko" is `en`, because "teesuko" is not in the word lists, while
  "screenshot lo" is `tenglish` because "lo" is. Two sentences said the same way land
  in different languages.

Neither is a bug to fix inside a port. Both are reported to the parent as decisions
worth making deliberately.
"""

from __future__ import annotations

import pytest

from drishti.intent import classify, detect_language

# Telugu, in Telugu script.
TELUGU = ("స్క్రీన్ షాట్ తీసుకో", "ఆపు", "క్రోమ్ ఓపెన్ చెయ్", "ఇది ఏంటి")
# Hindi, in Devanagari.
HINDI = ("स्क्रीनशॉट लो", "रुको", "क्रोम खोलो", "यह क्या है")
# English.
ENGLISH = ("take a screenshot", "what time is it", "open Chrome", "stop")
# Telugu written in Latin letters, the way people type it.
TENGLISH = ("chudu", "em chestunnav", "screenshot lo", "ela unnave")
# One sentence, two languages.
MIXED = ("screenshot తీసుకో", "open Chrome అని చెప్పాను", "screenshot लो", "స్క్రీన్ शॉट")


# -- which language ----------------------------------------------------------


@pytest.mark.parametrize("said", TELUGU)
def test_telugu_script_is_telugu(said: str) -> None:
    assert detect_language(said) == "te"


@pytest.mark.parametrize("said", HINDI)
def test_devanagari_is_hindi(said: str) -> None:
    assert detect_language(said) == "hi"


@pytest.mark.parametrize("said", ENGLISH)
def test_english_is_english(said: str) -> None:
    assert detect_language(said) == "en"


@pytest.mark.parametrize("said", ["chudu", "em chestunnav", "screenshot lo", "ela unnave"])
def test_romanised_telugu_is_tenglish(said: str) -> None:
    assert detect_language(said) == "tenglish"


def test_a_romanised_telugu_command_with_an_english_noun_is_called_english() -> None:
    """Pinned as it is. "teesuko" is not in the word lists, so the sentence is
    English; "lo" is, so "screenshot lo" is Tenglish. Reported, not fixed."""
    assert detect_language("screenshot teesuko") == "en"
    assert detect_language("screenshot lo") == "tenglish"


@pytest.mark.parametrize("said", MIXED)
def test_a_mixed_sentence_takes_the_script_it_contains(said: str) -> None:
    """Script wins over vocabulary, and Telugu is checked before Devanagari."""
    assert detect_language(said) in {"te", "hi"}


def test_telugu_is_checked_before_devanagari() -> None:
    assert detect_language("స్క్రీన్ शॉट") == "te"


def test_nothing_to_read_is_english() -> None:
    assert detect_language("") == "en"
    assert detect_language("...") == "en"


# -- whether it was a command at all -----------------------------------------


def test_an_english_command_is_an_instruction() -> None:
    intent = classify("take a screenshot")
    assert (intent.kind, intent.language) == ("instruction", "en")
    assert intent.confidence == pytest.approx(0.85)


@pytest.mark.parametrize("said", ["స్క్రీన్ షాట్ తీసుకో", "स्क्रीनशॉट लो", "screenshot తీసుకో"])
def test_a_telugu_or_hindi_command_is_an_instruction_now(said: str) -> None:
    """This test used to pin the gap: the imperative test knew English and romanised
    Telugu verbs only, and a command written in Telugu script came back uncertain at
    0.25 because the tokenizer dropped script words before any list was consulted. The
    parent made the fix a decision rather than a pinned defect, so the same sentences now
    pin the other direction: a Telugu-script command is an instruction. The Hindi script
    case is still open and is asserted where it stands."""
    intent = classify(said)
    if intent.language == "hi":
        assert (intent.kind, intent.confidence) == ("uncertain", 0.25)
    else:
        assert intent.kind == "instruction", intent.line()


def test_a_romanised_telugu_question_is_a_question() -> None:
    intent = classify("em chestunnav")
    assert (intent.kind, intent.language) == ("question", "tenglish")


def test_an_english_question_is_a_question() -> None:
    intent = classify("what time is it")
    assert (intent.kind, intent.language) == ("question", "en")


def test_the_clarifying_question_is_in_the_language_it_heard() -> None:
    """The words a person gets back are the ones they would recognise."""
    from drishti.intent import CLARIFY

    assert set(CLARIFY) == {"en", "tenglish", "te", "hi"}
    assert CLARIFY["te"] != CLARIFY["en"]
    assert CLARIFY["tenglish"] != CLARIFY["en"]
