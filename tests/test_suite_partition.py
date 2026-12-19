"""The local gate's chunks are a partition of the suite, not a sample of it.

On 19 December the five hand-written chunks covered 412 of 482 test files, so seventy
files - tests/test_land_main.py among them - were in no chunk at all. That is how a
stale test file stayed red in ci while every local run was green. The split is now a
function of the tree, and these tests are what stop it drifting back into a sample.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "ci"))

import split_suite  # noqa: E402


def test_every_test_file_is_in_exactly_one_chunk() -> None:
    files = split_suite.every_test_file()
    groups = split_suite.split(files, 6)
    covered = [name for group in groups for name in group]
    assert sorted(covered) == files
    assert len(covered) == len(set(covered)), "a file is in two chunks"
    assert files, "no test files found, so this proves nothing"


def test_no_chunk_is_empty_and_the_sizes_are_close() -> None:
    files = split_suite.every_test_file()
    groups = split_suite.split(files, 6)
    sizes = [len(group) for group in groups]
    assert all(size > 0 for size in sizes), sizes
    assert max(sizes) - min(sizes) <= 1, f"chunks are lopsided: {sizes}"


def test_a_new_test_file_lands_in_the_partition_without_being_listed_anywhere() -> None:
    files = split_suite.every_test_file() + ["tests/test_this_file_does_not_exist_yet.py"]
    groups = split_suite.split(files, 6)
    covered = [name for group in groups for name in group]
    assert "tests/test_this_file_does_not_exist_yet.py" in covered


def test_asking_for_no_chunks_is_refused() -> None:
    try:
        split_suite.split(["tests/test_a.py"], 0)
    except ValueError:
        return
    raise AssertionError("zero chunks was accepted")
