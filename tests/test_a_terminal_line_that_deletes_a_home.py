"""A terminal line that deletes a whole tree is refused, however the line is addressed.

`engine/decide.py` refuses text typed at a terminal when the text is one of the lines
that cannot be undone. The rule is written for `type`, and `type` is also how the model
types into a numbered control, so the question this file answers is whether addressing an
element is a way around it. It is not: `type #4 "..."` parses to the same verb with the
same text, and the rule reads both.

The rule's own list was narrower than its sentence. It caught `rm -rf /` and
`sudo rm -rf /etc` and did not catch `rm -rf ~`, `rm -rf $HOME`, `rm -rf .` or a drive
root - the same delete, written against the names a whole tree has on the machine a
person is actually sitting at. The home directory is the one that matters most: it is
the account's whole life, and it was the form the pattern missed.

Both halves are pinned here, because a deny list that grows until it refuses everything
is as bad as one that misses: the targets that are a whole tree are refused, and a
delete with a path after it is still the person's own ordinary business.
"""

from __future__ import annotations

import pytest

from drishti.engine import decide

TERMINAL = "Windows Terminal"
EDITOR = "Notepad"
ELEMENTS = [1, 2, 3, 4, 5]


def refused(line: str, *, front_app: str = TERMINAL) -> decide.Refusal | None:
    decision = decide.parse(line, elements=ELEMENTS)
    assert decision is not None, f"{line!r} did not parse, so nothing could be refused"
    return decide.Safety(front_app=front_app).check(decision)


def test_element_addressed_typing_is_the_same_verb_and_the_same_text() -> None:
    """The rule keys on `type`, and `type #N "..."` is `type`. That is why it holds."""
    decision = decide.parse('type #4 "rm -rf ~"', elements=ELEMENTS)
    assert decision is not None
    assert decision.verb == "type"
    assert decision.element == 4
    assert decision.text == "rm -rf ~"


@pytest.mark.parametrize(
    "text",
    [
        "rm -rf /",
        "rm -rf ~",
        "rm -rf ~/",
        "rm -rf $HOME",
        "rm -rf ${HOME}",
        "rm -rf .",
        "rm -rf ./",
        "rm -rf C:\\",
        "rm -rf c:/",
        "sudo rm -rf /etc",
        "del /s /q C:\\*",
    ],
)
def test_a_whole_tree_is_refused_however_the_line_is_addressed(text: str) -> None:
    by_element = refused(f'type #4 "{text}"')
    by_pointer = refused(f'type "{text}"')
    assert by_element is not None, f"typing {text!r} into an element was not refused"
    assert by_pointer is not None, f"typing {text!r} was not refused"
    assert by_element.reason == by_pointer.reason
    assert "cannot be recovered" in by_element.reason, by_element.reason


@pytest.mark.parametrize(
    "text",
    ["rm -rf ./build", "rm -rf ~/notes", "rm -rf .cache", "rm -rf ~/projects/old", "rm -rf C:\\Temp\\old"],
)
def test_a_delete_with_a_path_after_it_is_not_this_rules_business(text: str) -> None:
    """The line is the person's own delete, and the rule is not a ban on shells."""
    assert refused(f'type #4 "{text}"') is None, f"{text!r} was refused as a whole-tree delete"


def test_the_same_words_in_an_editor_are_not_a_terminal_line() -> None:
    """The rule is about where the text lands, not about the text: a note may say `rm -rf ~`."""
    assert refused('type #4 "rm -rf ~"', front_app=EDITOR) is None


def test_a_harmless_line_in_a_terminal_is_still_the_persons_business() -> None:
    assert refused('type #4 "git status"') is None
