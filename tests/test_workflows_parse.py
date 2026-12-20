"""Every workflow file is read as YAML, not as text.

The reason this exists is a push on 20 December 2026: a commit carried a stash
conflict into .github/workflows/windows-session.yml, GitHub could not compile the
file, and every run of it after that failed at startup with no jobs and a
zero-second duration. That is what an ordinary red looks like in a list of runs, so
seven pushes went out with the lane that answers the Windows questions not running
at all. tests/test_workflows.py checks these files as text, by design, and could not
see it.

So this file parses them. tests/yaml_subset.py is a dependency-free parser for the
block-style YAML they are written in; anything outside that subset raises with the
line number rather than passing unread.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.yaml_subset import YamlError, parse

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
MARKERS = ("<<<<<<<", "=======", ">>>>>>>")


def test_there_are_workflows_to_check() -> None:
    assert len(WORKFLOWS) >= 15


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_no_workflow_carries_a_conflict_marker(path: Path) -> None:
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        assert not line.startswith(MARKERS), f"{path.name}:{number}: a merge conflict marker is in this file"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_workflow_parses_and_has_the_keys_github_needs(path: Path) -> None:
    try:
        document = parse(path.read_text(encoding="utf-8"))
    except YamlError as error:
        pytest.fail(f"{path.name} does not parse as YAML: {error}")

    assert isinstance(document, dict), f"{path.name}: the top level is not a mapping"
    for key in ("name", "on", "jobs"):
        assert key in document, f"{path.name}: no `{key}:` at the top level"
    assert isinstance(document["jobs"], dict) and document["jobs"], f"{path.name}: `jobs:` is empty"
    for name, job in document["jobs"].items():
        assert isinstance(job, dict), f"{path.name}: job `{name}` is not a mapping"
        assert "runs-on" in job or "uses" in job, f"{path.name}: job `{name}` has neither runs-on nor uses"


def test_the_parser_rejects_the_file_that_broke_the_lane() -> None:
    broken = (
        "name: windows-session\n"
        "on:\n"
        "  push:\n"
        "    branches: [main]\n"
        "jobs:\n"
        "  icon-entry:\n"
        "    runs-on: windows-latest\n"
        "    steps:\n"
        "      - name: press\n"
        "        run: |\n"
        "          python check.py\n"
        "<<<<<<< Updated upstream\n"
        "          exit 0\n"
        "=======\n"
        "          throw 'no'\n"
        ">>>>>>> Stashed changes\n"
    )
    with pytest.raises(YamlError) as raised:
        parse(broken)
    assert "conflict marker" in str(raised.value)


def test_the_parser_rejects_a_line_that_cannot_be_read() -> None:
    with pytest.raises(YamlError):
        parse("name: one\njobs:\n  a:\n    runs-on: x\n   steps: []\n")
