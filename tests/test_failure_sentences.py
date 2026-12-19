"""One test per row of the failure table, so a row cannot lose its sentence.

Each test here pins the words of one row: the title that names the thing, the one
sentence that says what is still true, the fix, and the safe exit. A row edited without
its test failing is a row that can drift into reporting a plausible value - "posted" for a
click nothing acted on, a name for a handle that was gone - which is the failure this
table exists to stop.

The tests after the rows hold the table itself to its own rules: every row is raised
somewhere in this tree, no row claims a control is missing when the screen was not read,
and every row is one sentence and one promise.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti import failures
from drishti.endings import CODE_FIXES, STATUS_FIXES
from drishti.failures import KEYS, TABLE, row, say

ROOT = Path(__file__).resolve().parents[1]


def test_no_microphone_names_the_microphone_and_what_was_not_recorded() -> None:
    found = row("no_microphone")
    assert found.title == "No microphone to listen with"
    assert found.sentence == (
        "I could not open a microphone on this computer, so nothing was recorded "
        "and nothing you said was sent anywhere."
    )
    assert found.fix == "Plug one in or switch it on, then hold the key and say it again."
    assert found.safe_exit == "Leave it: nothing was recorded, so there is nothing to undo."


def test_no_model_names_the_missing_model_and_not_a_missing_key() -> None:
    found = row("no_model")
    assert found.title == "No model to think with"
    assert found.sentence == (
        "Nothing on this computer is set up to answer, so no instruction can be planned until a model is chosen."
    )
    # The pill's own line for the same state, which is the icon's only text.
    from drishti.pill.face import NO_MODEL_LINE

    assert NO_MODEL_LINE.endswith(found.fix), NO_MODEL_LINE
    assert found.safe_exit == "Leave it: nothing is sent anywhere while no model is set up."


def test_model_not_downloaded_does_not_pretend_the_model_is_missing() -> None:
    found = row("model_not_downloaded")
    assert found.title == "The model is not downloaded yet"
    assert found.sentence == (
        "The model this computer is set to run has not been downloaded, so there is nothing here that can answer yet."
    )
    assert "ollama pull" in found.fix, found.fix
    # The one partial failure this build already promises: practice needs no model.
    assert found.safe_exit == "Leave it: practice works without it, and nothing was sent anywhere."


def test_local_model_not_running_says_nothing_was_sent_not_that_it_failed() -> None:
    found = row("local_model_not_running")
    assert found.title == "The local model is not running"
    assert found.sentence == ("Nothing is listening on this computer for the model, so the request was never sent.")
    assert "ollama serve" in found.fix, found.fix
    assert found.safe_exit == "Leave it: the request was never sent, so nothing was half-done."


def test_key_refused_is_not_the_same_state_as_no_key() -> None:
    """A rejected key and a missing key are two states with two endings (`endings.py`)."""
    found = row("key_refused")
    assert found.title == "The model's key was refused"
    assert found.sentence == (
        "The model's server refused the key, so no answer was produced and asking again "
        "will not help until the key is fixed."
    )
    assert "will not help" in found.fix or "working key" in found.fix, found.fix
    assert found.safe_exit == "Leave it: nothing was planned, and the key was not sent anywhere else."


def test_model_unreachable_says_the_request_never_left_not_that_the_model_failed() -> None:
    found = row("model_unreachable")
    assert found.title == "The model's server could not be reached"
    assert found.sentence == (
        "The request never reached the model's server, so nothing was planned and nothing on the screen changed."
    )
    assert "online" in found.fix, found.fix
    assert found.safe_exit == "Leave it: nothing left this computer."


def test_elevated_window_names_the_integrity_level_and_not_a_missing_control() -> None:
    found = row("elevated_window")
    assert found.title == "That window runs at a higher level"
    assert found.sentence == (
        "Windows refused my input because that window runs as administrator and "
        "Drishti does not, so the line was not carried out."
    )
    assert found.fix == "Run Drishti as administrator, or ask for that step in a window that does not."
    assert found.safe_exit == "Leave it: Drishti cannot act in that window, so it did not."


def test_unreadable_window_is_the_row_the_read_fix_already_said() -> None:
    found = row("unreadable_window")
    assert found.title == "Could not read the screen"
    assert found.sentence == "I could not read what was on the screen, so I stopped instead of guessing."
    assert found.fix == "Ask me again, or bring the window you want to the front first."
    assert found.safe_exit == "Leave it: no line was run against a screen I could not read."


def test_action_refused_reuses_the_gates_own_way_back() -> None:
    found = row("action_refused")
    assert found.title == "The line was refused"
    assert found.sentence == "The line was refused before it reached the screen, so it was never carried out."
    # Imported, not retyped: one piece of advice for one refusal.
    assert found.fix is CODE_FIXES["refused_by_gate"]
    assert found.safe_exit == "Leave it: nothing was pressed, and nothing after that line ran."


def test_no_answer_says_the_task_stopped_and_does_not_claim_it_failed() -> None:
    found = row("no_answer")
    assert found.title == "The model did not answer in time"
    assert found.sentence == (
        "Nothing came back from the model inside the wait, so the task stopped where it was instead of waiting forever."
    )
    # The same advice the timeout sentence in `engine/adapter.py` already carries.
    assert found.fix == "Try again, or pick another model."
    assert found.safe_exit == "Leave it: nothing more will be tried."


def test_no_change_says_it_cannot_say_it_worked_rather_than_that_it_did() -> None:
    found = row("no_change")
    assert found.title == "The click did not change the screen"
    assert found.sentence == (
        "The input was sent and the screen looked the same afterwards, so I cannot say it worked."
    )
    # The pill's own next action for an unverified ending, imported rather than copied.
    assert found.fix is STATUS_FIXES["unverified"]
    assert found.safe_exit == "Leave it: the screen stays as it is, and nothing else will be tried."


def test_say_carries_the_title_the_sentence_the_way_back_and_the_exit_in_that_order() -> None:
    found = row("no_answer")
    said = say("no_answer")
    assert said.splitlines() == [found.title, found.sentence, found.fix, found.safe_exit]


def test_a_line_that_was_left_alone_is_named_after_the_cause_and_before_the_way_back() -> None:
    found = row("unreadable_window")
    said = say("unreadable_window", left_alone="click #4")
    lines = said.splitlines()
    assert "I did not run: click #4" in lines
    assert lines.index("I did not run: click #4") > lines.index(found.sentence)
    assert lines.index("I did not run: click #4") < lines.index(found.fix)


def test_the_table_covers_exactly_the_states_the_todo_lists() -> None:
    """A row added without a test above fails here, and so does one dropped."""
    assert KEYS == (
        "no_microphone",
        "no_model",
        "model_not_downloaded",
        "local_model_not_running",
        "key_refused",
        "model_unreachable",
        "elevated_window",
        "unreadable_window",
        "action_refused",
        "no_answer",
        "no_change",
    )
    assert set(TABLE) == set(KEYS)


def test_every_row_is_raised_somewhere_in_this_tree() -> None:
    """A sentence for a state nothing raises is a sentence for a failure that cannot happen."""
    missing: list[str] = []
    for key, found in TABLE.items():
        assert found.raised_at, f"{key} names no raise site"
        for where in found.raised_at:
            path, _sep, text = where.partition(":")
            assert text, f"{key}: {where} does not say what to look for"
            source = ROOT / path
            if not source.is_file():
                missing.append(f"{key}: {path} is not in the tree")
            elif text not in source.read_text(encoding="utf-8"):
                missing.append(f"{key}: {text!r} is not in {path}")
    assert not missing, missing


def test_no_row_says_a_control_was_missing_when_the_screen_was_not_read() -> None:
    """The rule the read fix set, applied to every row: a read that did not answer
    never becomes a claim that something was not there."""
    for key, found in TABLE.items():
        said = found.message().lower()
        for forbidden in ("could not find", "not found", "missing"):
            assert forbidden not in said, f"{key} says {forbidden!r}: {found.message()}"


def test_every_row_is_one_sentence_and_one_promise() -> None:
    for key, found in TABLE.items():
        assert found.title == found.title.strip()
        assert not found.title.endswith("."), f"{key}: a title names the thing, it is not a sentence"
        assert len(found.title) <= 48, f"{key}: the title does not fit a pill line"
        sentence = found.sentence
        assert sentence.endswith("."), f"{key}: the sentence does not end"
        assert sentence.count(".") == 1, f"{key}: more than one sentence: {sentence}"
        assert len(sentence) <= 200, f"{key}: the sentence is longer than a person reads at once"
        for forbidden in ("Traceback", "Exception", "Error", "None", "errno"):
            assert forbidden not in sentence, f"{key}: the sentence carries a diagnostic: {sentence}"
        assert found.safe_exit.startswith("Leave it:"), f"{key}: the safe exit does not promise anything"
        assert found.fix and found.fix == found.fix.strip(), f"{key}: no fix"


def test_an_unknown_state_is_a_bug_and_says_which_rows_exist() -> None:
    with pytest.raises(KeyError) as raised:
        row("no_such_state")
    assert "no_such_state" in str(raised.value)
    assert "unreadable_window" in str(raised.value)


def test_the_message_of_a_row_is_the_four_parts_in_order() -> None:
    found = failures.TABLE["elevated_window"]
    assert found.message().splitlines() == [found.title, found.sentence, found.fix, found.safe_exit]


def test_a_model_timeout_gets_the_timeout_fix_and_not_the_stuck_one() -> None:
    """A timeout is not a stuck run, and the advice must not say it is.

    The model-timeout path used to hand back status "stuck", so the pill appended the
    stuck fix: "Say it again with the window open on the control you want". That tells a
    person to redo a step the model never reached. The status is the thing that decides
    the advice, so the status is what this pins.
    """
    from drishti.endings import STATUS_FIXES
    from drishti.engine.adapter import STATUS

    status = STATUS["no answer from the model"]
    assert status == "timeout", "a model timeout must not borrow the stuck status"
    fix = STATUS_FIXES[status]
    assert fix == STATUS_FIXES["timeout"]
    assert fix != STATUS_FIXES["stuck"]
    assert "window open on the control" not in fix
