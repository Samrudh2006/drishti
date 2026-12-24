"""A red in windows-312 must cost a read, not a rebuilt head.

On 24 December that job went red three times with nothing in its log: the process printed
`lost sys.stderr` and exited 1, so pytest's summary never printed and the job uploaded no
artifact. The only trace was three `F`s in the progress line.

Two things are held here: the job writes a JUnit report and prints it, and the printer
names a failure from a report the way pytest writes one.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
JOB = "  windows-312:"


def job_lines() -> list[str]:
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.rstrip() == JOB)
    block: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("  ") and not line.startswith("   ") and line.strip():
            break
        block.append(line)
    assert block, "the windows-312 job has no body"
    return block


def load() -> ModuleType:
    path = ROOT / "scripts" / "ci" / "name_junit_failures.py"
    spec = importlib.util.spec_from_file_location("name_junit_failures", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_job_writes_a_report_it_can_print() -> None:
    body = "\n".join(job_lines())
    assert "--junitxml=windows-312.xml" in body, body
    assert "scripts/ci/name_junit_failures.py" in body, body
    assert "actions/upload-artifact" in body, body


def test_the_reporting_steps_cannot_turn_a_non_gate_into_a_gate() -> None:
    body = job_lines()
    for index, line in enumerate(body):
        if "name_junit_failures.py" in line or "upload-artifact" in line:
            above = "\n".join(body[max(0, index - 3) : index])
            assert "if: always()" in above, f"the step at {index} does not run on a red"
    assert "continue-on-error: true" in "\n".join(body)


def test_a_failure_is_named_with_the_sentence_that_identifies_it(tmp_path: Path) -> None:
    report = tmp_path / "windows-312.xml"
    report.write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="3" failures="2" errors="1">
  <testcase classname="tests.test_background_windows" name="test_a_click_lands">
    <failure message="AssertionError: not enough values to unpack">long traceback here</failure>
  </testcase>
  <testcase classname="tests.test_httpbody" name="test_a_body">
    <failure message="TimeoutError: timed out">body</failure>
  </testcase>
  <testcase classname="tests.test_client_setup" name="test_a_thread">
    <error message="ValueError: I/O operation on closed file">body</error>
  </testcase>
  <testcase classname="tests.test_ok" name="test_green"/>
</testsuite></testsuites>""",
        encoding="utf-8",
    )
    probe = load()
    lines = probe.named(report)
    assert len(lines) == 3, lines
    assert (
        lines[0]
        == "FAILED tests.test_background_windows::test_a_click_lands [failure]: AssertionError: not enough values to unpack"
    )
    assert lines[2].startswith("FAILED tests.test_client_setup::test_a_thread [error]: ValueError")
    assert probe.main(["--xml", str(report)]) == 0


def test_a_report_that_was_never_written_says_so(tmp_path: Path) -> None:
    probe = load()
    assert probe.main(["--xml", str(tmp_path / "nothing.xml")]) == 1
