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
