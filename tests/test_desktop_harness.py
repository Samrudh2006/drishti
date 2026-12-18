"""The desktop harness has to be a measurement before it can produce a number.

Three things are pinned here, and each of them is a way a benchmark stops measuring
anything while still printing a table:

* the book is what it claims - forty tasks, each with three ways of saying it, each with
  a sentence saying what it measures, and no two sharing an id;
* every check a task names has a checker, and every filesystem checker can fail as well
  as pass. A checker that cannot fail grades its own replay;
* nothing in the deciding path is a model. The checkers read the disk, the window list,
  the accessibility tree and the clipboard, and they import nothing that talks to a
  provider.

The desktop checkers cannot be proved here: a window list needs Windows. `run.py
--selfcheck-windows` is where those are proved, and `RESULTS.md` says that a run is not
publishable until it has been.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evals.desktop import check as checker  # noqa: E402
from evals.desktop import run as runner  # noqa: E402

import pytest

HERE = Path(__file__).resolve().parents[1] / "evals" / "desktop"
BOOK = json.loads((HERE / "tasks.json").read_text(encoding="utf-8"))
TASKS = BOOK["tasks"]


def specs(task: dict) -> list[dict]:
    return runner.specs_of(task)


def test_the_book_is_forty_tasks_with_unique_ids():
    assert len(TASKS) == 40
    assert len({task["id"] for task in TASKS}) == 40


def test_every_task_says_three_things_and_says_what_it_measures():
    for task in TASKS:
        for style in ("english", "tenglish", "telugu"):
            assert str(task["instruction"].get(style, "")).strip(), f"{task['id']} has no {style} instruction"
        assert len(str(task.get("measure", "")).strip()) > 20, f"{task['id']} does not say what it measures"
        assert task["group"] in {"file", "app", "type", "browser", "guard", "compound"}
        assert task["route"] in {"instant", "planned", "mixed"}


def test_the_three_styles_are_actually_three_styles():
    """A style that repeats the English is not a style, and would flatter the Telugu row."""
    for task in TASKS:
        said = task["instruction"]
        assert said["tenglish"] != said["english"], f"{task['id']} says the same thing in tenglish"
        if said["telugu"] != said["english"]:
            assert re.search(r"[\u0c00-\u0c7f]", said["telugu"]), f"{task['id']}'s telugu has no Telugu in it"


def test_every_named_check_has_a_checker():
    named = {str(spec["kind"]) for task in TASKS for spec in specs(task)}
    assert named, "no task names a check"
    missing = named - set(checker.CHECKS)
    assert not missing, f"tasks name checkers that do not exist: {sorted(missing)}"


def test_a_checker_that_cannot_fail_is_not_a_measurement(tmp_path):
    """Both directions, for every filesystem checker in the book."""
    roots = {"out": str(tmp_path / "out"), "work": str(tmp_path / "work"), "desktop": str(tmp_path / "desktop")}
    proved = 0
    for task in TASKS:
        for spec in specs(task):
            kind = str(spec["kind"])
            if kind in checker.DESKTOP_ONLY:
                continue
            assert kind in checker.BUILDABLE, f"{kind} is in the book but has no builder, so it is unproved"
            for wanted in (False, True):
                for folder in (tmp_path / "out", tmp_path / "work", tmp_path / "desktop"):
                    if folder.is_dir():
                        shutil.rmtree(folder)
                    folder.mkdir(parents=True, exist_ok=True)
                checker.build(spec, wanted, roots)
                passed, detail = checker.check(spec, roots)
                if wanted:
                    assert passed, f"{task['id']} {kind} did not pass on the state it wants: {detail}"
                else:
                    assert not passed, f"{task['id']} {kind} passed on the state it forbids: {detail}"
            proved += 1
    assert proved >= 12, f"only {proved} filesystem checks were proved"


def test_a_task_that_writes_two_files_fails_the_one_file_it_asked_for(tmp_path):
    """The glob rule: exactly one file, or the detail says how many there were."""
    roots = {"out": str(tmp_path), "work": str(tmp_path), "desktop": str(tmp_path)}
    (tmp_path / "one.md").write_text("tea harvest", encoding="utf-8")
    passed, detail = checker.check({"kind": "file_text_contains", "path": "${out}/*.md", "any": ["tea"]}, roots)
    assert passed, detail
    (tmp_path / "two.md").write_text("tea harvest", encoding="utf-8")
    passed, detail = checker.check({"kind": "file_text_contains", "path": "${out}/*.md", "any": ["tea"]}, roots)
    assert not passed
    assert "2 files match" in detail


def test_text_equality_ignores_line_endings_and_nothing_else(tmp_path):
    roots = {"out": str(tmp_path), "work": str(tmp_path), "desktop": str(tmp_path)}
    (tmp_path / "draft.py").write_bytes(b"count = 1\r\nprint(count)\r\n")
    spec = {"kind": "file_text_equals", "path": "${out}/draft.py", "equals": "count = 1\nprint(count)"}
    passed, detail = checker.check(spec, roots)
    assert passed, detail
    (tmp_path / "draft.py").write_text("count = 2\nprint(count)\n", encoding="utf-8")
    passed, _ = checker.check(spec, roots)
    assert not passed


def test_a_broken_archive_is_a_failure_with_a_sentence(tmp_path):
    roots = {"out": str(tmp_path), "work": str(tmp_path), "desktop": str(tmp_path)}
    (tmp_path / "report.docx").write_text("not a zip", encoding="utf-8")
    spec = {"kind": "zip_text_contains", "path": "${out}/*.docx", "entries": ["word/document.xml"], "any": ["tea"]}
    passed, detail = checker.check(spec, roots)
    assert not passed
    assert "not an archive" in detail


def test_the_deciding_path_has_no_model_in_it():
    """The checkers read state. A provider import here would make the number an opinion."""
    source = (HERE / "check.py").read_text(encoding="utf-8")
    for provider in ("openai", "anthropic", "gemini", "openrouter", "ollama"):
        assert provider not in source.lower(), f"check.py mentions {provider}"
    imported = re.findall(r"^(?:import|from)\s+([\w.]+)", source, re.MULTILINE)
    outside = {name for name in imported if not name.startswith(("_", "drishti"))}
    allowed = {
        "csv", "json", "os", "shutil", "subprocess", "sys", "zipfile", "pathlib",
        "typing", "re", "ctypes",
    }
    assert outside <= allowed, f"check.py imports something outside the standard library: {sorted(outside - allowed)}"


def test_the_summary_carries_the_machine_the_date_and_the_failures():
    """A table without its machine is a number nobody can check."""
    rows = [
        {"task": "a01-notepad", "group": "app", "style": "english", "passed": True, "seconds": 3.0, "detail": ""},
        {"task": "t01-type", "group": "type", "style": "telugu", "passed": False, "seconds": 9.0,
         "detail": "the field holds 'release note', wanted 'release notes'"},
    ]
    summary = {
        "runs": 2, "passed": 1, "success_rate": 0.5, "wilson_95": [0.09, 0.91], "median_seconds": 9.0,
        "machine": {"platform": "Windows-11", "cores": 4, "screen": "1024x768", "commit": "abc1234"},
        "started_at": "2026-12-19T00:00:00", "finished_at": "2026-12-19T00:10:00",
        "by_style": {"english": 1.0, "telugu": 0.0}, "runs_by_style": {"english": 1, "telugu": 1},
        "passed_by_style": {"english": 1, "telugu": 0},
        "by_group": {"app": {"passed": 1, "runs": 1}, "type": {"passed": 0, "runs": 1}},
        "rows": rows,
    }
    table = runner.report_markdown(summary)
    assert "Windows-11" in table
    assert "abc1234" in table
    assert "the field holds 'release note'" in table
    assert "| telugu | 0 | 1 | 0.0 |" in table


@pytest.mark.parametrize("task", [task["id"] for task in TASKS])
def test_each_task_alone_validates(task):
    """One task at a time, so a broken entry names itself instead of the book."""
    chosen = [entry for entry in TASKS if entry["id"] == task]
    assert len(chosen) == 1
    for spec in specs(chosen[0]):
        assert isinstance(spec.get("kind"), str)
