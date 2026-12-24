"""A probe that prints a finding must not fail the step that ran it.

`client_page_content_check.py` reports which of three candidates a browser page's
element table supports, and prints that as its verdict. The step in
`client-exe.yml` is deliberately not a gate on the product yet: it exists to put
the table in the log, and it should fail only when the probe could not run at
all.

Two things stopped that from being true, and both are pinned here.

The probe gave "here is my finding" and "there was no browser" the same exit
code, 1, so the step had nothing to distinguish. The probe now has three codes:
0 for the marker being in the table, 1 for a finding, 2 for could-not-run.

The step then threw only on a code other than 0 or 1 - but it never cleared the
exit code, and PowerShell finishes with the last native command's code. So a
finding's 1 ended the step as a failure regardless of the guard. That red sat on
every pull request from #40 on and read like a product fault.

These tests read the step's own script and the probe's own code, so neither can
go back without a test saying so.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "client-exe.yml"
STEP = "a real browser page's element table, and what is in it"


def the_step_script(name: str = STEP) -> list[str]:
    """The `run:` lines of a page-probe step, stripped, in order."""
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == f"- name: {name}"), None)
    assert start is not None, f"the workflow no longer has a step named {name!r}"
    script: list[str] = []
    running = False
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if stripped.startswith("- name: ") and len(line) - len(line.lstrip()) <= 8:
            break
        if stripped == "run: |":
            running = True
            continue
        if running:
            script.append(stripped)
    assert script, "the step has no run: block"
    return script


def statements(script: list[str]) -> list[str]:
    return [line for line in script if line and not line.startswith("#")]


def test_the_step_clears_the_probe_exit_code_before_it_ends() -> None:
    """The guard throws on a code it does not know; it cannot stop the shell inheriting 1."""
    script = statements(the_step_script())
    guard = next((i for i, line in enumerate(script) if line.startswith("if ($code -ne 0 -and $code -ne 1)")), None)
    assert guard is not None, f"the step no longer tolerates a finding: {script}"
    after = script[guard + 1 :]
    assert after == ["exit 0"], (
        "the step must end with `exit 0` after the guard: PowerShell exits with the probe's "
        f"own code, so a finding's 1 fails the step even when the guard allows it. Got: {after}"
    )


def test_the_step_records_the_code_before_it_decides() -> None:
    script = statements(the_step_script())
    assert "$code = $LASTEXITCODE" in script, script
    assert script.index("$code = $LASTEXITCODE") < next(
        i for i, line in enumerate(script) if line.startswith("if ($code")
    )


def load() -> ModuleType:
    path = ROOT / "scripts" / "ci" / "client_page_content_check.py"
    spec = importlib.util.spec_from_file_location("client_page_content_check", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_finding_and_a_probe_that_could_not_run_are_different_codes() -> None:
    probe = load()
    assert probe.OK == 0
    assert probe.FINDING == 1
    assert probe.COULD_NOT_RUN == 2


def test_a_table_that_supports_a_candidate_is_a_finding_not_a_pass() -> None:
    probe = load()
    assert probe.code_for("page content is in the table - 43 elements, the marker is there") == 0
    verdict = "candidate 2: the walk stops at its depth cap - 43 elements, document node present"
    assert probe.code_for(verdict) == 1


def test_a_probe_that_could_not_run_exits_with_its_own_code() -> None:
    probe = load()
    with pytest.raises(SystemExit) as exited:
        probe.could_not_run("no Chrome or Edge on this machine")
    assert exited.value.code == probe.COULD_NOT_RUN, "a could-not-run that exits 1 reads as a finding"
    assert probe.COULD_NOT_RUN != probe.FINDING


def test_no_could_not_run_path_raises_a_message_string() -> None:
    """`raise SystemExit("...")` exits 1, the code a finding uses."""
    source = (ROOT / "scripts" / "ci" / "client_page_content_check.py").read_text(encoding="utf-8")
    assert 'raise SystemExit("' not in source, "that form exits 1, which the step reads as a finding"
    assert source.count("could_not_run(") >= 4, "every could-not-run path goes through the one helper"


def test_the_probe_still_says_which_candidate_the_table_supports() -> None:
    """The instrument is not being made easier to pass: the classification is untouched."""
    probe = load()
    depth_cap = {
        "ok": True,
        "elements": [
            {"role": "window", "name": "Drishti Page Probe", "depth": 0},
            {"role": "document", "name": "", "depth": 7},
            {"role": "pane", "name": "", "depth": 8},
            {"role": "text", "name": "local or shared file", "depth": 8},
        ],
    }
    verdict, because = probe.classify(depth_cap)
    assert verdict.startswith("candidate 2"), verdict
    assert "43" not in because
    assert probe.classify({"ok": True, "elements": [{"role": "window", "name": "x", "depth": 0}]})[0].startswith(
        "candidate 3"
    )
    assert probe.classify({"ok": True, "elements": [{"role": "text", "name": probe.MARKER, "depth": 3}]})[0] == (
        "page content is in the table"
    )


TASK_STEP = "a task opens the page, and the product reads and presses its button"


def test_a_task_opens_the_page_and_the_product_reads_it() -> None:
    """The owed measurement runs in its own step, in the mode where the product opens."""
    script = statements(the_step_script(TASK_STEP))
    run = next((line for line in script if line.startswith("python -u scripts/ci/client_page_content_check.py")), "")
    assert "--how task" in run, f"the step does not run the task mode: {script}"
    guard = next((i for i, line in enumerate(script) if line.startswith("if ($code -ne 0 -and $code -ne 1)")), None)
    assert guard is not None, f"the step no longer tolerates a finding: {script}"
    assert "$code = $LASTEXITCODE" in script[:guard], script
    assert script[guard + 1 :] == ["exit 0"], script[guard + 1 :]


def test_the_task_mode_opens_with_the_product_and_does_not_force_accessibility() -> None:
    """A page the probe forces into the tree says nothing about the product's own open."""
    source = (ROOT / "scripts" / "ci" / "client_page_content_check.py").read_text(encoding="utf-8")
    assert "from drishti.actor import DesktopActor" in source, "the task mode must open through the product"
    assert 'f"open chrome {uri}"' in source, "the task mode must use the product's own open line"
    main = source[source.index("def main(") :]
    assert "--force-renderer-accessibility" in main, "the probe's own launch is the one place the flag belongs"
    task = source[source.index("def task_opened(") : source.index("def main(")]
    assert "--force-renderer-accessibility" not in task, "the task path must not force the tree into being"


def test_the_marker_is_looked_for_in_the_names_a_table_carries() -> None:
    probe = load()
    reply = {"elements": [{"role": "window", "name": "Drishti Page Probe"}, {"role": "text", "name": probe.MARKER}]}
    assert probe.names_of(reply) == ["Drishti Page Probe", probe.MARKER]
    assert probe.names_of({}) == []
