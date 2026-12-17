"""What the recogniser heard about the language reaches the planner.

The session used to throw the recogniser's answer away: `run_utterance` took the
text and a confidence, and `run_goal(goal)` was called with the sentence alone.
Every language therefore arrived at the planner as one indistinguishable string,
and the prompt that decides the plan was written for a speaker whose language the
planner had never been told.

The language here is the recogniser's own answer for this utterance, not the
configured `--language`: the config says what was asked for, the transcript says
what was heard.

Two of the three non-English cases reach the runner now. They did not until the
tokeniser that reads Telugu and Devanagari landed: `intent._words` split on `[a-z']+`,
so a sentence in either script yielded no words and the gate refused it as
"uncertain" before any language could be carried. The Telugu cases pass and are not
marked. The Hindi case still does not reach the runner, and its strict xfail says
what it needs rather than which patch was supposed to supply it: recognition needs
the Hindi imperative stems. When they land, that mark fails and whoever merges them
deletes it.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.engine import context as context_module
from drishti.intent import _words, classify, should_act
from drishti.live import LiveSession
from drishti.voice.stream import ScriptedBackend, StreamingTranscriber

# One sentence per language the app has to serve, in the script a person types.
UTTERANCES = [
    ("te", "ఈ ఫైల్ తెరవండి"),
    ("hi", "यह फ़ाइल खोलो"),
    ("en", "open this file"),
    ("te-en", "file open చేయండి please"),
]

# What the remaining case needs, not which commit was meant to supply it: a reason
# that names a commit goes stale the moment the commit lands, and a skip that names
# the wrong reason tells the next person where not to look.
NEEDS_HINDI_STEMS = "recognition needs the Hindi imperative stems"


def _session(seen: list[tuple[str, str]]) -> LiveSession:
    def runner(goal: str, language: str = "") -> dict[str, Any]:
        seen.append((goal, language))
        return {"ok": True, "summary": goal}

    return LiveSession(
        transcriber=StreamingTranscriber(ScriptedBackend(answers=["open chrome"]), partial_every_ms=50),
        run_goal=runner,
    )


def test_the_planner_is_told_what_language_the_recogniser_heard() -> None:
    seen: list[tuple[str, str]] = []
    live = _session(seen)
    live.run_utterance("open this file", confidence=0.95, language="en")
    assert seen == [("open this file", "en")]


@pytest.mark.parametrize(
    ("language", "utterance"),
    [
        pytest.param(
            language,
            utterance,
            marks=(
                [pytest.mark.xfail(strict=True, reason=NEEDS_HINDI_STEMS)] if language == "hi" else []
            ),
        )
        for language, utterance in UTTERANCES
        if language != "en"
    ],
)
def test_every_language_the_recogniser_names_reaches_the_planner(language: str, utterance: str) -> None:
    seen: list[tuple[str, str]] = []
    live = _session(seen)
    live.run_utterance(utterance, confidence=0.95, language=language)
    assert seen, "the utterance never reached the runner"
    assert seen[0][1] == language


def test_script_words_reach_the_gate_and_telugu_is_recognised_there() -> None:
    """The premise this file used to assert has changed, so it is asserted the new way.

    It used to say the gate drops every script language because `_words` cannot split
    it. The tokeniser reads both scripts now: Telugu sentences are tokenised and
    recognised, and Hindi is tokenised and still not recognised, which is a missing
    stem rather than a missing tokeniser. Both halves are pinned so neither can drift
    back without a red test.
    """
    telugu = "ఈ ఫైల్ తెరవండి"
    hindi = "यह फ़ाइल खोलो"
    assert _words(telugu), "the tokeniser still cannot split Telugu script"
    assert _words(hindi), "the tokeniser still cannot split Devanagari script"
    assert classify(telugu).kind == "instruction", "Telugu script no longer reaches the planner"
    assert classify(hindi).kind == "uncertain", (
        "Hindi script started being recognised: delete the Hindi xfail and say so"
    )


def test_an_utterance_with_no_language_does_not_inherit_the_last_one() -> None:
    """A labelled sentence must not label the next one."""
    seen: list[tuple[str, str]] = []
    live = _session(seen)
    live.hold_started()
    live.run_utterance("open this file", confidence=0.95, language="en")
    live.hold_started()
    live.run_utterance("open chrome", confidence=0.95)
    assert [language for _, language in seen] == ["en", ""]


@pytest.mark.parametrize(
    "refusal",
    [
        "chrome open chey vaddu",
        "chrome open vaddhu",
        "chrome open cheyyaku",
        "chrome open చేయవద్దు",
        "don't open chrome",
    ],
)
def test_a_spoken_refusal_is_not_an_instruction(refusal: str) -> None:
    intent = classify(refusal)
    assert not should_act(intent), f"{refusal!r} would be acted on"


@pytest.mark.parametrize("ask", ["chrome open chey", "chrome open cheyandi", "open chrome"])
def test_a_polite_or_plain_request_is_still_an_instruction(ask: str) -> None:
    assert should_act(classify(ask)), ask


def test_the_planner_prompt_names_the_language_it_was_given() -> None:
    """The end of the chain: the hint the plan is written against."""
    prompts = {language: context_module.system_prompt(language=language) for language, _ in UTTERANCES}
    assert prompts["te"] != prompts["en"]
    assert "Telugu" in prompts["te"]
    assert "Telugu" not in prompts["en"]
    assert "Hindi" in prompts["hi"]
