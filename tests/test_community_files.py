"""The community files exist, and what they say is true of this tree.

A CONTRIBUTING.md that names a command nobody runs, or a SECURITY.md that cites a
file which has moved, is worse than no file at all: it is a document a reader
trusts and acts on. Each claim below is checked against the thing that makes it
true, so a document that drifts fails a test instead of quietly misleading
somebody.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

COMMUNITY = (
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "SECURITY.md",
    ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/ISSUE_TEMPLATE/bug_report.yml",
    ".github/ISSUE_TEMPLATE/feature_request.yml",
    ".github/ISSUE_TEMPLATE/config.yml",
)

# What GitHub's community profile counts, so the score and the tree agree.
REQUIRED_BY_GITHUB = (
    "README.md",
    "LICENSE",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "SECURITY.md",
    ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/ISSUE_TEMPLATE",
)


def text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def test_every_community_file_exists_and_says_something() -> None:
    for name in COMMUNITY:
        path = ROOT / name
        assert path.is_file(), f"{name} is missing, and GitHub's community profile counts it"
        assert len(path.read_text(encoding="utf-8").strip()) > 200, f"{name} is a stub"


def test_the_profile_github_scores_is_complete() -> None:
    for name in REQUIRED_BY_GITHUB:
        assert (ROOT / name).exists(), f"the community profile is incomplete without {name}"


def test_the_gate_commands_in_contributing_are_the_ones_ci_runs() -> None:
    """A command in the document that CI does not run is an instruction to waste a day."""
    contributing = text("CONTRIBUTING.md")
    ci = text(".github/workflows/ci.yml")
    pairs = (
        ("ruff", "ruff check src/drishti tests"),
        ("mypy", "mypy --strict src/drishti"),
        ("the suite", "pytest -q -rs"),
        ("the windows tests", "pytest -q -m windows -v -rs"),
    )
    for what, command in pairs:
        assert command in contributing, f"CONTRIBUTING.md no longer names {what}: {command}"
        assert command in ci, f"CONTRIBUTING.md tells a reader to run {command}, which ci.yml does not run"
    # The coverage floor is written differently in each place, so the number is what
    # has to match: a floor raised in CI and left at the old value in the document is
    # a contributor failing a gate they were told they had passed.
    floor = re.search(r"cov-fail-under=(\d+)", ci)
    assert floor, "ci.yml no longer has a coverage floor"
    assert f"cov-fail-under={floor.group(1)}" in contributing, (
        f"ci.yml fails below {floor.group(1)} percent coverage and CONTRIBUTING.md says otherwise"
    )


def test_the_extras_contributing_tells_a_reader_to_install_exist() -> None:
    project = tomllib.loads(text("pyproject.toml"))
    extras = project["project"]["optional-dependencies"]
    named = set(re.findall(r'pip install -e "\.\[([a-z,\s]+)\]"', text("CONTRIBUTING.md")))
    assert named, "CONTRIBUTING.md no longer shows an install command"
    for group in named:
        for extra in (part.strip() for part in group.split(",")):
            assert extra in extras, f"CONTRIBUTING.md says to install [{extra}], which pyproject.toml does not define"


def test_every_file_security_md_cites_is_in_the_tree() -> None:
    """The fail-closed rules are only worth writing down if the code they name is there."""
    cited = set(re.findall(r"`((?:src|clients)/[\w./-]+\.(?:py|rs))`", text("SECURITY.md")))
    assert len(cited) >= 4, f"SECURITY.md cites almost nothing: {sorted(cited)}"
    for relative in sorted(cited):
        assert (ROOT / relative).is_file(), f"SECURITY.md cites {relative}, which is not in the tree"


def test_the_fail_closed_claims_are_the_ones_the_gate_makes() -> None:
    """SECURITY.md describes the gate; the gate's own docstring is what it describes."""
    gate = text("src/drishti/engine/safety.py")
    security = text("SECURITY.md")
    for claim, source in (
        ("No score, no confirmation, no user override", gate),
        ("asks rather than reading as", gate),
        ("fails closed", gate),
    ):
        assert claim in source, f"the gate no longer says {claim!r}, so SECURITY.md is describing an older gate"
    for claim in ("Hard deny", "Always ask", "name floor", "NaN"):
        assert claim in security, f"SECURITY.md dropped {claim!r}, which the gate still does"


def test_the_control_channel_claims_match_the_server() -> None:
    server = text("src/drishti/server/__init__.py")
    security = text("SECURITY.md")
    for claim in ("127.0.0.1", "token", "control-<port>.json"):
        assert claim in server, f"the control channel no longer mentions {claim!r}"
    for claim in ("127.0.0.1", "token", "control-<port>.json", "constant time"):
        assert claim in security, f"SECURITY.md dropped {claim!r}"


def test_the_issue_forms_have_the_fields_github_requires() -> None:
    """GitHub rejects a form without these, silently, and the issue page loses the form."""
    for name in (".github/ISSUE_TEMPLATE/bug_report.yml", ".github/ISSUE_TEMPLATE/feature_request.yml"):
        form = text(name)
        for key in ("name:", "description:", "body:"):
            assert re.search(rf"^{key}", form, re.MULTILINE), f"{name} has no top-level {key}"
        assert "type: textarea" in form, f"{name} asks nothing that needs an answer"
        assert "validations:" in form, f"{name} requires no field"
        ids = re.findall(r"^\s+id: ([\w-]+)$", form, re.MULTILINE)
        assert len(ids) == len(set(ids)), f"{name} has a duplicate id: {ids}"
        assert "required: true" in form, f"{name} can be submitted empty"


def test_the_templates_do_not_ask_for_a_secret() -> None:
    """An issue form that invites a key into a public issue is a leak with a form on it."""
    for name in (".github/ISSUE_TEMPLATE/bug_report.yml", ".github/PULL_REQUEST_TEMPLATE.md"):
        body = text(name).lower()
        assert "key" in body and ("remove" in body or "redact" in body or "no secrets" in body), (
            f"{name} does not tell the reporter to keep keys out"
        )


def test_the_conduct_and_security_files_are_reachable_from_contributing() -> None:
    contributing = text("CONTRIBUTING.md")
    for name in ("SECURITY.md", "CODE_OF_CONDUCT.md"):
        assert name in contributing, f"CONTRIBUTING.md never points at {name}"


def test_the_review_rules_the_repository_works_by_are_written_down() -> None:
    """The four rules this repository actually works by, in the file a contributor reads."""
    contributing = text("CONTRIBUTING.md")
    for rule, why in (
        ("authored and committed by the maintainer", "the Contributors page must show one name"),
        ("Co-authored-by", "no tool or agent is credited"),
        ("patch files", "changes arrive as patches and land one at a time"),
        ("the full suite runs", "the suite runs between patches, not after all of them"),
    ):
        assert rule in contributing, f"CONTRIBUTING.md no longer states {rule!r} ({why})"
