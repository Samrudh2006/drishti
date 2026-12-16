"""Recording a session: what gets written down is an element, not a point."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from drishti.record import Recording, RecordError, Step, replay
from drishti.recorder import Recorder, record_events, selector_for
from drishti.structure.elements import Element, Rect


def dom_button() -> Element:
    return Element("#go", "button", "Go", Rect(10, 10, 40, 20))


def dom_field() -> Element:
    return Element("#q", "edit", "Search", Rect(10, 40, 200, 24))


def uia_button() -> Element:
    return Element("btn-save", "button", "Save", Rect(0, 0, 10, 10))


def test_a_click_on_a_dom_element_is_recorded_as_a_selector() -> None:
    rec = Recorder("open a page", resolve=lambda x, y: dom_button())
    step = rec.click(20, 20)
    assert step.kind == "click"
    assert step.selector.dom == "#go"
    assert step.selector.stable


def test_a_click_on_a_native_element_is_recorded_as_role_and_name() -> None:
    rec = Recorder("save a file", resolve=lambda x, y: uia_button())
    step = rec.click(5, 5)
    assert step.selector.uia == "role=button name=Save"


def test_a_click_on_nothing_is_recorded_as_a_point_and_flagged() -> None:
    rec = Recorder("click the canvas", resolve=lambda x, y: None)
    step = rec.click(300, 400)
    assert step.selector.point == (300, 400)
    assert step.selector.stable is False
    assert "point" in step.note
    assert rec.notes  # the fragility is reported, not hidden


def test_typing_after_clicking_a_field_becomes_one_step() -> None:
    rec = Recorder("search", resolve=lambda x, y: dom_field())
    rec.click(20, 50)
    step = rec.type_text("hyderabad weather")
    assert len(rec.recording.steps) == 1
    assert step.kind == "type" and step.value == "hyderabad weather"
    assert step.selector.dom == "#q"


def test_typing_with_nothing_clicked_is_refused() -> None:
    rec = Recorder("search")
    with pytest.raises(RecordError, match="nowhere to type"):
        rec.type_text("hello")


def test_typing_after_a_click_that_cannot_take_text_is_its_own_step() -> None:
    rec = Recorder("search", resolve=lambda x, y: dom_button())
    rec.click(20, 20)
    step = rec.type_text("hello")
    assert len(rec.recording.steps) == 2
    assert step.kind == "type" and step.selector.dom == "#go"


def test_keys_wait_and_open_are_recorded() -> None:
    rec = Recorder("keys")
    rec.open("https://example.com")
    rec.wait(250)
    rec.key("ctrl+s")
    kinds = [step.kind for step in rec.recording.steps]
    assert kinds == ["open", "wait", "key"]
    assert rec.recording.steps[1].value == "250"


def test_an_empty_recording_is_refused() -> None:
    with pytest.raises(RecordError, match="nothing was recorded"):
        Recorder("empty").finish()


def test_saving_writes_replay_json_into_a_skill_folder(tmp_path: Path) -> None:
    rec = Recorder("search the weather", when=("weather",), resolve=lambda x, y: dom_field())
    rec.click(20, 50)
    rec.type_text("hyderabad weather")
    path = rec.save(tmp_path / "skill")
    assert path.name == "replay.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["name"] == "search the weather"
    assert payload["when"] == ["weather"]
    assert payload["steps"][0]["kind"] == "type"
    assert payload["steps"][0]["selector"]["dom"] == "#q"


def test_a_saved_recording_loads_back_the_same(tmp_path: Path) -> None:
    rec = Recorder("x", resolve=lambda x, y: dom_button())
    rec.click(20, 20)
    rec.save(tmp_path / "skill")
    loaded = Recording.load(tmp_path / "skill")
    assert loaded is not None
    assert [step.selector.dom for step in loaded.steps] == ["#go"]


def test_a_recording_that_uses_points_says_so(tmp_path: Path) -> None:
    rec = Recorder("x", resolve=lambda x, y: None)
    rec.click(1, 2)
    assert rec.finish().uses_points is True


def test_events_are_recorded_in_the_order_they_happened() -> None:
    rec = record_events(
        [
            {"kind": "open", "url": "https://example.com"},
            {"kind": "click", "x": 20, "y": 50},
            {"kind": "type", "text": "chennai"},
            {"kind": "key", "keys": "enter"},
        ],
        name="search",
        resolve=lambda x, y: dom_field(),
    )
    kinds = [step.kind for step in rec.recording.steps]
    assert kinds == ["open", "type", "key"]
    assert rec.recording.steps[1].value == "chennai"


def test_an_unknown_event_is_refused() -> None:
    with pytest.raises(RecordError, match="unknown event"):
        record_events([{"kind": "teleport"}], name="x")


def test_a_recorded_session_replays_in_order(tmp_path: Path) -> None:
    rec = Recorder("search", resolve=lambda x, y: dom_field())
    rec.open("https://example.com")
    rec.click(20, 50)
    rec.type_text("chennai")
    path = rec.save(tmp_path / "skill")
    loaded = Recording.load(path.parent)
    assert loaded is not None

    done: list[Step] = []
    result = replay(loaded, resolve=lambda selector, value: True, execute=lambda step, value: done.append(step))
    assert result.ok is True
    assert [step.kind for step in done] == ["open", "type"]


def test_a_selector_is_chosen_by_durability() -> None:
    assert selector_for(dom_button()).dom == "#go"
    assert selector_for(uia_button()).uia == "role=button name=Save"
    assert selector_for(None, (5, 6)).point == (5, 6)
    assert selector_for(Element("", "button", "", None)).point is None


def test_an_unstable_recording_can_still_be_saved_and_read(tmp_path: Path) -> None:
    rec = Recorder("canvas", resolve=lambda x, y: None)
    rec.click(10, 10)
    rec.key("escape")
    path = rec.save(tmp_path / "s")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["steps"][0]["selector"]["point"] == [10, 10]
    assert payload["steps"][0]["note"]


def test_the_cli_turns_an_event_log_into_a_skill_recording(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from drishti.cli import main

    tree = {
        "elements": [
            {"eid": "#q", "role": "edit", "name": "Search", "rect": [100, 40, 300, 30]},
            {"eid": "#go", "role": "button", "name": "Go", "rect": [420, 40, 40, 30]},
        ]
    }
    events = [
        {"kind": "click", "x": 150, "y": 55},
        {"kind": "type", "text": "chennai weather"},
        {"kind": "key", "keys": "enter"},
    ]
    tree_path = tmp_path / "tree.json"
    events_path = tmp_path / "events.json"
    tree_path.write_text(json.dumps(tree), encoding="utf-8")
    events_path.write_text(json.dumps(events), encoding="utf-8")
    folder = tmp_path / "skill"

    assert main(["record", "--events", str(events_path), "--tree", str(tree_path), "--folder", str(folder), "--name", "search", "--when", "weather"]) == 0
    payload = json.loads((folder / "replay.json").read_text(encoding="utf-8"))
    assert payload["steps"][0]["selector"]["dom"] == "#q"
    assert payload["steps"][0]["kind"] == "type"  # the click merged into the typing
    assert payload["steps"][0]["value"] == "chennai weather"
    assert payload["steps"][1]["kind"] == "key"
    assert "2 step" in capsys.readouterr().out


def test_the_cli_records_a_point_when_it_has_no_tree(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from drishti.cli import main

    events_path = tmp_path / "events.json"
    events_path.write_text(json.dumps([{"kind": "click", "x": 5, "y": 6}]), encoding="utf-8")
    folder = tmp_path / "skill"
    assert main(["record", "--events", str(events_path), "--folder", str(folder)]) == 0
    payload = json.loads((folder / "replay.json").read_text(encoding="utf-8"))
    assert payload["steps"][0]["selector"]["point"] == [5, 6]
    assert "note:" in capsys.readouterr().out


def test_the_cli_asks_for_what_it_needs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from drishti.cli import main

    assert main(["record"]) == 2
    assert "--events" in capsys.readouterr().out
