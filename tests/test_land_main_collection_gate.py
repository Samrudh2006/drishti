"""The push gate refuses a tree that does not collect, proved on a real bad import.

On 20 December seven ci jobs went red on one line: `ImportError: cannot import name
'_consent_answer' from 'drishti.client.__main__'`. A commit had deleted that function by
design and left a test file importing it. pytest stops at collection, so nothing ran
anywhere and every job reported a failure of its own - seven reds that were one fault,
each of them looking like a product bug.

`land_main.py` now runs the collection before it pushes. These tests prove the gate on a
scratch module, so what is checked is the gate and not this repository's own health: a bad
import must make it refuse, and a good module must let it through. A gate that has only
ever been seen to pass is a claim.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.land_main import collection_error


def a_tree(root: Path, body: str) -> Path:
    """A minimal pytest tree with one test module, and no config to inherit."""
    (root / "tests").mkdir()
    (root / "tests" / "test_scratch.py").write_text(body, encoding="utf-8")
    return root


def test_a_bad_import_makes_the_gate_refuse(tmp_path: Path) -> None:
    """The exact shape that took seven jobs down: a name the module no longer has."""
    root = a_tree(tmp_path, "from nothing_at_all_here import a_name\n\n\ndef test_it() -> None:\n    assert a_name\n")
    why = collection_error(root)

    assert why, "the gate let a tree through that cannot collect"
    assert "does not collect" in why, why
    assert "ImportError" in why or "ModuleNotFoundError" in why, why
    assert "nothing_at_all_here" in why, why


def test_a_tree_that_collects_is_let_through(tmp_path: Path) -> None:
    """The other half, so the gate is not a refusal that always fires."""
    root = a_tree(tmp_path, "\n\ndef test_it() -> None:\n    assert True\n")
    assert collection_error(root) == ""


def test_no_interpreter_with_pytest_is_a_refusal_not_a_pass() -> None:
    """The first real push was refused with "No module named pytest" - the gate working.

    It refused because the check could not run, and that is the right answer, but it also
    means the gate must find an interpreter that can import pytest rather than assuming the
    one that runs land_main.py can. A push is never allowed to proceed unchecked.
    """
    why = collection_error(Path("."), python="")
    assert why, "a machine with no pytest was reported as a pass"
    assert "pytest" in why, why


def test_a_collection_check_that_cannot_run_is_a_refusal_not_a_pass() -> None:
    """No interpreter, no check: that is not a green."""
    import subprocess

    def missing(cmd: list[str], root: Path) -> subprocess.CompletedProcess[str]:
        raise OSError("no python here")

    why = collection_error(Path("."), run=missing)
    assert why, "a check that could not run was reported as a pass"
    assert "could not run" in why, why


def test_the_gate_is_asked_before_the_push() -> None:
    """Wired in, not merely defined: a gate nothing calls is a comment."""
    source = (Path(__file__).resolve().parents[1] / "scripts" / "land_main.py").read_text(encoding="utf-8")
    call = source.index("uncollected = collection_error(")
    push = source.index('subprocess.call(["git", "push"')
    assert call < push, "the collection check runs after the push, which is not a gate"
    assert "return 5" in source[call:push], "the gate does not refuse"


def test_a_collection_error_says_why_in_the_callers_words(tmp_path: Path) -> None:
    """The reason has to be readable by the person who has to fix it."""
    root = a_tree(tmp_path, "import definitely_not_installed_anywhere\n")
    why = collection_error(root)
    assert "every job would go red for one import" in why, why
    assert len(why.splitlines()) > 1, "the reason carried no line from pytest's own output"


@pytest.mark.parametrize("body", ["def test_it(:\n    pass\n", "import os\nraise SystemExit(3)\n"])
def test_other_ways_a_module_can_fail_to_collect_are_caught(tmp_path: Path, body: str) -> None:
    """A syntax error and a module that exits at import are both collection failures."""
    root = a_tree(tmp_path, body)
    assert collection_error(root), "a module that cannot be imported was collected anyway"
