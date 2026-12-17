"""Two writers on one task store must not delete each other's tasks.

The store rewrites the whole file on every save, so two processes that each loaded it
once would each write their own view and the second save would silently drop the first
one's task. A lock file serialises the saves, and the save re-reads the file under it so
neither writer's work is lost. A lock left by a process that is gone must not block
every later save, which is the same loss only louder.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from drishti.engine import tasks as tasks_module
from drishti.engine.tasks import TaskStore


def test_two_stores_on_one_file_keep_both_tasks(tmp_path: Path) -> None:
    path = tmp_path / "tasks.json"
    a = TaskStore(path)
    b = TaskStore(path)  # both loaded the same, empty file
    a.add("turn the switch on", activate=True)
    b.add("then open notepad")
    a.save()
    b.save()

    titles = [t.title for t in TaskStore(path).list()]
    assert sorted(titles) == ["then open notepad", "turn the switch on"], (
        f"one writer's task was written away by the other: {titles!r}"
    )


def test_a_stale_lock_does_not_block_a_save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tasks_module, "LOCK_STALE_S", 0.05)
    path = tmp_path / "tasks.json"
    store = TaskStore(path)
    store.add("buy milk")

    lock = path.with_name(path.name + ".lock")
    lock.write_text("999999 1.0", encoding="utf-8")  # a pid that is long gone
    store.save()  # must not raise, must not wait out the bound

    assert not lock.exists(), "the stale lock was not cleared"
    assert [t.title for t in TaskStore(path).list()] == ["buy milk"]


def test_a_fresh_lock_blocks_a_second_writer_rather_than_corrupting_the_file(tmp_path: Path) -> None:
    path = tmp_path / "tasks.json"
    store = TaskStore(path)
    store.add("buy milk")
    store.save()
    before = path.read_text(encoding="utf-8")

    lock = path.with_name(path.name + ".lock")
    lock.write_text(f"1 {time.time():.3f}", encoding="utf-8")
    with pytest.raises(OSError):
        store.add("then open notepad")  # adding saves, so it needs the lock
    assert path.read_text(encoding="utf-8") == before, "a save that could not take the lock changed the file"
    lock.unlink()


def test_a_normal_save_leaves_no_lock_behind(tmp_path: Path) -> None:
    path = tmp_path / "tasks.json"
    store = TaskStore(path)
    store.add("buy milk")
    store.save()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["tasks.json"], list(tmp_path.iterdir())
    assert json.loads(path.read_text(encoding="utf-8"))["tasks"][0]["title"] == "buy milk"
