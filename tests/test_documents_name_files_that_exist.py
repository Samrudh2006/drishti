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


def missing(claims: set[str]) -> list[str]:
    return sorted(c for c in claims if not (ROOT / c).exists())


@pytest.mark.parametrize("document", documents(), ids=lambda p: p.name)
def test_a_document_names_only_paths_that_exist(document: Path) -> None:
    absent = missing(claimed_in(document.read_text(encoding="utf-8")))
    assert not absent, f"{document.relative_to(ROOT)} names paths this tree does not have: {absent}"


@pytest.mark.parametrize("workflow", workflows(), ids=lambda p: p.name)
def test_a_workflow_runs_only_files_that_exist(workflow: Path) -> None:
    absent = missing(claimed_in_workflow(workflow.read_text(encoding="utf-8")))
    assert not absent, f"{workflow.relative_to(ROOT)} runs files this tree does not have: {absent}"
