"""The next action, on every ending that has one.

An ending that names only the cause stops where the person starts needing help, so
each of these tests holds one half of the rule: an ending whose next action is known
carries it, and an ending whose next action is not known says so instead of inventing
a step. The code stays on the wire and is dropped from the sentence a person reads.
"""

from __future__ import annotations

from drishti.endings import CODE_FIXES, NO_FIX, STATUS_FIXES, fix_for, no_key_ending, plain, plain_refusal, with_fix


def test_every_known_code_has_one_sentence_with_something_to_do() -> None:
    for code, fix in CODE_FIXES.items():
        assert fix.endswith("."), code
        assert fix[0].isupper(), code
        assert len(fix) <= 140, (code, len(fix))
        assert code not in fix, code


def test_every_status_that_owns_its_ending_has_a_next_action() -> None:
    assert set(STATUS_FIXES) == {"max_turns", "timeout", "stuck", "nothing sent", "unverified", "stopped"}
    for status, fix in STATUS_FIXES.items():
        assert fix.endswith("."), status
        assert len(fix) <= 140, (status, len(fix))


def test_the_code_wins_over_the_status() -> None:
    """A refused Guide line needs the mode changed, not the whole task said again."""
    assert fix_for("guide_mode: Guide mode shows and does not act", "nothing sent") == CODE_FIXES["guide_mode"]
    assert fix_for("", "max_turns") == STATUS_FIXES["max_turns"]


def test_a_reason_with_a_known_code_is_shown_without_its_code() -> None:
    reason = "guide_mode: Guide mode shows and does not act, so the line was not sent"
    assert plain(reason) == "Guide mode shows and does not act, so the line was not sent"


def test_a_reason_with_no_code_is_left_exactly_as_written() -> None:
    reason = "the model did not answer within 30 s"
    assert plain(reason) == reason


def test_a_refusal_is_shown_without_the_code_it_was_recorded_with() -> None:
    refusal = "click 10 20: guide_mode: Guide mode shows and does not act, so the line was not sent"
    assert plain_refusal(refusal) == (
        "click 10 20: Guide mode shows and does not act, so the line was not sent"
    )


def test_a_refusal_with_no_code_is_left_alone() -> None:
    refusal = "press return: this sends a message, so I am asking first"
    assert plain_refusal(refusal) == refusal
    """A refused Guide line needs the mode changed, not the whole task said again."""
    assert fix_for("guide_mode: Guide mode shows and does not act", "nothing sent") == CODE_FIXES["guide_mode"]
    assert fix_for("", "max_turns") == STATUS_FIXES["max_turns"]


def test_an_ending_with_no_known_next_action_says_so() -> None:
    assert fix_for("something nobody classified", "error") == ""
    assert with_fix("Task failed: something nobody classified", "") == (
        "Task failed: something nobody classified. " + NO_FIX
    )


def test_the_next_action_is_never_the_part_that_gets_cut() -> None:
    long = "x" * 400
    text = with_fix(long, STATUS_FIXES["timeout"])
    assert text.endswith(" " + STATUS_FIXES["timeout"])
    assert len(text) <= 300


def test_an_empty_sentence_still_carries_its_action() -> None:
    assert with_fix("", CODE_FIXES["guide_mode"]) == CODE_FIXES["guide_mode"]


def test_a_model_that_is_not_set_up_names_every_way_to_one() -> None:
    said = no_key_ending("OpenRouter", "OPENROUTER_API_KEY")
    assert said.startswith("No key for OpenRouter. ")
    assert "`drishti local`" in said and "`drishti free-models`" in said
    assert "OPENROUTER_API_KEY" in said
    # The keyless route comes before the key, because that is the one he wants.
    assert said.index("`drishti local`") < said.index("OPENROUTER_API_KEY")


def test_the_configuration_ending_does_not_claim_a_retry_will_not_help() -> None:
    """That sentence belongs to a key the provider rejected, which is a failure."""
    assert "Trying again" not in no_key_ending("OpenRouter", "OPENROUTER_API_KEY")
