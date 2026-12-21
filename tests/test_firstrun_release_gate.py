"""tools/firstrun/run_firstrun.ps1 Check 4 must be a hard release gate."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "firstrun" / "run_firstrun.ps1"
WORKFLOW = ROOT / ".github" / "workflows" / "windows-installer.yml"


def test_firstrun_script_fails_exit_when_check4_fails() -> None:
    assert SCRIPT.exists(), f"missing {SCRIPT}"
    text = SCRIPT.read_text(encoding="utf-8")
    assert "if (-not $ReadsWindow) { exit 1 }" in text, (
        "run_firstrun.ps1 does not exit non-zero when Check 4 ($ReadsWindow) fails"
    )


def test_release_workflow_gates_on_firstrun_check4() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    marker = "tools/firstrun/run_firstrun.ps1"
    assert marker in text, f"{WORKFLOW.name} does not invoke {marker}"
    idx = text.index(marker)
    block = text[max(0, idx - 300) : idx + 200]
    assert "continue-on-error: true" not in block, (
        "the firstrun Check 4 gate must not have continue-on-error: true"
    )
    upload_idx = text.index("name: keep the installer and its hash")
    assert idx < upload_idx, "the firstrun Check 4 gate must run before uploading the release installer"


def test_only_the_checks_a_runner_can_satisfy_decide_the_gate() -> None:
    """Checks 6 and 8 are recorded; 1, 2, 3, 4, 5, 7, 9 and 10 decide the run.

    The split is the point: a hosted runner has no Explorer window with the title the
    helper asks for, and a fresh install has no model until a person downloads one, so
    neither can be a statement about the build. Everything else can and must be.
    """
    text = SCRIPT.read_text(encoding="utf-8")
    check6 = next(line for line in text.splitlines() if "CheckNumber 6" in line)
    assert "-Recorded" in check6, "check 6 must be recorded, not gating"
    assert 'Add-CheckResult 8 "real task end to end" $status8 "exit=$exit8 wall=${secs8}s" $ev8 -Recorded' in text, (
        "check 8 must be recorded, not gating"
    )
    assert 'Add-CheckResult 10 "uninstall is clean" "FAIL" $why $ev10' in text
    assert 'Add-CheckResult 10 "uninstall is clean" "FAIL" $why $ev10 -Recorded' not in text, (
        "check 10 must decide the run"
    )
    assert "WHICH VERDICTS DECIDE THE EXIT CODE" in text, "the run output must say which verdicts matter"
    assert "$gatingFails.Count -gt 0" in text, "a gating failure must fail the run"
