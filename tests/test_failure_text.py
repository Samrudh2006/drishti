"""The sentence a person reads when a task ends without finishing.

Every status has its own sentence, and each of them names the one fact the person
needs - the model that failed, the turns that ran out, the line that was refused
before the client ever saw it - and then the one next action this build knows for
that ending. Where it knows none, the ending says so instead of inventing a step.
"""

from __future__ import annotations

import pytest

from drishti.endings import CODE_FIXES, NO_FIX, STATUS_FIXES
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
    text = failure_message(
        Result(
            "error", error="the model call to openai:gpt-6-luna failed: ConnectError", failed_model="openai:gpt-6-luna"
        )
    )
    assert text == "Model call failed (openai:gpt-6-luna): the model call to openai:gpt-6-luna failed: ConnectError"


def test_a_model_call_failure_adds_no_second_next_action() -> None:
    """The provider's own advice is already the next action, so it is not said twice."""
    text = failure_message(
        Result(
            "error",
            error=(
                "HTTP 401 from api.example.com: Incorrect API key provided. "
                "Trying again will not help until the key is fixed."
            ),
            failed_model="openrouter:google/gemini-3.1-flash-lite",
        )
    )
    assert text.endswith("until the key is fixed.")
    assert NO_FIX not in text


def test_a_failure_with_no_model_named_still_says_it_failed() -> None:
    text = failure_message(Result("error", error="no frames captured"))
    assert text.startswith("Task failed: no frames captured")
    assert text.endswith(NO_FIX), text


def test_a_cap_stop_names_the_cap_and_offers_a_continue() -> None:
    """The ending that used to blame the person's phrasing for a limit this build set.

    It counted turns and then said "say it as smaller steps": advice for a request that
    was too big, which is not what happened, and no way to carry on. A budget stop ends
    exactly at the cap, so the number it names is that cap.
    """
    assert failure_message(Result("max_turns", turns=30)) == (
        "I stopped after 30 steps on this task. Nothing is lost; the screen is where I left it. "
        + STATUS_FIXES["max_turns"]
    )
    assert failure_message(Result("max_turns", turns=1)) == (
        "I stopped after 1 step on this task. Nothing is lost; the screen is where I left it. "
        + STATUS_FIXES["max_turns"]
    )
    text = failure_message(Result("max_turns", turns=20))
    assert "20" in text, text
    assert "smaller steps" not in text, f"the ending blames the person's phrasing again: {text}"
    assert "continue" in text.lower(), f"the ending offers no way on: {text}"
    # A run that reports no count still says a limit stopped it, and never "after 0 steps".
    assert failure_message(Result("max_turns")) == (
        "I stopped at the step limit on this task. Nothing is lost; the screen is where I left it. "
        + STATUS_FIXES["max_turns"]
    )


def test_a_time_limit_says_so() -> None:
    assert failure_message(Result("timeout")) == "Task exceeded its time limit. " + STATUS_FIXES["timeout"]


def test_the_repeat_guard_keeps_its_fixed_sentence() -> None:
    """The guard's reason quotes the model's lines, so it is never echoed."""
    text = failure_message(Result("stuck", error='skipped a third attempt at the same actions: type "[text withheld]"'))
    assert text == "Stopped: the same actions kept repeating without progress. " + STATUS_FIXES["stuck"]
    assert "withheld" not in text


def test_any_other_stuck_run_keeps_its_own_reason() -> None:
    text = failure_message(Result("stuck", error="the model did not answer within 30 s"))
    assert text == "the model did not answer within 30 s. " + STATUS_FIXES["stuck"]


def test_a_stuck_run_with_no_reason_names_no_cause() -> None:
    assert failure_message(Result("stuck")) == ("Stopped: the task could not make progress. " + STATUS_FIXES["stuck"])


def test_a_stop_is_a_stop() -> None:
    assert failure_message(Result("stopped", summary="stopped")) == ("Task stopped. " + STATUS_FIXES["stopped"])


def test_an_unverified_run_keeps_the_claim_and_the_reason() -> None:
    text = failure_message(Result("unverified", summary="saved the file", error="the screen did not change"))
    assert text == ("Task ended without verification: the screen did not change. " + STATUS_FIXES["unverified"])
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


def test_a_refusal_code_is_replaced_by_its_sentence_and_its_way_out() -> None:
    """The planner reads `guide_mode`; the person reads what the mode does and how to leave it."""
    result = Result(
        "nothing sent",
        error="guide_mode: Guide mode shows and does not act, so the line was not sent",
        refusals=["click 10 20: guide_mode: Guide mode shows and does not act, so the line was not sent"],
    )
    text = failure_message(result)
    assert text.startswith("Nothing was sent: Guide mode shows and does not act, so the line was not sent"), text
    assert "guide_mode" not in text, text
    assert text.endswith(CODE_FIXES["guide_mode"]), text


def test_a_line_the_client_refused_reaches_the_ending_with_its_action() -> None:
    """A refusal that came back on the ack is the commonest way a person meets one."""
    from drishti.brain.loop import RunResult

    result = RunResult(
        "stopped",
        summary="command failed or denied",
        refusals=[
            "click 10 20: confirmation_pending: a confirmation is on screen and unanswered, so this line did not run"
        ],
    )
    text = failure_message(result)
    assert "Refused before it was sent: click 10 20: a confirmation is on screen" in text, text
    assert text.endswith(CODE_FIXES["confirmation_pending"]), text


def test_an_unclassified_reason_says_no_step_is_known() -> None:
    text = failure_message(Result("error", error="something nobody classified"))
    assert text == "Task failed: something nobody classified. " + NO_FIX


def test_the_ending_stays_inside_its_bound() -> None:
    long = "x" * 1000
    assert len(failure_message(Result("error", error=long))) <= 300
    assert len(failure_message(Result("stuck", error=long, refusals=[long]))) <= 300


@pytest.mark.parametrize("status", ["error", "max_turns", "timeout", "stuck", "stopped", "unverified"])
def test_every_status_reads_as_a_sentence(status: str) -> None:
    text = failure_message(Result(status))
    assert text and text[0].isupper(), text
    assert not text.endswith((":", " -")), text


@pytest.mark.parametrize("status", sorted(STATUS_FIXES))
def test_every_status_that_owns_its_ending_carries_its_next_action(status: str) -> None:
    assert failure_message(Result(status)).endswith(STATUS_FIXES[status])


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
    assert text.endswith(STATUS_FIXES["nothing sent"]), text


def test_the_word_is_not_the_old_one_for_a_run_that_did_send() -> None:
    """A run that got one line out and then failed keeps its own ending."""
    text = failure_message(Result("stuck", error="the client refused the second line"))
    assert not text.startswith("Nothing was sent"), text
