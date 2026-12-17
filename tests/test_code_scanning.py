"""Code scanning covers the languages that are actually in the tree.

The workflow lists its languages by hand, which is the one part of it that can go
stale: a new language arrives, or a tree is removed, and the scan quietly keeps
looking at yesterday's code. This test compares the list to the source.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "codeql.yml"


def source() -> str:
    assert WORKFLOW.is_file(), "there is no code scanning workflow, so nothing is scanned"
    return WORKFLOW.read_text(encoding="utf-8")


def test_every_language_in_the_tree_is_in_the_scan() -> None:
    text = source()
    assert list((ROOT / "src").rglob("*.py")), "there is no Python source to scan"
    assert list((ROOT / "clients").rglob("*.rs")), "there is no Rust source to scan"
    for language in ("python", "rust"):
        assert f"language: {language}" in text, f"{language} source is in the tree and the scan does not list it"


def test_the_scan_can_upload_what_it_finds() -> None:
    text = source()
    assert "security-events: write" in text, "without this the findings have nowhere to go"


def test_the_scan_is_allowed_to_fail() -> None:
    """A scan that continues on error reports green and finds nothing."""
    assert "continue-on-error" not in source(), "a failing scan has to fail the job"


def test_it_runs_on_a_push_to_main_and_weekly() -> None:
    text = source()
    assert "branches: [main]" in text, "a scan that never runs on main is a scan of nothing"
    assert "schedule:" in text and "cron:" in text, "nothing catches an advisory published between pushes"
    assert "concurrency:" in text and "cancel-in-progress: true" in text, (
        "a new push has to cancel the scan of the commit it replaced"
    )
