"""The desktop harness reports work to do, not only a verdict.

A red run used to be a number and a table of failures, which tells a person the product is
not good enough on Windows and nothing about what to change first. These are the two things
that turn it into a work list: a one-line headline a person can quote, and a ranked list
grouped by task family where the first entry is the fix that unblocks the most tasks.
"""

from __future__ import annotations

from typing import Any

from evals.desktop.run import headline, improvements, report_markdown


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "runs": len(rows),
        "passed": sum(1 for row in rows if row.get("passed")),
        "success_rate": "50%",
        "wilson_95": ["20%", "80%"],
        "median_seconds": 12.0,
        "machine": {"platform": "windows", "cores": 4, "screen": "1024x768", "commit": "abc1234"},
        "started_at": "t0",
        "finished_at": "t1",
        "by_style": {"plain": "50%"},
        "runs_by_style": {"plain": len(rows)},
        "passed_by_style": {"plain": sum(1 for row in rows if row.get("passed"))},
        "by_group": {},
        "rows": rows,
    }


FAILED_TYPE = {
    "task": "type a note",
    "group": "typing",
    "style": "plain",
    "passed": False,
    "detail": "the field did not hold the text. the box was read as empty",
    "check": [{"kind": "text", "path": "Notepad"}],
    "errors": [],
}
FAILED_TYPE_2 = {
    "task": "type twice",
    "group": "typing",
    "style": "plain",
    "passed": False,
    "detail": "the field did not hold the text. the second type went nowhere",
    "check": [],
    "errors": [{"message": "stale_target: the screen changed"}],
}
FAILED_WINDOW = {
    "task": "close it",
    "group": "windows",
    "style": "plain",
    "passed": False,
    "detail": "the window was still open",
    "check": [],
    "errors": [],
}
PASSED = {"task": "open it", "group": "windows", "style": "plain", "passed": True, "detail": "", "check": [], "errors": []}
SKIPPED = {"task": "skip me", "group": "windows", "style": "plain", "skipped": "needs the network"}


def test_the_headline_counts_what_ran_and_names_the_commonest_failure() -> None:
    line = headline(summary([FAILED_TYPE, FAILED_TYPE_2, FAILED_WINDOW, PASSED, SKIPPED]))
    assert line.startswith("1 of 4 instructions completed"), line
    assert "the field did not hold the text" in line, line
    assert "2 of 3" in line, line


def test_a_run_that_ran_nothing_says_so_rather_than_reporting_zero_percent() -> None:
    assert "no task ran" in headline(summary([SKIPPED]))


def test_the_improvement_list_is_ranked_by_how_many_tasks_a_fix_unblocks() -> None:
    work = improvements(summary([FAILED_WINDOW, FAILED_TYPE, FAILED_TYPE_2, PASSED]))
    assert [entry["family"] for entry in work] == ["typing", "windows"], work
    assert work[0]["count"] == 2, work[0]
    assert work[0]["tasks"] == ["type a note", "type twice"], work[0]


def test_each_entry_carries_what_the_check_read_and_what_would_change() -> None:
    work = improvements(summary([FAILED_TYPE_2]))
    entry = work[0]
    assert entry["check"].startswith("the field did not hold the text"), entry["check"]
    assert "stale_target" in entry["what_would_change"], entry["what_would_change"]


def test_a_skipped_task_is_neither_a_failure_nor_a_crash() -> None:
    """A skipped row has no verdict and no sentence; the report must say neither."""
    text = report_markdown(summary([SKIPPED, PASSED]))
    assert "no task ran" in text or "instructions completed" in text
    assert "skip me" not in text, "a skipped task is not a failure to fix"
