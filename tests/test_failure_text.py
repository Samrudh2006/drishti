"""The sentence a person reads when a task ends without finishing.

Every status has its own sentence, and each of them names the one fact the person
needs: the model that failed, the turns that ran out, or the line that was refused
before the client ever saw it.
"""

from __future__ import annotations

import pytest

from drishti.server.session import failure_message, failure_note


class Result:
    def __init__(self, status: str, **fields: object) -> None:
        self.status = status
        self.summary = fields.pop("summary", "")
        self.turns = fields.pop("turns", 0)
        self.error = fields.pop("error", None)
        self.failed_model = fields.pop("failed_model", "")
        self.refusals = fields.pop("refusals", [])
        for name, value in fields.items():
            setattr(self, name, value)


def test_a_failed_call_names_the_model() -> None:
    text = failure_message(Result("error", error="the model call to openai:gpt-6-luna failed: ConnectError", failed_model="openai:gpt-6-luna"))
    assert text == "Model call failed (openai:gpt-6-luna): the model call to openai:gpt-6-luna failed: ConnectError"


def test_a_failure_with_no_model_named_still_says_it_failed() -> None:
    assert failure_message(Result("error", error="no frames captured")) == "Task failed: no frames captured"


def test_the_turn_count_is_the_turns_that_ran() -> None:
    assert failure_message(Result("max_turns", turns=1)) == "Stopped after 1 turn without finishing"
    assert failure_message(Result("max_turns", turns=6)) == "Stopped after 6 turns without finishing"


def test_a_time_limit_says_so() -> None:
    assert failure_message(Result("timeout")) == "Task exceeded its time limit"


def test_the_repeat_guard_keeps_its_fixed_sentence() -> None:
    """The guard's reason quotes the model's lines, so it is never echoed."""
    text = failure_message(
        Result("stuck", error='skipped a third attempt at the same actions: type "[text withheld]"')
    )
    assert text == "Stopped: the same actions kept repeating without progress"
    assert "withheld" not in text


def test_any_other_stuck_run_keeps_its_own_reason() -> None:
    text = failure_message(Result("stuck", error="the model did not answer within 30 s"))
    assert text == "the model did not answer within 30 s"


def test_a_stuck_run_with_no_reason_names_no_cause() -> None:
    assert failure_message(Result("stuck")) == "Stopped: the task could not make progress"


def test_a_stop_is_a_stop() -> None:
    assert failure_message(Result("stopped", summary="stopped")) == "Task stopped"


def test_an_unverified_run_keeps_the_claim_and_the_reason() -> None:
    text = failure_message(Result("unverified", summary="saved the file", error="the screen did not change"))
    assert text == "Task ended without verification: the screen did not change"
    note = failure_note(Result("unverified", summary="saved the file"), text)
    assert note == "Not verified: saved the file"


# -- the refusal that never reached the client --------------------------------


def test_a_refused_line_is_in_the_ending() -> None:
    """A line the gate refused leaves no trace anywhere else."""
    result = Result(
        "stuck",
        error="the frame this line was read from is 4.5 s old, so the target may have moved",
        refusals=["click 10 20: the frame this line was read from is 4.5 s old, so the target may have moved"],
    )
    text = failure_message(result)
    assert "Refused before it was sent: click 10 20" in text, text


def test_a_refusal_reaches_the_history_note_too() -> None:
    result = Result("stuck", error="", refusals=["press return: this sends a message, so I am asking first"])
    text = failure_message(result)
    assert failure_note(result, text) == text


def test_the_ending_stays_inside_its_bound() -> None:
    long = "x" * 1000
    assert len(failure_message(Result("error", error=long))) <= 300
    assert len(failure_message(Result("stuck", error=long, refusals=[long]))) <= 300


@pytest.mark.parametrize("status", ["error", "max_turns", "timeout", "stuck", "stopped", "unverified"])
def test_every_status_reads_as_a_sentence(status: str) -> None:
    text = failure_message(Result(status))
    assert text and text[0].isupper(), text
    assert not text.endswith((":", " -")), text


def test_a_run_that_sent_nothing_says_so_and_names_the_refusal() -> None:
    """The word the loop and the caller now share for "it tried, nothing went out"."""
    text = failure_message(
        Result(
            "nothing sent",
            error="the frame this line was read from is 4.5 s old, so the target may have moved",
            refusals=["click 10 20: the frame this line was read from is 4.5 s old"],
        )
    )
    assert text.startswith("Nothing was sent: the frame this line was read from is 4.5 s old"), text
    assert "Refused before it was sent: click 10 20" in text, text


def test_the_word_is_not_the_old_one_for_a_run_that_did_send() -> None:
    """A run that got one line out and then failed keeps its own ending."""
    text = failure_message(Result("stuck", error="the client refused the second line"))
    assert not text.startswith("Nothing was sent"), text
