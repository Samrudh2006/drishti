"""Dependabot opens alerts, not pull requests.

The repository's Contributors page has to show one name. A merged Dependabot pull
request puts dependabot[bot] in that graph as a contributor, so version updates are
off for every ecosystem this repository has, by `open-pull-requests-limit: 0`, which
is the switch GitHub documents for turning version updates off for a package manager.

Alerts do not need that switch and commit nothing: they come from the dependency
graph, which reads pyproject.toml and clients/Cargo.lock and needs no manifest added
for them. The two settings that decide whether the bot can commit at all are
repository settings and cannot be asserted from here; dependabot.yml says where they
are, and this test keeps the file from quietly becoming a pull-request generator
again.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / ".github" / "dependabot.yml"


def test_the_config_exists_so_the_decision_is_written_down() -> None:
    """Without the file, version updates are off by absence, which reads as an oversight."""
    assert CONFIG.is_file(), "dependabot.yml is missing, and the alerts-only decision lives in it"


def test_every_ecosystem_this_repository_has_is_named() -> None:
    lines = [line.strip() for line in CONFIG.read_text(encoding="utf-8").splitlines()]
    named = [line for line in lines if line.startswith("- package-ecosystem:")]
    assert named == [
        '- package-ecosystem: "pip"',
        '- package-ecosystem: "cargo"',
        '- package-ecosystem: "github-actions"',
    ], named


def test_no_ecosystem_can_open_a_pull_request() -> None:
    """Lines, not substrings: the comments name the setting, and prose is not configuration."""
    lines = [
        line.strip()
        for line in CONFIG.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    ]
    limits = [line for line in lines if line.startswith("open-pull-requests-limit:")]
    assert limits == ["open-pull-requests-limit: 0"] * 3, (
        "an ecosystem in dependabot.yml can open a pull request, and a merged one is a bot commit in Contributors: "
        f"{limits}"
    )
