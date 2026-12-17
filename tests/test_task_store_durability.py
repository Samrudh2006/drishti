"""What a save has to survive, and what a bad file must not cost.

The store writes the person's tasks, notes and history to one JSON file. It used to
write straight over that file, and to read a file it could not parse as an empty
store, so one interrupted write or one bad byte ended with the empty store written
over the only copy.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti.engine.tasks import TaskStore


def test_a_save_that_dies_mid_write_keeps_the_last_good_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The bytes reach the disk and then the write fails: the old file must stand."""
    path = tmp_path / "tasks.json"
    store = TaskStore(path)
    store.add("buy milk")
    store.save()

    real = Path.write_text

    def dying(self: Path, data: str, *args: object, **kwargs: object) -> int:
        real(self, str(data)[:10])  # half the bytes land, then the disk is full
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_text", dying)
    with pytest.raises(OSError):
        store.save()
    monkeypatch.undo()

    again = TaskStore(path)
    assert [t.title for t in again.tasks] == ["buy milk"], (
        "an interrupted save destroyed the last good file: the store came back "
        f"empty (load_error={again.load_error!r})"
    )


def test_an_unreadable_task_file_is_kept_aside_not_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "tasks.json"
    half = '{"tasks": [{"id": 1, "title": "buy mi'
    path.write_text(half, encoding="utf-8")

    store = TaskStore(path)
    kept = path.with_name(path.name + ".corrupt")
    assert kept.exists(), f"the unreadable bytes were dropped (load_error={store.load_error!r})"
    assert kept.read_text(encoding="utf-8") == half
    assert "kept as tasks.json.corrupt" in store.load_error, store.load_error

    # A later save starts a new file and leaves the kept one alone.
    store.add("something new")
    store.save()
    assert kept.read_text(encoding="utf-8") == half
    assert TaskStore(path).tasks[0].title == "something new"


def test_a_task_file_with_one_bad_row_does_not_crash_the_store(tmp_path: Path) -> None:
    """A hand-edited row must not stop the app from starting."""
    path = tmp_path / "tasks.json"
    path.write_text('{"tasks": [{"id": "not a number", "title": "x", "status": "active"}]}', encoding="utf-8")

    store = TaskStore(path)
    assert store.tasks == []
    assert "could not be used" in store.load_error, store.load_error
    assert path.with_name(path.name + ".corrupt").exists()


def test_a_normal_save_leaves_no_temp_file_behind(tmp_path: Path) -> None:
    """The other half: the swap must not litter the data folder."""
    path = tmp_path / "tasks.json"
    store = TaskStore(path)
    store.add("buy milk")
    store.save()
    store.save()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["tasks.json"], list(tmp_path.iterdir())
    assert TaskStore(path).tasks[0].title == "buy milk"
