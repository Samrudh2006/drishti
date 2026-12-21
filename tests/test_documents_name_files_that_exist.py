"""Every path this tree names in a workflow, a script or a document exists in this tree.

Three separate files on 19 December claimed something that was not there, and each was found
by hand: `docs/llms.txt` said Windows-only after Linux shipped, `docs/PLATFORMS.md` named a
`linux-artifact` job that `.github/workflows/ci.yml` did not have, and
`.github/workflows/platform-desktop.yml` ran `tests/test_named_control_linux.py`, which was
not on this branch. Reading the files does not catch that; extracting the paths and asking
the filesystem does.

What counts as a claim: a backticked path in a document, and a path-shaped argument in a
workflow's `run:` block. Both are narrowed to the prefixes this repository owns, so a URL, a
home-directory path, a glob, a shell variable or a third-party command name is never a claim.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

OWNED = ("src/", "tests/", "scripts/", "packaging/", "docs/", "evals/", ".github/", "clients/")

# A claim must look like a file this repository could contain: an owned prefix, no shell
# metacharacter, no placeholder, and something after the last slash.
BACKTICKED = re.compile(r"`([^`\n]+)`")
NOT_A_PATH = re.compile(r"[$*?{}<>|~=@ ]")
TRAILING = ".,;:)"


def documents() -> list[Path]:
    found = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "SECURITY.md", ROOT / "WINDOWS.md"]
    found += sorted((ROOT / "docs").glob("*.md"))
    return [p for p in found if p.is_file()]


def workflows() -> list[Path]:
    return sorted((ROOT / ".github" / "workflows").glob("*.yml"))


def claimed_in(text: str) -> set[str]:
    """Path-shaped strings a document claims exist, as repository-relative paths."""
    claims: set[str] = set()
    for raw in BACKTICKED.findall(text):
        token = raw.strip().rstrip(TRAILING)
        if not token.startswith(OWNED):
            continue
        token = re.split(r"::|:[0-9]", token)[0]
        if NOT_A_PATH.search(token) or token.endswith("/"):
            continue
        claims.add(token)
    return claims


def claimed_in_workflow(text: str) -> set[str]:
    """Paths a workflow's commands name, taken from the tokens of every `run:` block."""
    claims: set[str] = set()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        for token in re.split(r"[\s\"'\\]+", stripped):
            token = token.strip().rstrip(TRAILING)
            if not token.startswith(OWNED):
                continue
            token = re.split(r"::|:[0-9]", token)[0]
            if NOT_A_PATH.search(token) or token.endswith("/"):
                continue
            claims.add(token)
    return claims


# Paths a document names as belonging to another project, or as already gone. Each is a true
# sentence that a filesystem check cannot tell from a false one, so each is written down here
# with its reason rather than excluded by a pattern that would also hide the real thing.
NOT_OURS = {
    "docs/favicon-snippet.html": "the brand bundle's own file, named as coming from it",
    "src/build2.py": "named as living in the brand project, not this tree",
    "src/vendored/cli.py": "named as deleted since the vendored client went",
    "src/vendored": "named in README.md, docs/ENGINE-MAP.md and docs/SCORECARD.md as a path that is gone",
    "packaging/Output": "the folder the Windows installer job writes the setup it builds into; it exists on a runner and never in the tree",
}


def missing(claims: set[str]) -> list[str]:
    return sorted(c for c in claims if c not in NOT_OURS and not (ROOT / c).exists())


@pytest.mark.parametrize("document", documents(), ids=lambda p: str(p.relative_to(ROOT)))
def test_a_document_names_only_paths_that_exist(document: Path) -> None:
    absent = missing(claimed_in(document.read_text(encoding="utf-8")))
    assert not absent, f"{document.relative_to(ROOT)} names paths this tree does not have: {absent}"


# Two workflows named files this tree does not have. They were xfailed on 19 December 2026
# so the finding stayed visible without turning the suite red: the macOS files were coming
# with the macOS series, and the workflow could not be edited without a token scope that
# could write `.github/workflows/`. The xfail came out on 20 December 2026, in the same
# commit as the `platform-desktop.yml` steps that named those files and the nightly script
# that had never existed - a decision, not an accident, and this paragraph is the record of
# it. A workflow that names a missing file fails once and loudly, while a guard that xfails
# it hides the finding for as long as it takes someone to read this file, and by then the
# suite is green over it. So: either the file lands or the step stays out, and if a step
# names a file that is not in the tree this test is red, and it is meant to be red.
@pytest.mark.parametrize("workflow", workflows(), ids=lambda p: str(p.relative_to(ROOT)))
def test_a_workflow_runs_only_files_that_exist(workflow: Path) -> None:
    absent = missing(claimed_in_workflow(workflow.read_text(encoding="utf-8")))
    # One line per missing file, each naming the workflow that runs it, because the reader
    # has to know what to build or what to delete without opening a second file.
    assert not absent, "\n".join(
        f"{workflow.relative_to(ROOT)} runs {path}, which is not in this tree" for path in absent
    )
