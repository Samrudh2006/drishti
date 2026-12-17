"""The exit code says whether the run finished, not whether a session was made.

A brain that dies mid-session leaves a session behind. The entry point used to
answer `0 if report.session else 1`, so a dead window and a finished run were the
same number - the shape of failure nobody sees. These tests pin the rule and, more
importantly, pin every way out of the pump loop: a path added later without
deciding its exit code fails here instead of shipping as a success.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from drishti.client.app import CLEAN_ENDINGS, UNCLEAN_ENDINGS, ClientReport

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src" / "drishti" / "client" / "app.py"
ENTRY = ROOT / "src" / "drishti" / "client" / "__main__.py"


@pytest.mark.parametrize("ending", CLEAN_ENDINGS)
def test_an_ending_that_was_the_plan_exits_zero(ending: str) -> None:
    report = ClientReport(url="ws://127.0.0.1:1/v1/session", session={"brain": "ours"}, closed=ending)
    assert report.ended_cleanly is True
    assert report.stopped_early is False


@pytest.mark.parametrize(
    "ending",
    [
        "closed: ConnectionClosedError: no close frame received or sent",
        "the brain closed the session",
        "time (a command was still in flight)",
        "",  # no ending recorded at all
    ],
)
def test_an_ending_that_was_not_the_plan_does_not(ending: str) -> None:
    report = ClientReport(url="ws://127.0.0.1:1/v1/session", session={"brain": "ours"}, closed=ending)
    assert report.ended_cleanly is False


def test_a_session_that_existed_is_not_an_exit_code() -> None:
    """The old rule in one line: a session, a dead brain, and a success."""
    report = ClientReport(url="ws://127.0.0.1:1/v1/session", session={"brain": "ours"})
    report.closed = "the brain closed the session"
    assert report.session, "the session was made, which is what used to decide the exit code"
    assert report.ended_cleanly is False
    assert report.stopped_early is True


def _endings_assigned_in_app() -> set[str]:
    """Every ending the client can record, read out of the source itself."""
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        targets = node.targets
        if not any(
            isinstance(t, ast.Attribute) and t.attr == "closed" and isinstance(t.value, ast.Attribute)
            for t in targets
        ):
            continue
        value = node.value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            found.add(value.value)
        elif isinstance(value, ast.JoinedStr):
            # f"closed: {type(exc).__name__}: {exc}" - the category is its prefix.
            head = value.values[0] if value.values else None
            if isinstance(head, ast.Constant) and isinstance(head.value, str):
                found.add(head.value.split(":")[0])
    return found


def test_every_way_out_of_the_pump_has_a_decided_exit_code() -> None:
    assigned = _endings_assigned_in_app()
    assert assigned, "the reader found no endings at all, so it is not reading what it thinks"
    decided = set(CLEAN_ENDINGS) | set(UNCLEAN_ENDINGS)
    undecided = {ending for ending in assigned if ending not in decided}
    assert not undecided, (
        "these endings are recorded by the client and nothing says whether they are a finished "
        f"run: {sorted(undecided)} - add each to CLEAN_ENDINGS or UNCLEAN_ENDINGS in app.py"
    )


def test_the_entry_point_takes_its_exit_code_from_the_report() -> None:
    source = ENTRY.read_text(encoding="utf-8")
    assert "report.exit_code" in source, (
        "the entry point has stopped taking its exit code from the report, so it is deciding "
        "for itself again"
    )
    assert "0 if report.session else 1" not in source, (
        "the old rule is back: a session that existed is being counted as a finished run"
    )


@pytest.mark.parametrize(
    "ending, errors, refused, expected",
    [
        ("done", [], [], 0),
        ("time", [], [], 0),
        ("done", ["one model call timed out"], [], 1),
        ("done", [], [{"ok": False, "line": "open x"}], 1),
        ("the brain closed the session", [], [], 1),
        ("", [], [], 1),
    ],
)
def test_one_rule_for_every_surface(ending: str, errors: list[str], refused: list[dict], expected: int) -> None:
    """The packaged client, the CLI's report and its --json all ask this."""
    report = ClientReport(
        url="ws://127.0.0.1:1/v1/session",
        session={"brain": "ours"},
        errors=errors,
        commands=refused,
        closed=ending,
    )
    assert report.exit_code == expected
