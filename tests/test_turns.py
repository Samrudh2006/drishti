"""Turns: barge-in is a cancel, noise resumes, and preemptive work never acts early."""

from __future__ import annotations

import pytest

from drishti.voice.turns import (
    MIN_BARGE_MS,
    BargeIn,
    Preemptive,
    Turn,
    is_instruction,
    overlap,
    summarise,
)


def barge(**kwargs: object) -> tuple[BargeIn, list[str], list[str]]:
    cancelled: list[str] = []
    resumed: list[str] = []
    machine = BargeIn(cancel=lambda: cancelled.append("cancel"), resume=resumed.append, **kwargs)  # type: ignore[arg-type]
    return machine, cancelled, resumed


# -- barge-in ---------------------------------------------------------------


def test_speaking_over_the_assistant_cancels_it() -> None:
    machine, cancelled, _ = barge()
    machine.assistant_starts_speaking(at_ms=0, text="The file is in the")
    assert machine.user_starts_speaking(at_ms=100)
    assert machine.user_stops_speaking("stop", at_ms=100 + MIN_BARGE_MS + 50) == "act"
    machine.cancel_speech()
    assert cancelled == ["cancel"]


def test_a_blip_is_not_an_interruption_and_the_sentence_resumes() -> None:
    machine, cancelled, resumed = barge()
    machine.assistant_starts_speaking(at_ms=0, text="The file is in the Downloads folder.")
    machine.user_starts_speaking(at_ms=100)
    assert machine.user_stops_speaking("", at_ms=100 + MIN_BARGE_MS - 100) == "resume"
    assert cancelled == []
    assert resumed == ["The file is in the Downloads folder."]


@pytest.mark.parametrize("noise", ["hmm", "ok", "yeah", "haan", "sare", "hmm ok"])
def test_a_noise_word_does_not_become_an_instruction(noise: str) -> None:
    machine, _, resumed = barge()
    machine.assistant_starts_speaking(at_ms=0, text="The file is in Downloads.")
    machine.user_starts_speaking(at_ms=0)
    assert machine.user_stops_speaking(noise, at_ms=900) == "resume"
    assert resumed, "the sentence picks up where it stopped"


def test_real_words_during_speech_become_the_next_instruction() -> None:
    machine, _, resumed = barge()
    machine.assistant_starts_speaking(at_ms=0, text="The file is in Downloads.")
    machine.user_starts_speaking(at_ms=0)
    assert machine.user_stops_speaking("delete it instead", at_ms=900) == "act"
    assert resumed == []


def test_speaking_when_the_assistant_is_silent_is_just_listening() -> None:
    machine, cancelled, resumed = barge()
    assert machine.user_starts_speaking(at_ms=0) is False
    assert machine.user_stops_speaking("open chrome", at_ms=900) == "act"
    assert cancelled == [] and resumed == []


def test_an_empty_utterance_with_no_interruption_does_nothing() -> None:
    machine, _, _ = barge()
    machine.user_starts_speaking(at_ms=0)
    assert machine.user_stops_speaking("", at_ms=900) == "nothing"


def test_silence_after_an_interruption_resumes_rather_than_waiting() -> None:
    machine, _, resumed = barge()
    machine.assistant_starts_speaking(at_ms=0, text="Next: press Save.")
    machine.user_starts_speaking(at_ms=0)
    assert machine.user_stops_speaking("", at_ms=900) == "resume"
    assert resumed == ["Next: press Save."]


def test_the_turn_records_what_happened() -> None:
    machine, _, _ = barge()
    machine.assistant_starts_speaking(at_ms=0, text="one two three")
    machine.user_starts_speaking(at_ms=10)
    machine.user_stops_speaking("hmm", at_ms=800)
    machine.cancel_speech()
    assert machine.turn.resumed == 1
    assert machine.turn.cancelled == 1
    assert "resumed: that was noise, not an instruction" in machine.log


def test_a_cancel_is_one_call_per_interruption() -> None:
    machine, cancelled, _ = barge()
    machine.assistant_starts_speaking(at_ms=0, text="talking")
    machine.user_starts_speaking(at_ms=0)
    machine.user_stops_speaking("stop", at_ms=600)
    machine.cancel_speech()
    machine.assistant_starts_speaking(at_ms=700, text="talking again")
    machine.user_starts_speaking(at_ms=800)
    machine.user_stops_speaking("stop", at_ms=1400)
    machine.cancel_speech()
    assert cancelled == ["cancel", "cancel"]


# -- preemptive generation --------------------------------------------------


def test_a_partial_transcript_can_be_planned_but_not_acted_on() -> None:
    early = Preemptive(plan=lambda text: f"plan for {text}")
    held = early.partial("open the")
    assert held == "plan for open the"
    assert early.acted == 0
    assert early.released == 0


def test_one_word_is_not_enough_to_plan_from() -> None:
    early = Preemptive(plan=lambda text: f"plan for {text}")
    assert early.partial("open") == ""
    assert early.hold == ""


def test_a_final_that_still_fits_keeps_the_early_plan() -> None:
    early = Preemptive(plan=lambda text: f"plan for {text}")
    early.partial("open the settings page")
    assert early.final("open the settings page please") == "plan for open the settings page"
    assert early.released == 1
    assert early.discarded == 0


def test_a_final_that_says_something_else_throws_the_early_plan_away() -> None:
    early = Preemptive(plan=lambda text: f"plan for {text}")
    early.partial("open the settings page")
    assert early.final("delete my downloads folder") == "plan for delete my downloads folder"
    assert early.discarded == 1
    assert early.released == 0


def test_overlap_is_a_share_of_the_early_words() -> None:
    assert overlap("open the settings", "open the settings page") == 1.0
    assert overlap("open the settings", "delete everything") == 0.0
    assert 0 < overlap("open the settings page", "open the page") < 1


def test_acting_counts_only_when_there_is_a_plan() -> None:
    early = Preemptive(plan=lambda text: "")
    assert early.act("") == "nothing to do"
    assert early.acted == 0
    assert early.act("do it") == "do it"
    assert early.acted == 1


# -- small helpers ----------------------------------------------------------


@pytest.mark.parametrize(("text", "expected"), [("hmm", False), ("ok", False), ("", False), ("open chrome", True)])
def test_is_instruction_separates_noise_from_words(text: str, expected: bool) -> None:
    assert is_instruction(text) is expected


def test_summarise_counts_turns_and_interruptions() -> None:
    first = Turn(cancelled=1, resumed=1)
    second = Turn()
    assert summarise([first, second]) == "2 turns, 1 interrupted, 1 resumed"
    assert summarise([]) == "no turns"
