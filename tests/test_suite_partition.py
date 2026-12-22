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


def test_no_chunk_is_empty_and_no_chunk_carries_the_suite() -> None:
    """Even, not exact.

    The deal used to be positional, so the sizes were within one of each other by
    construction. It is now a hash of each file's own path, which is what makes a shard
    the same files on every tree; sizes are statistically even instead. This bound is
    what catches a hash that degenerates - everything in one chunk, or a chunk left
    empty - without demanding the exact balance that stability costs.
    """
    files = split_suite.every_test_file()
    groups = split_suite.split(files, 6)
    sizes = [len(group) for group in groups]
    average = len(files) / 6
    assert all(size > 0 for size in sizes), sizes
    assert max(sizes) <= average * 1.25, f"chunks are lopsided: {sizes}"


def test_adding_a_test_file_moves_no_other_file() -> None:
    """The reason the deal is a hash at all.

    On 22 December the shard that died and the hammer's "shard 4" shared 13 files of 167,
    because one added file re-dealt every file after it in the sorted order. This fails if
    the deal goes back to position.
    """
    files = split_suite.every_test_file()
    before = {name: index for index, group in enumerate(split_suite.split(files, 6)) for name in group}
    after = {
        name: index
        for index, group in enumerate(split_suite.split([*files, "tests/test_arrived_today.py"], 6))
        for name in group
    }
    assert 0 <= after.pop("tests/test_arrived_today.py") < 6
    assert after == before, "adding one file moved files that were already in the tree"


def test_the_order_the_files_arrive_in_does_not_change_the_split() -> None:
    files = split_suite.every_test_file()
    assert split_suite.split(files, 6) == split_suite.split(list(reversed(files)), 6)


def test_a_shard_is_the_same_files_at_a_different_commit() -> None:
    """A file's shard depends on its name, not on what else is in the tree."""
    files = split_suite.every_test_file()
    one = files[0]
    groups = split_suite.split(files, 4)
    where = next(index for index, group in enumerate(groups) if one in group)
    assert split_suite.split([one], 4)[where] == [one], "the file's shard moved because other files were in the tree"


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
