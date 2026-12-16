"""Editing a file that exists: once, reviewably, and undoably.

The tests here are about the refusals as much as the edit: a change that could
hit two places, a missing file, a binary file, and an undo that does not restore
the file are all failures of the tool, not of the user.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti import codetool


def project(tmp_path: Path, body: str = "def total(xs):\n    return sum(xs)\n") -> Path:
    path = tmp_path / "app.py"
    path.write_text(body, encoding="utf-8")
    return path


def test_rename_in_a_file_changes_it_and_shows_the_diff(tmp_path: Path) -> None:
    path = project(tmp_path)
    request = codetool.parse(f"rename total to count in {path}")
    assert request is not None
    edit = codetool.apply(request)
    assert "count" in path.read_text(encoding="utf-8")
    assert "def count(xs):" in path.read_text(encoding="utf-8")
    assert "-def total(xs):" in edit.diff
    assert "+def count(xs):" in edit.diff
    assert edit.changed == 1


def test_the_diff_matches_what_is_on_disk(tmp_path: Path) -> None:
    """The diff is of the file, not of what the tool meant to write."""
    path = project(tmp_path)
    request = codetool.parse(f'replace "return sum(xs)" with "return sum(xs) or 0" in {path}')
    assert request is not None
    edit = codetool.apply(request)
    on_disk = path.read_text(encoding="utf-8").splitlines()
    added = [line[1:] for line in edit.diff.splitlines() if line.startswith("+") and not line.startswith("+++")]
    removed = [line[1:] for line in edit.diff.splitlines() if line.startswith("-") and not line.startswith("---")]
    for line in added:
        assert line in on_disk, f"the diff claims a line the file does not have: {line!r}"
    for line in removed:
        assert line not in on_disk, f"the diff claims a removed line the file still has: {line!r}"


def test_the_file_as_it_was_is_kept_and_undo_restores_it(tmp_path: Path) -> None:
    path = project(tmp_path)
    before = path.read_text(encoding="utf-8")
    request = codetool.parse(f"rename total to count in {path}")
    assert request is not None
    edit = codetool.apply(request)
    assert edit.backup is not None and edit.backup.exists()
    assert edit.backup.read_text(encoding="utf-8") == before
    codetool.undo(edit)
    assert path.read_text(encoding="utf-8") == before


def test_two_matches_is_refused_rather_than_guessed(tmp_path: Path) -> None:
    path = project(tmp_path, "x = 1\nx = 2\n")
    request = codetool.parse(f"rename x to y in {path}")
    assert request is not None
    with pytest.raises(codetool.EditRefused) as caught:
        codetool.apply(request)
    assert "2 times" in str(caught.value)
    assert path.read_text(encoding="utf-8") == "x = 1\nx = 2\n"


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    request = codetool.parse(f"rename a to b in {tmp_path / 'nope.py'}")
    assert request is not None
    with pytest.raises(codetool.EditRefused):
        codetool.apply(request)


def test_a_binary_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "blob.bin"
    path.write_bytes(b"\x00\x01\x02rename")
    request = codetool.parse(f"rename a to b in {path}")
    assert request is not None
    with pytest.raises(codetool.EditRefused):
        codetool.apply(request)


def test_an_instruction_that_is_not_an_edit_is_left_to_the_screen() -> None:
    assert codetool.parse("open chrome https://example.com") is None
    assert codetool.parse("write a report about tea as a docx") is None


def test_several_changes_in_one_file_are_one_change(tmp_path: Path) -> None:
    path = project(tmp_path, "def total(xs):\n    return sum(xs)\n")
    first = codetool.EditRequest(path=path, old="def total(xs):", new="def total(values):")
    second = codetool.EditRequest(path=path, old="    return sum(xs)", new="    return sum(values)")
    edit = codetool.apply_many([first, second])
    on_disk = path.read_text(encoding="utf-8")
    assert on_disk == "def total(values):\n    return sum(values)\n"
    assert edit.changed == 2
    assert edit.diff.count("\n-") >= 2 and edit.diff.count("\n+") >= 2
    assert edit.backup is not None and edit.backup.read_text(encoding="utf-8") == "def total(xs):\n    return sum(xs)\n"


def test_a_second_change_that_cannot_apply_leaves_the_first_one_unmade(tmp_path: Path) -> None:
    """A half-applied set is worse than none: the first change is rolled back."""
    original = "def total(xs):\n    return sum(xs)\n"
    path = project(tmp_path, original)
    first = codetool.EditRequest(path=path, old="def total(xs):", new="def total(values):")
    second = codetool.EditRequest(path=path, old="    return max(xs)", new="    return max(values)")
    with pytest.raises(codetool.EditRefused):
        codetool.apply_many([first, second])
    assert path.read_text(encoding="utf-8") == original
    assert not (tmp_path / codetool.BACKUPS).exists(), "a refused set must not leave a backup behind"


def test_undo_of_several_changes_restores_the_whole_file(tmp_path: Path) -> None:
    original = "a = 1\nb = 2\n"
    path = project(tmp_path, original)
    edit = codetool.apply_many(
        [
            codetool.EditRequest(path=path, old="a = 1", new="a = 10"),
            codetool.EditRequest(path=path, old="b = 2", new="b = 20"),
        ]
    )
    assert path.read_text(encoding="utf-8") == "a = 10\nb = 20\n"
    codetool.undo(edit)
    assert path.read_text(encoding="utf-8") == original


def test_creating_a_file_refuses_to_replace_one_that_exists(tmp_path: Path) -> None:
    path = project(tmp_path, "keep me\n")
    with pytest.raises(codetool.EditRefused) as caught:
        codetool.create(path, "something else\n")
    assert path.name in str(caught.value)
    assert path.read_text(encoding="utf-8") == "keep me\n"


def test_a_new_file_is_written_and_its_diff_shows_the_added_lines(tmp_path: Path) -> None:
    path = tmp_path / "new.py"
    edit = codetool.create(path, "print('hello')\n")
    assert path.read_text(encoding="utf-8") == "print('hello')\n"
    assert "+print('hello')" in edit.diff
    assert edit.backup is None


def test_undo_of_a_created_file_removes_it(tmp_path: Path) -> None:
    path = tmp_path / "new.py"
    edit = codetool.create(path, "print('hello')\n")
    codetool.undo(edit)
    assert not path.exists()


def test_undo_of_a_created_file_that_changed_since_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "new.py"
    edit = codetool.create(path, "print('hello')\n")
    path.write_text("print('changed by someone else')\n", encoding="utf-8")
    with pytest.raises(codetool.EditRefused):
        codetool.undo(edit)
    assert path.exists()


def project_with_tests(tmp_path: Path, body: str) -> Path:
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\ntestpaths = ['tests']\n", encoding="utf-8")
    folder = tmp_path / "tests"
    folder.mkdir()
    (folder / "test_thing.py").write_text(body, encoding="utf-8")
    return tmp_path


def test_a_passing_project_reports_how_many_tests_ran(tmp_path: Path) -> None:
    root = project_with_tests(tmp_path, "def test_ok():\n    assert 1 + 1 == 2\n")
    result = codetool.verify(root)
    assert result.ok is True, result.summary
    assert result.executed == 1, result.summary
    assert result.exit_code == 0
    assert result.source == "pyproject.toml"


def test_a_failing_project_names_the_failing_test_and_is_not_a_pass(tmp_path: Path) -> None:
    root = project_with_tests(tmp_path, "def test_wrong():\n    assert 1 + 1 == 3\n")
    result = codetool.verify(root)
    assert result.ok is False
    assert result.executed == 1
    assert any("test_wrong" in name for name in result.failures), result.failures
    assert "exit 1" in result.summary


def test_a_project_with_no_declared_test_command_is_not_checked_and_says_so(tmp_path: Path) -> None:
    result = codetool.verify(tmp_path)
    assert result.ok is False
    assert result.executed is None
    assert "declares no test command" in result.summary
    assert result.command == []


def test_a_run_that_executed_no_tests_is_not_a_pass(tmp_path: Path) -> None:
    """ "The tests pass" must never be able to mean "no tests ran"."""
    root = project_with_tests(tmp_path, "def helper():\n    return 1\n")
    result = codetool.verify(root)
    assert result.ok is False
    assert result.executed in (0, None)


def test_the_command_is_discovered_from_the_project_never_invented(tmp_path: Path) -> None:
    (tmp_path / "Makefile").write_text("test:\n\tpython -m pytest -q\n", encoding="utf-8")
    found = codetool.declared_test_command(tmp_path)
    assert found is not None and found.argv == ["make", "test"] and found.source == "Makefile"
    (tmp_path / "Makefile").unlink()
    assert codetool.declared_test_command(tmp_path) is None


def test_a_file_with_windows_line_endings_is_edited_without_changing_them(tmp_path: Path) -> None:
    """The edit is of the bytes, so a CRLF file stays a CRLF file.

    On Windows this is where the nine failures came from: the file was read as
    bytes and written back through text mode, which turns the `\\n` of every
    `\\r\\n` into another `\\r\\n`. The read-back then had blank lines the file never
    had, so the diff claimed removals that were still on disk and the backup was
    not the bytes the diff was computed from. This asserts the bytes on both
    sides, which is the only assertion that fails on the machine where it broke.
    """
    path = tmp_path / "app.py"
    original = b"def total(xs):\r\n    return sum(xs)\r\n"
    path.write_bytes(original)
    request = codetool.EditRequest(path=path, old="def total(xs):", new="def count(xs):")
    edit = codetool.apply(request)
    assert path.read_bytes() == b"def count(xs):\r\n    return sum(xs)\r\n"
    assert edit.backup is not None and edit.backup.read_bytes() == original
    # Nothing the diff calls removed is still there, and nothing it calls added
    # is missing - read the way the file really is, without newline translation.
    on_disk = path.read_bytes().decode("utf-8").splitlines()
    removed = [line[1:] for line in edit.diff.splitlines() if line.startswith("-") and not line.startswith("---")]
    added = [line[1:] for line in edit.diff.splitlines() if line.startswith("+") and not line.startswith("+++")]
    for line in removed:
        assert line not in on_disk, f"the diff claims a removed line the file still has: {line!r}"
    for line in added:
        assert line in on_disk, f"the diff claims a line the file does not have: {line!r}"
    codetool.undo(edit)
    assert path.read_bytes() == original


def test_a_two_line_search_finds_text_in_a_file_with_windows_line_endings(tmp_path: Path) -> None:
    """The instruction says \\n; the file holds \\r\\n. The text is still on disk.

    Four edit-tool failures on Windows were this: the search compared the
    instruction's line endings against the file's, found nothing, and reported text
    that the disk plainly had as missing. Linux was green because Linux files are
    \\n, which is why it took a runner to see it.
    """
    path = tmp_path / "app.py"
    path.write_bytes(b"def total(xs):\r\n    return sum(xs)\r\n")
    request = codetool.EditRequest(path=path, old="def total(xs):\n    return sum(xs):", new="x")
    with pytest.raises(codetool.EditRefused):
        codetool.apply(request)  # the new text is not the old one: still refused
    request = codetool.EditRequest(
        path=path, old="def total(xs):\n    return sum(xs)", new="def total(xs):\n    return sum(xs) or 0"
    )
    edit = codetool.apply(request)
    assert path.read_bytes() == b"def total(xs):\r\n    return sum(xs) or 0\r\n"
    assert "\r\n" in edit.diff


def test_an_answer_written_with_newlines_is_found_in_a_file_with_windows_ones(tmp_path: Path) -> None:
    """The model writes \\n; the file holds \\r\\n. Its old block is still on disk.

    This is the check that runs before the edit is made: proposals() compares the
    answer's old block against the file, and it used a raw substring. On Windows the
    block ends with \\n and the file with \\r\\n, so every model-written edit was
    refused for text the disk plainly had - and the failure read exactly like the
    edit tool not finding a file it had just read.
    """
    path = tmp_path / "app.py"
    path.write_bytes(b"def total(xs):\r\n    return sum(xs)\r\n")
    content = codetool.read(path)
    reply = "```old\n    return sum(xs)\n```\n```new\n    return sum(xs) if xs else 0\n```\n"
    proposed = codetool.proposals(reply, content)
    assert [item.old for item in proposed] == ["    return sum(xs)\n"]
    edit = codetool.apply_many([codetool.EditRequest(path=path, old=item.old, new=item.new) for item in proposed])
    assert path.read_bytes() == b"def total(xs):\r\n    return sum(xs) if xs else 0\r\n", path.read_bytes()
    assert "\r\n" in edit.diff


def test_an_answer_naming_text_that_is_not_there_is_still_refused(tmp_path: Path) -> None:
    """The line-ending fix must not turn a wrong block into a match."""
    path = tmp_path / "app.py"
    path.write_bytes(b"def total(xs):\r\n    return sum(xs)\r\n")
    content = codetool.read(path)
    absent = "```old\n    return max(xs)\n```\n```new\n    return 0\n```\n"
    with pytest.raises(codetool.EditRefused, match="is not in the file"):
        codetool.proposals(absent, content)
    twice = "```old\n    return sum(xs)\n```\n```new\n    return 0\n```\n"
    doubled = tmp_path / "twice.py"
    doubled.write_bytes(b"    return sum(xs)\r\n    return sum(xs)\r\n")
    with pytest.raises(codetool.EditRefused, match="appears 2 times"):
        codetool.proposals(twice, codetool.read(doubled))
