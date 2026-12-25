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

# The values a row asks for, so a template is never rendered with a brace in it.
VALUES: dict[str, dict[str, str]] = {
    "no_microphone": {"why": "sounddevice is not installed"},
    "model_not_downloaded": {"model": "ollama:qwen3-vl:2b"},
    "local_model_not_running": {"model": "ollama:qwen3-vl:2b"},
    "no_answer": {"which": "the model did not start answering", "limit": "20"},
    "line_sent_no_answer": {"line": "click Pay"},
}


def test_no_microphone_names_the_microphone_and_what_was_not_recorded() -> None:
    found = row("no_microphone")
    assert found.title == "No microphone to listen with"
    assert found.sentence == (
        "I could not open a microphone on this computer ({why}), so nothing was "
        "recorded and nothing you said was sent anywhere."
    )
    assert found.fix == (
        "Plug one in or switch it on, or install the 'voice' extra, then hold the key and say it again."
    )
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
        "The model this computer is set to run ({model}) has not been downloaded, so there is nothing here that can answer yet."
    )
    assert "ollama pull" in found.fix, found.fix
    # The one partial failure this build already promises: practice needs no model.
    assert found.safe_exit == "Leave it: practice works without it, and nothing was sent anywhere."


def test_local_model_not_running_says_nothing_was_sent_not_that_it_failed() -> None:
    found = row("local_model_not_running")
    assert found.title == "The local model is not running"
    assert found.sentence == (
        "Nothing is listening on this computer for the model ({model}), so the request was never sent."
    )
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
    assert found.fix == "Set a working key in the variable the setup page names, then start Drishti again."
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
        "The model did not answer in time ({which} within {limit} seconds), so this task "
        "stopped instead of waiting forever."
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
    said = say("no_answer", **VALUES["no_answer"])
    assert said.splitlines() == [
        found.title,
        found.sentence.format(**VALUES["no_answer"]),
        found.fix,
        found.safe_exit,
    ]


def test_a_line_that_was_left_alone_is_named_after_the_cause_and_before_the_way_back() -> None:
    found = row("unreadable_window")
    said = say("unreadable_window", left_alone="click #4")
    lines = said.splitlines()
    assert "I did not run: click #4" in lines
    assert lines.index("I did not run: click #4") > lines.index(found.sentence)
    assert lines.index("I did not run: click #4") < lines.index(found.fix)


def test_a_line_that_was_sent_and_never_answered_says_it_may_have_run() -> None:
    """The state that used to read as a failure: "failed" invites the same line twice."""
    found = row("line_sent_no_answer")
    said = found.ending(**VALUES["line_sent_no_answer"])
    assert "may have run" in said
    assert "click Pay" in said
    assert "failed" not in said.lower()
    assert "did not run" not in said.lower()


def test_a_line_whose_answer_had_no_look_after_it_says_so() -> None:
    """The line a confirmation approved is judged on a look taken after the answer."""
    found = row("no_look_since_the_answer")
    said = found.message()
    assert "not looked at again" in said
    assert "nothing was sent" in said
    assert "taken before it" in said
    # It must not read as though the person did something wrong: they answered, and the
    # machine is what failed to look again.
    assert not said.lower().startswith("you ")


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
        "line_sent_no_answer",
        "no_look_since_the_answer",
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
        said = found.message(**VALUES.get(key, {})).lower()
        for forbidden in ("could not find", "not found", "missing"):
            assert forbidden not in said, f"{key} says {forbidden!r}: {said}"


def test_every_row_is_one_sentence_and_one_promise() -> None:
    for key, found in TABLE.items():
        assert found.title == found.title.strip()
        assert not found.title.endswith("."), f"{key}: a title names the thing, it is not a sentence"
        assert len(found.title) <= 48, f"{key}: the title does not fit a pill line"
        sentence = found.sentence.format(**VALUES.get(key, {}))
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
    assert found.message().splitlines() == [found.title, found.ending(), found.safe_exit]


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


# ---------------------------------------------------------------------------
# Where each row is said from now. The site takes the row's words, and the literal it
# used to compose is gone: putting one of those literals back fails that row's test.
WIRED: tuple[tuple[str, str, str, str], ...] = (
    (
        "no_microphone",
        "src/drishti/talk.py",
        "the microphone could not be opened",
        'failure_say("no_microphone", why=str(exc))',
    ),
    (
        "no_microphone",
        "src/drishti/client/listen.py",
        "the microphone could not be opened",
        'failure_say("no_microphone", why=str(exc))',
    ),
    ("no_model", "src/drishti/pill/face.py", "No model yet.", 'failure_row("no_model")'),
    (
        "model_not_downloaded",
        "src/drishti/screenanswer.py",
        "does not have that model pulled",
        'key = "local_model_not_running" if state.server != "ready" else "model_not_downloaded"',
    ),
    (
        "local_model_not_running",
        "src/drishti/engine/provider/errors.py",
        "Nothing is listening there yet",
        '_fix("local_model_not_running")',
    ),
    ("key_refused", "src/drishti/engine/provider/errors.py", "until the key is fixed.", '_fix("key_refused")'),
    (
        "model_unreachable",
        "src/drishti/engine/provider/errors.py",
        "until the address or the connection is fixed",
        '_fix("model_unreachable")',
    ),
    ("elevated_window", "src/drishti/act/win_post.py", "higher integrity level", 'failure_row("elevated_window")'),
    ("action_refused", "src/drishti/engine/recover.py", "refused before it was sent", 'failure_row("action_refused")'),
    ("action_refused", "src/drishti/engine/loop.py", "refused before it was sent", 'failure_row("action_refused")'),
    ("no_answer", "src/drishti/engine/adapter.py", "pick another model.", 'failure_row("no_answer")'),
    ("no_change", "src/drishti/engine/session.py", 'error="the screen did not change"', 'failure_row("no_change")'),
)


@pytest.mark.parametrize("wired", WIRED, ids=[f"{key}-{Path(path).name}" for key, path, _l, _m in WIRED])
def test_the_raise_site_says_the_row_and_not_its_own_words(wired: tuple[str, str, str, str]) -> None:
    key, path, literal, marker = wired
    source = (ROOT / path).read_text(encoding="utf-8")
    assert literal not in source, f"{path} is composing its own words again: {literal!r}"
    assert marker in source, f"{path} does not take the {key} row"


def test_a_row_with_a_value_pins_the_rendered_sentence_not_only_the_template() -> None:
    """A parameter is only safe if what comes out is the sentence a person reads."""
    assert say("no_microphone", why="sounddevice is not installed") == (
        "No microphone to listen with\n"
        "I could not open a microphone on this computer (sounddevice is not installed), so nothing was "
        "recorded and nothing you said was sent anywhere.\n"
        "Plug one in or switch it on, or install the 'voice' extra, then hold the key and say it again.\n"
        "Leave it: nothing was recorded, so there is nothing to undo."
    )
    assert row("no_answer").ending(which="the model did not start answering", limit="20") == (
        "The model did not answer in time (the model did not start answering within 20 seconds), "
        "so this task stopped instead of waiting forever. Try again, or pick another model."
    )


def test_a_row_that_needs_a_value_says_which_one_when_it_is_missing() -> None:
    with pytest.raises(KeyError) as raised:
        say("local_model_not_running")
    assert "model" in str(raised.value)
