"""What the recogniser heard about the language reaches the planner.

The session used to throw the recogniser's answer away: `run_utterance` took the
text and a confidence, and `run_goal(goal)` was called with the sentence alone.
Every language therefore arrived at the planner as one indistinguishable string,
and the prompt that decides the plan was written for a speaker whose language the
planner had never been told.

The language here is the recogniser's own answer for this utterance, not the
configured `--language`: the config says what was asked for, the transcript says
what was heard.

The three non-English cases below do not reach the runner for a second reason,
which this file records rather than works around: `intent._words` tokenises with
`[a-z']+`, so a Telugu or Devanagari sentence yields no words at all and the gate
refuses it as "uncertain" before any language can be carried. They are marked
strict xfail: when the tokeniser that reads those scripts lands, these fail and
whoever merges it deletes the mark.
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

GATE_BLOCKS_SCRIPT = "the intent gate has no tokeniser for Telugu or Devanagari script yet"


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


@pytest.mark.xfail(strict=True, reason=GATE_BLOCKS_SCRIPT)
@pytest.mark.parametrize(("language", "utterance"), [row for row in UTTERANCES if row[0] != "en"])
def test_every_language_the_recogniser_names_reaches_the_planner(language: str, utterance: str) -> None:
    seen: list[tuple[str, str]] = []
    live = _session(seen)
    live.run_utterance(utterance, confidence=0.95, language=language)
    assert seen, "the utterance never reached the runner"
    assert seen[0][1] == language


def test_the_gate_drops_script_languages_before_the_planner_can_see_them() -> None:
    """The reason the cases above are xfail, asserted so it cannot drift silently."""
    for _, utterance in UTTERANCES:
        intent = classify(utterance)
        if any(ord(ch) > 0x7F for ch in utterance):
            assert _words(utterance) == [] or intent.kind == "uncertain", utterance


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
