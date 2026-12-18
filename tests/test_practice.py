"""The practice canvas: what it reads, what it presses, and what makes a task done.

The claims held down here are the ones a first run is tempted to make up:

* the three sentences are read by a grammar, and a sentence it does not know is refused
  with the three it does - a practice that guessed would teach a person that this canvas
  understands them, and the real thing understands them for a different reason;
* a name is resolved by the resolver the product clicks with, and the point it presses is
  the centre of the box that name resolved to;
* a task is done when the canvas shows the change that control was asked to make, and not
  when a click was sent. A control that already said what the sentence asked for does not
  count, and a press that lands over a different control does not count;
* the number in the record is anchored to the install when the installer left a timestamp,
  and to the first launch when it did not, and the record says which.

Nothing here starts a browser or a server; the page and the door are
`tests/test_practice_page.py`, and the real keys and real clicks are
`tests/test_practice_browser.py`.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from drishti.client import practice


@pytest.fixture(autouse=True)
def state_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test writes into its own folder, never a real profile."""
    folder = tmp_path / "state"
    monkeypatch.setenv("DRISHTI_STATE_DIR", str(folder))
    return folder


def controls(*, checked: bool = False, value: str = "", finished: bool = False) -> list[dict[str, Any]]:
    """The three boxes the page draws, at boxes a person could press."""
    return [
        {"id": "practice-note", "role": "edit", "title": "Practice note", "x": 40, "y": 120, "w": 200, "h": 32,
         "value": value, "checked": False, "finished": False},
        {"id": "practice-done", "role": "checkbox", "title": "Practice done", "x": 40, "y": 170, "w": 20, "h": 20,
         "value": "", "checked": checked, "finished": False},
        {"id": "practice-finish", "role": "button", "title": "Finish practice", "x": 40, "y": 210, "w": 120, "h": 32,
         "value": "", "checked": False, "finished": finished},
    ]


def started(**kwargs: Any) -> practice.Practice:
    """A practice whose chord has been held and whose canvas is drawn."""
    canvas = practice.Practice(**kwargs)
    canvas.draw(controls())
    canvas.hold(["Control", "Alt", "Space"], 420)
    return canvas


# ------------------------------------------------------------------- the sentences


def test_the_three_sentences_are_read() -> None:
    first = practice.read("tick practice done")
    assert (first.kind, first.name) == ("press", "practice done")
    second = practice.read("type hello into the practice note")
    assert (second.kind, second.name, second.text) == ("type", "practice note", "hello")
    third = practice.read("press finish practice")
    assert (third.kind, third.name) == ("press", "finish practice")


def test_the_words_people_wrap_a_request_in_do_not_change_it() -> None:
    assert practice.read("Please tick the box that says practice done") == practice.Request("press", "practice done")
    assert practice.read("Drishti, type hello in the practice note") == practice.Request("type", "practice note", "hello")
    assert practice.read("  CLICK   Finish practice.  ") == practice.Request("press", "finish practice")


def test_a_sentence_it_does_not_know_is_refused_with_the_three_it_does() -> None:
    with pytest.raises(practice.Unreadable) as refused:
        practice.read("open notepad and type the shopping list")
    assert refused.value.known == practice.SENTENCES
    assert "knows three sentences" in str(refused.value)


def test_type_without_a_place_to_put_the_words_says_so() -> None:
    with pytest.raises(practice.Unreadable) as refused:
        practice.read("type hello")
    assert "does not say where the words go" in str(refused.value)


# ------------------------------------------------------------------- the resolution


def test_the_press_goes_to_the_centre_of_the_box_the_name_resolved_to() -> None:
    canvas = started()
    answer = canvas.say("tick practice done")
    assert answer["ok"] is True
    assert answer["line"] == "press #2"
    assert answer["control"] == "practice-done"
    # The box drawn above, centred the way `dispatch.element_centre` centres every box.
    assert answer["centre"] == [50, 180]


def test_every_line_it_plans_is_one_the_client_can_carry_out() -> None:
    canvas = started()
    for sentence, verb, hit, table in (
        ("tick practice done", "press #", "practice-done", controls(checked=True)),
        ("type hello into the practice note", "type #", "practice-note", controls(checked=True, value="hello")),
        ("press finish practice", "press #", "practice-finish", controls(checked=True, value="hello", finished=True)),
    ):
        answer = canvas.say(sentence)
        parsed = practice.parse(str(answer["line"]))
        assert parsed.verb == verb
        assert parsed.lane == "element"
        assert canvas.carried({"hit": hit, "controls": table})["ok"] is True


def test_a_name_no_control_carries_is_refused_with_the_nearest() -> None:
    canvas = started()
    answer = canvas.say("press the moon")
    assert answer["ok"] is False
    assert "no control on the canvas is called 'moon'" in answer["error"]
    assert answer["near"], "a miss has to say what was on the canvas instead"
    assert canvas.record()["misses"] == 1


def test_naming_a_later_control_says_which_one_is_next() -> None:
    canvas = started()
    answer = canvas.say("press finish practice")
    assert answer["ok"] is False
    assert "the next one is 'Practice done'" in answer["error"]
    assert "tick practice done" in answer["error"]


def test_the_chord_has_to_be_held_before_anything_is_read() -> None:
    canvas = practice.Practice()
    canvas.draw(controls())
    answer = canvas.say("tick practice done")
    assert answer["ok"] is False
    assert answer["error"] == "hold the three keys first"


def test_a_chord_let_go_too_soon_does_not_count() -> None:
    canvas = practice.Practice()
    canvas.draw(controls())
    state = canvas.hold(["Control", "Alt", "Space"], practice.MIN_HOLD_MS - 20)
    assert state["chord"] is None
    assert state["held"]["too_short"] is True
    state = canvas.hold(["Control", "Alt", "Space"], practice.MIN_HOLD_MS + 20)
    assert state["chord"] is not None
    assert state["phase"] == "say"


def test_two_keys_are_not_the_chord() -> None:
    canvas = practice.Practice()
    state = canvas.hold(["Control", "Alt"], 400)
    assert state["chord"] is None
    assert state["phase"] == "hold"


# ------------------------------------------------------------------- the change check


def test_a_task_is_done_only_when_the_canvas_shows_the_change() -> None:
    canvas = started()
    canvas.say("tick practice done")
    missed = canvas.carried({"hit": "practice-done", "controls": controls(checked=False)})
    assert missed["ok"] is False
    assert "still unticked" in missed["error"]
    assert canvas.current is not None and canvas.current.key == "tick"

    done = canvas.carried({"hit": "practice-done", "controls": controls(checked=True)})
    assert done["ok"] is True
    assert done["carried"]["verified"] is True
    assert done["carried"]["hit"] == "practice-done"
    assert canvas.current is not None and canvas.current.key == "type"


def test_a_control_that_already_said_it_does_not_count_as_the_press() -> None:
    """An unticked box that is ticked is the press. A box already ticked is not.

    This is what makes the check a change check rather than a reading: somebody who ticks
    the box by hand and then says the sentence would otherwise be told that Drishti did it.
    """
    canvas = started()
    canvas.say("tick practice done")
    assert canvas.carried({"hit": "practice-done", "controls": controls(checked=True)})["ok"] is True

    already = started()
    already.draw(controls(checked=True))
    already.say("tick practice done")
    refused = already.carried({"hit": "practice-done", "controls": controls(checked=True)})
    assert refused["ok"] is False
    assert "already ticked" in refused["error"]


def test_a_press_that_lands_over_another_control_is_a_miss() -> None:
    canvas = started()
    canvas.say("tick practice done")
    answer = canvas.carried({"hit": "practice-note", "controls": controls(checked=True)})
    assert answer["ok"] is False
    assert "was over 'Practice note'" in answer["error"]
    assert canvas.record()["misses"] == 1


def test_typing_is_judged_on_what_the_field_says() -> None:
    canvas = started()
    canvas.say("tick practice done")
    canvas.carried({"hit": "practice-done", "controls": controls(checked=True)})
    canvas.say("type hello into the practice note")
    wrong = canvas.carried({"hit": "practice-note", "controls": controls(checked=True, value="hell")})
    assert wrong["ok"] is False
    assert "the note says 'hell', not 'hello'" in wrong["error"]
    right = canvas.carried({"hit": "practice-note", "controls": controls(checked=True, value="hello")})
    assert right["ok"] is True


def test_the_finish_button_is_what_ends_it() -> None:
    canvas = started()
    canvas.say("tick practice done")
    canvas.carried({"hit": "practice-done", "controls": controls(checked=True)})
    canvas.say("type hello into the practice note")
    canvas.carried({"hit": "practice-note", "controls": controls(checked=True, value="hello")})
    assert canvas.done is False
    canvas.say("press finish practice")
    last = canvas.carried({"hit": "practice-finish", "controls": controls(checked=True, value="hello", finished=True)})
    assert last["ok"] is True
    assert canvas.done is True
    assert canvas.state()["phase"] == "done"


def test_nothing_can_be_asked_for_after_it_is_finished() -> None:
    canvas = started()
    for sentence, hit, table in (
        ("tick practice done", "practice-done", controls(checked=True)),
        ("type hello into the practice note", "practice-note", controls(checked=True, value="hello")),
        ("press finish practice", "practice-finish", controls(checked=True, value="hello", finished=True)),
    ):
        assert canvas.say(sentence)["ok"] is True
        assert canvas.carried({"hit": hit, "controls": table})["ok"] is True
    assert canvas.say("tick practice done")["ok"] is False


# ------------------------------------------------------------------- the number


def test_the_record_is_written_when_the_practice_finishes(state_dir: Path) -> None:
    canvas = started()
    for sentence, hit, table in (
        ("tick practice done", "practice-done", controls(checked=True)),
        ("type hello into the practice note", "practice-note", controls(checked=True, value="hello")),
        ("press finish practice", "practice-finish", controls(checked=True, value="hello", finished=True)),
    ):
        canvas.say(sentence)
        canvas.carried({"hit": hit, "controls": table})
    written = json.loads((state_dir / "practice.json").read_text(encoding="utf-8"))
    assert written["done"] is True
    assert written["version"] == 1
    assert [task["task"] for task in written["tasks"]] == ["tick", "type", "finish"]
    assert written["seconds_install_to_first_task"] is not None
    assert written["needed"] == {"model": "none", "network": "none", "permissions": "none"}
    assert written["completed_at"] is not None


def test_the_install_anchor_is_the_installers_timestamp_when_there_is_one(state_dir: Path) -> None:
    installed = datetime.now().astimezone() - timedelta(seconds=90)
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "installed-at").write_text(installed.isoformat(timespec="seconds") + "\n", encoding="utf-8")
    record = practice.Practice().record()
    assert record["install_source"] == "installer"
    # The stamp the installer wrote, not the moment this object was made.
    assert datetime.fromisoformat(str(record["install_at"])) == installed.replace(microsecond=0)


def test_a_profile_with_no_installer_file_is_anchored_to_its_first_launch(state_dir: Path) -> None:
    first = practice.Practice()
    assert first.record()["install_source"] == "first-launch"
    marker = (state_dir / "first-seen").read_text(encoding="utf-8")
    later = practice.Practice()
    assert later.record()["install_source"] == "first-launch"
    # The marker is the first launch, not the latest one: rewriting it would make every
    # run look like the first and every measured time look like zero.
    assert (state_dir / "first-seen").read_text(encoding="utf-8") == marker


def test_the_number_is_measured_from_the_anchor_to_the_first_finished_task(state_dir: Path) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    installed = datetime.now().astimezone() - timedelta(seconds=120)
    (state_dir / "installed-at").write_text(installed.isoformat(timespec="seconds") + "\n", encoding="utf-8")
    canvas = started()
    canvas.say("tick practice done")
    canvas.carried({"hit": "practice-done", "controls": controls(checked=True)})
    measured = canvas.record()["seconds_install_to_first_task"]
    assert measured is not None
    # Anchored 120 s before now, and the first task just finished: a number near 120, not
    # near zero, which is what a record anchored to the launch would have said.
    assert 118 <= float(measured) <= 140


def test_a_retry_does_not_restart_the_clock() -> None:
    canvas = started()
    before = canvas.record()["started_at"]
    canvas.say("press the moon")
    canvas.reset()
    assert canvas.record()["started_at"] == before
    assert canvas.record()["misses"] == 0


def test_the_timeline_names_the_number_and_every_task() -> None:
    canvas = started()
    canvas.say("tick practice done")
    canvas.carried({"hit": "practice-done", "controls": controls(checked=True)})
    lines = list(practice.timeline(canvas.record()))
    assert any(line.startswith("install:") for line in lines)
    assert any("tick: press #2 landed on practice-done" in line for line in lines)
    assert any(line.startswith("install to first task:") for line in lines)
