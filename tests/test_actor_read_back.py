"""A typed line waits for the window, and still refuses when the text never arrives.

The drafting run on the Windows runner typed 78 characters, read the window back, found
74, and refused the line. The refusal was right: it declined to claim a success it could
not see, and that is the property this whole lane exists for. What was wrong was the
reading: Windows applies the keys to the edit control on its own thread, so a single read
straight after SendInput can land before the last characters do.

So the read polls, in short steps, inside a deadline. Two things must stay true and both
are proved here: the same line passes once the window catches up, and a window that never
holds the text is still refused, with both counts in the sentence. A check that accepted
the first 74 characters of a 78-character line would hide exactly the truncation this
exists to catch, so no test here accepts a prefix.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti import actor as actor_module
from drishti.actor import DesktopActor, WindowsRefused

LONG = "Notes for the release: the engine is ours, the gate is ours, the sink is ours."
PARTIAL = LONG[:74]


class FakeWindow(DesktopActor):
    """The type verb and the read-back, with a window that answers on a schedule."""

    def __init__(self, answers: list[str | None]) -> None:
        self.answers = list(answers)
        self.reads = 0
        self.window = 1
        self.title = "Untitled - Notepad"
        self.notes = []

    def _type(self, text: str, *, preserve_focus: bool = False) -> int:
        return len(text)

    def _resolve_window(self) -> bool:
        return True

    def read_text(self) -> str | None:
        self.reads += 1
        if len(self.answers) > 1:
            return self.answers.pop(0)
        return self.answers[0]


@pytest.fixture(autouse=True)
def short_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same shape, in milliseconds, so a refused read does not cost a second."""
    monkeypatch.setattr(actor_module, "READ_BACK_DEADLINE_S", 0.2)
    monkeypatch.setattr(actor_module, "READ_BACK_STEP_S", 0.01)


def typed(answers: list[str | None]) -> dict[str, Any]:
    window = FakeWindow(answers)
    return window.run({"line": f'type "{LONG}"'})


def test_a_read_that_lands_before_the_last_characters_does_not_refuse_the_line() -> None:
    """The runner's case: 74 characters on the first read, all of them a moment later."""
    window = FakeWindow([PARTIAL, PARTIAL, LONG])
    result = window.run({"line": f'type "{LONG}"'})
    assert result["did"] == f"typed {len(LONG)} chars into Untitled - Notepad", result
    assert result["text"] == LONG
    assert window.reads >= 3, f"the read was not retried ({window.reads} reads)"


def test_the_very_first_read_matching_is_still_one_read() -> None:
    """The ordinary case must not become slower or noisier than it was."""
    window = FakeWindow([LONG])
    result = window.run({"line": f'type "{LONG}"'})
    assert result["text"] == LONG
    assert window.reads == 1, window.reads


def test_a_window_that_never_holds_the_text_is_still_refused_with_both_counts() -> None:
    window = FakeWindow([PARTIAL])
    with pytest.raises(WindowsRefused) as caught:
        window.run({"line": f'type "{LONG}"'})
    sentence = str(caught.value)
    assert f"typed {len(LONG)} chars" in sentence, sentence
    assert f"shows {len(PARTIAL)}" in sentence, sentence
    assert window.reads > 1, "the read was not retried before refusing"


def test_a_prefix_is_not_a_pass() -> None:
    """74 of 78 characters is the truncation, not a near miss."""
    window = FakeWindow([PARTIAL])
    with pytest.raises(WindowsRefused):
        window.run({"line": f'type "{LONG}"'})


def test_a_window_that_cannot_be_read_at_all_still_passes_the_line_through() -> None:
    """No reader is not evidence of a bad typing, and this lane never claimed it was."""
    window = FakeWindow([None])
    result = window.run({"line": f'type "{LONG}"'})
    assert "text" not in result, result
    assert result["did"] == f"typed {len(LONG)} chars into Untitled - Notepad"
