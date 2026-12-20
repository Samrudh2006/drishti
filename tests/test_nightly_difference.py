"""The nightly's difference report says what it measured, and says when it measured nothing.

The script exists so that two runs of the same sha are compared test by test and the
difference lands in the step summary. The failure it must not have is the one it was
written to replace: a step that prints nothing and reads green, because "no difference"
and "no measurement" looked the same. Every test here is about that distinction, and
about the list saying how much of itself it cut.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load() -> ModuleType:
    path = ROOT / "scripts" / "ci" / "nightly_difference.py"
    spec = importlib.util.spec_from_file_location("nightly_difference", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ci = load()


def junit(cases: list[tuple[str, str, str]]) -> str:
    """A junit file from (classname, name, outcome) triples."""
    body = []
    for classname, name, outcome in cases:
        child = {"passed": "", "failed": "<failure/>", "skipped": "<skipped/>"}[outcome]
        body.append(f'<testcase classname="{classname}" name="{name}">{child}</testcase>')
    return f'<?xml version="1.0"?><testsuites><testsuite>{"".join(body)}</testsuite></testsuites>'


def write(tmp_path: Path, name: str, cases: list[tuple[str, str, str]]) -> Path:
    path = tmp_path / name
    path.write_text(junit(cases), encoding="utf-8")
    return path


def run(tmp_path: Path, first: list[tuple[str, str, str]], second: list[tuple[str, str, str]],
        capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    one = write(tmp_path, "run1.xml", first)
    two = write(tmp_path, "run2.xml", second)
    code = ci.main([str(one), str(two)])
    return code, capsys.readouterr().out


def test_a_test_that_did_something_else_is_one_row_with_both_outcomes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The flake this exists to find: same test, same sha, different outcome."""
    code, out = run(
        tmp_path,
        [("tests.test_a", "test_one", "passed"), ("tests.test_a", "test_two", "failed")],
        [("tests.test_a", "test_one", "failed"), ("tests.test_a", "test_two", "failed")],
        capsys,
    )
    assert code == 0
    assert "1 test did something different in the second run" in out
    assert "| `tests.test_a::test_one` | passed | failed |" in out
    assert "test_two" not in out, "a test that did the same thing twice is not a row"


def test_two_runs_that_agree_say_so_with_the_number_they_compared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A quiet night is a sentence with a count in it, not an empty table."""
    code, out = run(
        tmp_path,
        [("tests.test_a", "test_one", "passed"), ("tests.test_a", "test_two", "skipped")],
        [("tests.test_a", "test_one", "passed"), ("tests.test_a", "test_two", "skipped")],
        capsys,
    )
    assert code == 0
    assert "### Nothing changed" in out
    assert "All 2 tests ran in both runs and each did the same thing both times" in out
    assert "measured zero" in out
    assert "| test |" not in out, "no table when there is nothing to put in it"


def test_a_test_that_ran_in_one_run_and_not_the_other_is_a_row(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A test that disappeared is a finding, not a difference in totals."""
    code, out = run(
        tmp_path,
        [("tests.test_a", "test_one", "passed"), ("tests.test_a", "gone", "passed")],
        [("tests.test_a", "test_one", "passed")],
        capsys,
    )
    assert code == 0
    assert "1 test ran in the first run and not the second" in out
    assert "| `tests.test_a::gone` | passed | did not run |" in out


def test_a_missing_file_is_an_error_with_the_path_in_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The run that never wrote its junit file did not have a quiet night."""
    present = write(tmp_path, "run2.xml", [("tests.test_a", "test_one", "passed")])
    code = ci.main([str(tmp_path / "run1.xml"), str(present)])
    captured = capsys.readouterr()
    assert code == 1
    assert "run1.xml is not there" in captured.err
    assert captured.out == "", "an error must not print a summary that reads like a result"


def test_a_file_with_no_test_cases_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Zero tests is not zero differences."""
    empty = tmp_path / "run1.xml"
    empty.write_text('<?xml version="1.0"?><testsuites><testsuite/></testsuites>', encoding="utf-8")
    present = write(tmp_path, "run2.xml", [("tests.test_a", "test_one", "passed")])
    code = ci.main([str(empty), str(present)])
    captured = capsys.readouterr()
    assert code == 1
    assert "holds no test cases" in captured.err
    assert captured.out == ""


def test_xml_it_cannot_read_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A truncated file means the run died mid-write, and that is not a measurement."""
    broken = tmp_path / "run1.xml"
    broken.write_text('<?xml version="1.0"?><testsuites><testsuite><testcase', encoding="utf-8")
    present = write(tmp_path, "run2.xml", [("tests.test_a", "test_one", "passed")])
    code = ci.main([str(broken), str(present)])
    captured = capsys.readouterr()
    assert code == 1
    assert "not XML this can read" in captured.err
    assert captured.out == ""


def test_a_long_list_says_how_many_it_cut_and_where_the_rest_is(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A table that stops at a hundred rows must not look like a complete list."""
    first = [("tests.test_a", f"test_{index}", "passed") for index in range(150)]
    second = [("tests.test_a", f"test_{index}", "failed") for index in range(150)]
    code, out = run(tmp_path, first, second, capsys)
    assert code == 0
    assert "150 tests did something different" in out
    assert out.count("| `tests.test_a::test_") == ci.TABLE_LIMIT
    assert "And 50 more" in out
    assert "nightly-junit" in out, "the reader has to be told where the whole list is kept"
