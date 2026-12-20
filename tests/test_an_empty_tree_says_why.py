"""An empty element tree is a failure with a cause, never a silent success.

On a real laptop, Notepad in the foreground and Ollama running, the record said
`"elements": 0` on every turn. Both runs. Nothing said whether the reader was missing,
refused, died, timed out, or ran and found nothing - and a bare zero looks exactly like a
model that could not work the window. That is the failure this file pins: a walk that found
nothing must say so, in the record and to the planner, in words that name the cause.

The three ways a zero can happen are already three different log lines. What was missing
was the reason travelling with the number.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.elements import EMPTY_TREE_NOTE, ElementStore
from drishti.server.session import Session

from tests.test_elements_platform import FRAME, session_stub  # noqa: F401 - the shared stub


class EmptyReader:
    """A reader that runs, answers, and found nothing - the case that was silent."""

    unnamed = 0

    def read(self, *args: Any, **kwargs: Any) -> list[Any]:
        return []


def test_a_walk_that_found_nothing_records_why(capsys: pytest.CaptureFixture[str]) -> None:
    stub = session_stub()
    stub._element_reader = EmptyReader()

    Session.refresh_elements(stub)

    err = capsys.readouterr().err
    assert "elements: the reader ran and found nothing" in err, err
    assert stub.elements.note == EMPTY_TREE_NOTE, (
        f"an empty table left no reason on the store: {stub.elements.note!r}"
    )
    assert stub.elements.count == 0


def test_the_reason_is_a_sentence_and_not_a_zero() -> None:
    """The note is what a planner and a person read, so it has to say what happened."""
    assert "found no controls" in EMPTY_TREE_NOTE, EMPTY_TREE_NOTE
    assert "not a window with nothing on it" in EMPTY_TREE_NOTE, EMPTY_TREE_NOTE


def test_a_table_that_arrives_clears_the_reason() -> None:
    """A stale reason must not outlive the problem it describes."""
    from drishti.elements import ElementTable

    store = ElementStore()
    store.note = EMPTY_TREE_NOTE
    store.put(ElementTable(table="t1", frame_seq=1, width=100, height=100, elements={}))

    assert store.note == "", f"the reason survived a table that arrived: {store.note!r}"


def test_the_client_says_so_when_its_own_walk_finds_nothing() -> None:
    """The client reads its own tree too, and that path had the same silence."""
    from drishti.structure import ocr_read

    read = ocr_read.read_screen(EmptyReader(), None)

    assert read.elements == []
    assert read.note, "an empty walk produced no sentence"
    assert "found no controls" in read.note, read.note


def test_a_read_that_expires_says_so_and_not_that_the_window_was_empty(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A timeout is not an absence. Both give 0 elements and they are different facts.

    On a real laptop the record said `elements: 0` and nothing else, and a walk that ran
    out of time, a helper that died and a window with nothing in it were indistinguishable
    from outside. The number stays the same; the sentence does not.
    """
    from drishti.structure.uia_win import UiaTimeout

    stub = session_stub(platform="windows")
    stub._read_deadline = 1.5

    def times_out(*args: Any, **kwargs: Any) -> Any:
        raise UiaTimeout("the window did not answer")

    stub._elements_read = times_out

    Session.refresh_elements(stub)

    err = capsys.readouterr().err
    assert "could not be read within" in err, err
    assert "did not answer within 1.50 s" in stub.elements.note, stub.elements.note
    assert "never read" in stub.elements.note, stub.elements.note


def test_a_helper_that_could_not_run_says_that_instead() -> None:
    """The other two reasons a zero can mean, each with its own sentence."""
    from drishti.elements import helper_died_note, helper_error_note

    assert "died" in helper_died_note("exit code 3"), helper_died_note("exit code 3")
    assert "could not run" in helper_error_note(RuntimeError("no UIAutomationCore")), helper_error_note(
        RuntimeError("no UIAutomationCore")
    )
