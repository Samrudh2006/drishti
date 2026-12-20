"""The window a posted line names, and the class that says whether it is a control.

A posted click that does nothing is one of two faults: it went to a window that is not the
control, or to the control and the control ignored it. The class name in the answer is what
tells them apart in a log, so the sentence is built by a pure function and tested here.
"""

from __future__ import annotations

from drishti.act.win_post import window_label


def test_the_label_carries_the_program_the_process_and_the_class() -> None:
    said = window_label("powershell.exe", 8672, "WindowsForms10.BUTTON.app.0.141b42a")
    assert said == "powershell.exe (pid 8672) [WindowsForms10.BUTTON.app.0.141b42a]", said


def test_a_window_with_no_class_reads_as_it_did_before() -> None:
    assert window_label("notepad.exe", 6712) == "notepad.exe (pid 6712)"
    assert window_label("notepad.exe", 6712, "") == "notepad.exe (pid 6712)"


def test_a_window_whose_program_cannot_be_read_still_names_its_process() -> None:
    assert window_label("", 4242, "Edit") == "pid 4242 [Edit]"


def test_nothing_readable_names_nothing_rather_than_a_bare_class() -> None:
    assert window_label("", 0, "Edit") == ""
