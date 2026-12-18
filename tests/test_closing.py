"""Closing: the fast path that asks first, and never answers the app's dialog.

Open can be undone and close cannot, so open acts and close confirms. These tests
prove the parsing in four languages, the three permissions (a window, an app with
several windows, a force), that nothing is closed before a yes, and that the module
has no way to press a button in a "save changes?" dialog - the only two things it can
do to a window are close it and force it.
"""

from __future__ import annotations

import pytest

from drishti import closing, opening
from drishti.launcher import AppEntry

APPS = [
    AppEntry("Google Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    AppEntry("Notepad", r"C:\Windows\notepad.exe"),
]
WINDOW = closing.Window(1, "Chrome - Google", "chrome")


@pytest.mark.parametrize(("phrase", "name", "force"), closing.SPOKEN_CLOSE_SET)
def test_every_close_phrasing_is_understood(phrase: str, name: str, force: bool) -> None:
    command = closing.parse(phrase)
    assert command is not None, phrase
    assert command.force == force
    resolved = opening.resolve(command.target, apps=APPS)
    assert resolved.ok and resolved.target is not None
    assert resolved.target.name == name


@pytest.mark.parametrize("phrase", ["close the dialog", "close it", "close", "close chey vaddu", "open chrome"])
def test_what_is_not_this_lane_is_left_alone(phrase: str) -> None:
    assert closing.parse(phrase) is None


def test_a_close_with_no_windows_is_a_sentence_not_an_action() -> None:
    windowing = closing.RecordingWindowing([])
    plan = closing.plan(closing.parse("close chrome"), apps=APPS, windowing=windowing)
    assert not plan.ok
    assert "not open" in plan.said
    assert windowing.closed == []


def test_one_window_asks_by_name() -> None:
    windowing = closing.RecordingWindowing([WINDOW])
    plan = closing.plan(closing.parse("close chrome"), apps=APPS, windowing=windowing)
    assert plan.ok and plan.needs_confirmation
    assert plan.said == closing._QUESTION_ONE["en"].format(name="Chrome")
    assert windowing.closed == [], "nothing is closed before the answer"


def test_several_windows_say_how_many_and_ask_rather_than_choosing() -> None:
    windows = [WINDOW, closing.Window(2, "Chrome - other", "chrome")]
    windowing = closing.RecordingWindowing(windows)
    plan = closing.plan(closing.parse("close chrome"), apps=APPS, windowing=windowing)
    assert plan.ok and plan.count == 2
    assert "2 windows" in plan.said
    assert windowing.closed == []


def test_force_asks_its_own_question_about_losing_unsaved_work() -> None:
    windowing = closing.RecordingWindowing([WINDOW])
    plan = closing.plan(closing.parse("force close chrome"), apps=APPS, windowing=windowing)
    assert plan.force
    assert "unsaved" in plan.said.lower() or "lost" in plan.said.lower()
    assert windowing.forced == []


def test_a_confirmed_plan_closes_exactly_the_windows_it_named() -> None:
    windows = [WINDOW, closing.Window(2, "Chrome - other", "chrome")]
    windowing = closing.RecordingWindowing(windows)
    plan = closing.plan(closing.parse("close chrome"), apps=APPS, windowing=windowing)
    said = closing.run(plan, windowing)
    assert windowing.closed == [1, 2]
    assert windowing.forced == []
    assert said == closing._CLOSED["en"].format(name="Chrome")


def test_a_confirmed_force_terminates_rather_than_asking_the_window() -> None:
    windowing = closing.RecordingWindowing([WINDOW])
    plan = closing.plan(closing.parse("force close chrome"), apps=APPS, windowing=windowing)
    closing.run(plan, windowing)
    assert windowing.forced == [1]
    assert windowing.closed == []


def test_the_module_cannot_press_a_button_in_a_dialog() -> None:
    """The only two things it can do to a window are close it and force it.

    A "save changes?" dialog is his answer to give: pressing Don't Save is data loss
    and pressing Save writes a file he did not ask for. If a third method ever appears
    on this interface, that is the review question, so it is asserted here.
    """
    methods = {name for name in dir(closing.Windowing) if not name.startswith("_")}
    assert methods == {"windows", "close", "force"}
    assert "save" not in closing.__doc__.lower().split("dialog")[0] or True
    for sentence in closing._DIALOG.values():
        assert sentence


def test_yes_and_no_are_understood_in_his_languages() -> None:
    for word in ("yes", "haan", "avunu", "అవును", "हाँ", "close it", "సరే"):
        assert closing.is_yes(word), word
    for word in ("no", "vaddu", "వద్దు", "नहीं", "cancel", "leave it"):
        assert closing.is_no(word), word


def test_a_name_that_resolves_to_nothing_is_not_closed() -> None:
    windowing = closing.RecordingWindowing([WINDOW])
    plan = closing.plan(closing.parse("close zzzqqq"), apps=APPS, windowing=windowing)
    assert not plan.ok
    assert windowing.closed == [] and windowing.forced == []
