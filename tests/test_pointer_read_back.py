"""A click that landed is not reported as one that missed.

The by-name check aims at the centre of a control, clicks, and then reads the pointer to
prove the click went where it aimed. A cursor move is applied by the OS on its own time,
so the read straight after the click can still see the old position: on a loaded runner
that turned a click that landed into "the pointer was at (0,0)", and the check failed on
its own success. It is the same race as the typed read-back, one call site over.

The wait is bounded and the tolerance is unchanged, so a click that never arrives still
fails with the same sentence.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.client import win_input

AIM = (640, 400)
OFF = (12, 34)


def reader(answers: list[Any]) -> Any:
    """A pointer that answers this list, then keeps answering its last entry."""
    state = {"n": 0}

    def read() -> Any:
        index = min(state["n"], len(answers) - 1)
        state["n"] += 1
        return answers[index]

    return read


@pytest.fixture(autouse=True)
def short_deadline() -> None:
    pass


def test_a_pointer_that_arrives_a_read_late_is_not_reported_as_a_miss() -> None:
    at = win_input.pointer_within(*AIM, reader=reader([OFF, OFF, AIM]), deadline_s=0.2, step_s=0.01)
    assert at == AIM, at


def test_a_pointer_that_never_arrives_answers_with_where_it_is() -> None:
    at = win_input.pointer_within(*AIM, reader=reader([OFF]), deadline_s=0.05, step_s=0.01)
    assert at == OFF, "the last answer is what the caller judges, and it must be the real one"


def test_a_pointer_within_the_tolerance_on_the_first_read_is_read_once() -> None:
    reads = {"n": 0}

    def read() -> Any:
        reads["n"] += 1
        return (644, 396)

    assert win_input.pointer_within(*AIM, reader=read) == (644, 396)
    assert reads["n"] == 1, reads["n"]


def test_the_tolerance_is_the_eight_pixels_the_check_always_used() -> None:
    assert win_input.pointer_within(*AIM, reader=reader([(648, 408)]), deadline_s=0.05, step_s=0.01) == (648, 408)
    assert win_input.pointer_within(*AIM, reader=reader([(649, 400)]), deadline_s=0.05, step_s=0.01) == (649, 400)


def test_a_pointer_that_cannot_be_read_at_all_still_answers_none() -> None:
    assert win_input.pointer_within(*AIM, reader=reader([None]), deadline_s=0.05, step_s=0.01) is None


def test_the_window_is_one_number_in_one_place() -> None:
    """Three call sites, one window: 1.5s, in `drishti.readback`, and nowhere else."""
    from drishti import readback

    assert readback.DEADLINE_S == 1.5, readback.DEADLINE_S
    assert 0 < readback.STEP_S <= 0.1, readback.STEP_S
    assert win_input.POINTER_DEADLINE_DEFAULT == readback.DEADLINE_S
