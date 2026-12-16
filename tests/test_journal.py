"""The mistake journal: remember which route worked, and keep nothing personal."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from drishti.journal import (
    MAX_ENTRIES,
    MistakeJournal,
    command_shape,
    journal_path,
)
from drishti.repair import ROUTES, Outcome, Recover


@pytest.fixture()
def journal(tmp_path: Path) -> MistakeJournal:
    return MistakeJournal(path=tmp_path / "mistakes.json")


# -- the shape carries no content -------------------------------------------


@pytest.mark.parametrize(
    ("command", "forbidden"),
    [
        ("type 'hello there' into Notepad", "hello"),
        ("play kesariya on spotify", "kesariya"),
        ("circle the Save button", "save"),
        ("delete my account", "account"),
    ],
)
def test_the_shape_keeps_nothing_the_user_typed(command: str, forbidden: str) -> None:
    shape = command_shape(command)
    assert forbidden not in shape
    assert shape


def test_the_shape_keeps_the_verb_and_the_app() -> None:
    assert command_shape("play kesariya on spotify") == "play spotify <text>"
    assert command_shape("type 'hello' into Notepad") == "type <text> into notepad"


def test_a_filename_becomes_a_placeholder() -> None:
    assert "<file>" in command_shape("trim clip.mp4 from 0 to 5") or "clip" not in command_shape("trim clip.mp4 from 0 to 5")


def test_the_app_can_be_attached_separately() -> None:
    assert command_shape("click Save", app="Excel").endswith("@excel")


def test_an_empty_command_still_has_a_shape() -> None:
    assert command_shape("") == "<empty>"


# -- recording and asking ---------------------------------------------------


def test_a_recorded_outcome_is_read_back(journal: MistakeJournal) -> None:
    journal.record("click Save", failed_route="uia", worked_route="cdp", app="Chrome")
    reloaded = MistakeJournal(path=journal.path).load()
    assert len(reloaded.entries) == 1
    assert reloaded.entries[0].worked_route == "cdp"
    assert reloaded.entries[0].app == "Chrome"


def test_the_working_route_is_tried_first_next_time(journal: MistakeJournal) -> None:
    journal.record("click Save", failed_route="window", worked_route="cdp")
    order = journal.preferred("click Save")
    assert order[0] == "cdp"
    assert "window" in order, "a route that failed is not dropped, only moved later"
    assert order.index("window") > order.index("uia")


def test_an_unknown_command_gets_the_plain_ladder(journal: MistakeJournal) -> None:
    assert journal.preferred("open Chrome") == list(ROUTES)


def test_repeating_the_same_failure_counts_it(journal: MistakeJournal) -> None:
    journal.record("click Save", failed_route="uia", worked_route="keys")
    journal.record("click Save", failed_route="uia", worked_route="keys")
    assert len(journal.entries) == 1
    assert journal.entries[0].count == 2


def test_the_most_useful_route_wins_when_there_are_several(journal: MistakeJournal) -> None:
    journal.record("click Save", failed_route="uia", worked_route="keys")
    journal.record("click Save", failed_route="uia", worked_route="keys")
    journal.record("click Save", failed_route="window", worked_route="cdp")
    assert journal.preferred("click Save")[0] == "keys"


def test_forgetting_a_shape_removes_only_that_shape(journal: MistakeJournal) -> None:
    journal.record("click Save", failed_route="uia", worked_route="keys")
    journal.record("open Chrome", failed_route="uia", worked_route="cdp")
    assert journal.forget("click Save") == 1
    assert [entry.shape for entry in journal.entries] == [command_shape("open Chrome")]


# -- the store itself -------------------------------------------------------


def test_the_journal_is_capped_and_evicts_the_least_useful(journal: MistakeJournal) -> None:
    for index in range(MAX_ENTRIES + 5):
        journal.record("click Save", app=f"App{index}", failed_route="uia", worked_route="cdp",
                       now=f"t{index:04d}")
    assert len(journal.entries) == MAX_ENTRIES
    # The oldest, least seen entries went first.
    assert not any(entry.last_seen == "t0000" for entry in journal.entries)


def test_a_corrupt_journal_is_treated_as_empty_not_as_a_crash(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    assert MistakeJournal(path=path).load().entries == []


def test_a_journal_with_a_wrong_shape_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "odd.json"
    path.write_text(json.dumps({"entries": "nope"}), encoding="utf-8")
    assert MistakeJournal(path=path).load().entries == []


def test_the_file_is_written_atomically_and_reads_back(journal: MistakeJournal) -> None:
    journal.record("click Save", failed_route="uia", worked_route="keys")
    data = json.loads(journal.path.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["entries"][0]["worked_route"] == "keys"
    assert not list(journal.path.parent.glob(".mistakes-*")), "no temporary file is left behind"


def test_the_default_path_is_in_the_users_app_data_not_the_working_tree(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("DRISHTI_JOURNAL", raising=False)
    path = journal_path()
    assert path.name == "mistakes.json"
    assert "Drishti" in path.parts
    assert Path.cwd() not in path.parents
    monkeypatch.setenv("DRISHTI_JOURNAL", str(tmp_path / "x.json"))
    assert journal_path() == tmp_path / "x.json"


# -- wired into recovery ----------------------------------------------------


class Screen:
    """Fails on one route, works on another, and records the order it was asked."""

    def __init__(self, works_on: str) -> None:
        self.works_on = works_on
        self.calls: list[str] = []

    def execute(self, step: str, route: str) -> Outcome:
        self.calls.append(route)
        if route == self.works_on:
            return Outcome(True)
        return Outcome(False, "no such element")


def test_a_failure_then_a_success_is_written_to_the_journal(journal: MistakeJournal) -> None:
    screen = Screen("cdp")
    Recover(screen.execute, lambda step: True, journal=journal).run("click Save")
    assert len(journal.entries) == 1
    # The pair recorded is the last failure and the route that worked, because
    # that is the pair the next run needs.
    assert journal.entries[0].failed_route == "uia"
    assert journal.entries[0].worked_route == "cdp"


def test_the_second_run_of_the_same_command_takes_the_working_route_first(journal: MistakeJournal) -> None:
    """The point of the whole store: the same mistake is not made twice."""
    first = Screen("cdp")
    Recover(first.execute, lambda step: True, journal=journal).run("click Save")
    assert first.calls[0] == "window"

    second = Screen("cdp")
    result = Recover(second.execute, lambda step: True, journal=journal).run("click Save")
    assert second.calls[0] == "cdp", second.calls
    assert result.ok
    assert result.said == "click Save: done via the browser's protocol."


def test_a_step_that_never_works_is_not_journalled_as_a_success(journal: MistakeJournal) -> None:
    screen = Screen("nothing")
    result = Recover(screen.execute, lambda step: True, journal=journal).run("click Save")
    assert not result.ok
    assert journal.entries == []


def test_a_journal_that_cannot_be_written_does_not_fail_the_step(tmp_path: Path) -> None:
    unwritable = MistakeJournal(path=tmp_path / "nope" / "deep" / "x.json")

    def explode(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk is full")

    unwritable.save = explode  # type: ignore[method-assign]
    screen = Screen("cdp")
    result = Recover(screen.execute, lambda step: True, journal=unwritable).run("click Save")
    assert result.ok
