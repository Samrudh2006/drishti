"""The publish step, walked with a fake `gh` instead of trusted.

The step that hands the installer to a release failed twice on two different faults, and
both were invisible to reading. So this file runs the step's own body under PowerShell
with a stand-in `gh` first on PATH that records its argv, and asserts the argv a real `gh`
would have received. A flag that arrives as `-`, `-`, `g`, `e`, `n` fails here.

The first fault, 2026-12-20: `(Get-Item ...).VersionInfo.FileVersion` returns a
twenty-character fixed-width string, so the exe's `0.2.0` read back as `0.2.0` plus fifteen
spaces and the untrimmed comparison threw. That comparison now lives in
`scripts/ci/release_version.py` and is tested in `tests/test_release_version.py`.

The second fault, same step, the next run: `$notesArgs` was assigned from an `if` block,
which unrolls a one-element array to a plain string, and `@notesArgs` then splatted that
string character by character - `gh` received `-`, `-`, `g`, `e`, `n`, ... as asset paths
and died on the first one. The two-element branch would have splatted correctly, and the
notes path (`$version` instead of `$tag`) is what sent it down the one-element branch, so
one bug hid the other. Both are pinned here.

Only two things are substituted to run a Windows step on a POSIX box, and both are the
harness's, not the step's: the tag is passed literally instead of through
`${{ github.ref_name }}`, and the `VersionInfo` object is stood in for because Linux cannot
read a Windows version resource. Everything else, including the `if ($LASTEXITCODE ...)`
checks, is the workflow's own text.

The argv tests need `pwsh`; they skip where it is absent rather than pretending. The text
tests beside them run everywhere and catch the two shapes coming back.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "windows-installer.yml"
STEP_NAME = "name: publish the release the tag names"
SUBSTITUTIONS = {
    '$tag = "${{ github.ref_name }}"': '$tag = "v0.2.0"',
    "$info = (Get-Item $built.FullName).VersionInfo": (
        "$info = [pscustomobject]@{ FileVersion = \"0.2.0               \" }"
    ),
    "${{ github.repository }}": "Samrudh2006/drishti",
}

FAKE_GH = """#!/usr/bin/env bash
{
  printf 'ARGV-BEGIN\\n'
  for a in "$@"; do printf '%s\\n' "$a"; done
  printf 'ARGV-END\\n'
} >> "$FAKE_GH_LOG"
case "$1 $2" in
  "release view") exit "${FAKE_GH_VIEW_EXIT:-1}" ;;
  *) exit "${FAKE_GH_EXIT:-0}" ;;
esac
"""


def _step_text() -> str:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    start = workflow.index(STEP_NAME)
    return workflow[start:]


def test_the_notes_path_is_built_from_the_tag() -> None:
    """The tree names these files `v0.2.0.md`. Building the path from `$version` missed it."""
    step = _step_text()
    assert '$notes = "docs/release-notes/$tag.md"' in step
    assert "$version.md" not in step


def test_the_notes_argument_is_never_assigned_from_an_if_block() -> None:
    """That assignment is what unrolled the array into a string the splat ate character by character."""
    step = _step_text()
    assert "$notesArgs = if" not in step
    assert '$notesArgs = @("--generate-notes")' in step


def test_every_release_note_file_is_named_the_way_the_step_looks_for_it() -> None:
    """The step and the directory must agree on the convention, not just on one filename."""
    notes = sorted(path.name for path in (ROOT / "docs" / "release-notes").iterdir() if path.is_file())
    assert notes, "no release notes in the tree"
    for name in notes:
        assert name.startswith("v") and name.endswith(".md"), name


def _harness(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    start = workflow.index(STEP_NAME)
    body = workflow[start:]
    run_at = body.index("        run: |\n") + len("        run: |\n")
    lines = []
    for line in body[run_at:].splitlines():
        if line.strip() == "":
            lines.append("")
            continue
        if not line.startswith("          "):
            # A YAML block scalar ends at the first line indented less than its own
            # contents. This harness used to assert instead, which was true only while
            # the publish step was the last thing in the file; the chord check now runs
            # after it, and the assertion read that step's comment as a broken block.
            break
        lines.append(line[10:])
    script = "\n".join(lines).rstrip() + "\n"
    for old, new in SUBSTITUTIONS.items():
        assert old in script, f"the step changed shape, this harness needs updating: {old}"
        script = script.replace(old, new)

    work = tmp_path / "work"
    (work / "out").mkdir(parents=True)
    (work / "docs" / "release-notes").mkdir(parents=True)
    (work / "scripts" / "ci").mkdir(parents=True)
    (work / "publish.ps1").write_text(script, encoding="utf-8")
    shutil.copy(ROOT / "scripts" / "ci" / "release_version.py", work / "scripts" / "ci" / "release_version.py")
    (work / "out" / "Drishti-windows-x64-setup.exe").write_bytes(b"MZ" + b"\0" * 4096)
    (work / "docs" / "release-notes" / "v0.2.0.md").write_text("# Drishti 0.2.0\n", encoding="utf-8")

    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "gh"
    fake.write_text(FAKE_GH, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    env = dict(os.environ)
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    env["ASSET_NAME"] = "Drishti-windows-x64-setup.exe"
    env["FAKE_GH_LOG"] = str(tmp_path / "argv.log")
    env["DOTNET_SYSTEM_GLOBALIZATION_INVARIANT"] = "1"
    return work, env


def _argv(tmp_path: Path, view_exits: int) -> list[list[str]]:
    work, env = _harness(tmp_path)
    env["FAKE_GH_VIEW_EXIT"] = str(view_exits)
    completed = subprocess.run(
        ["pwsh", "-NoLogo", "-NonInteractive", "-File", str(work / "publish.ps1")],
        cwd=work, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, check=False,
    )
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    log = (tmp_path / "argv.log").read_text(encoding="utf-8").splitlines()
    blocks: list[list[str]] = []
    current: list[str] | None = None
    for line in log:
        if line == "ARGV-BEGIN":
            current = []
        elif line == "ARGV-END":
            assert current is not None
            blocks.append(current)
            current = None
        elif current is not None:
            current.append(line)
    assert blocks, "the step never called gh"
    return blocks


needs_pwsh = pytest.mark.skipif(
    shutil.which("pwsh") is None or os.name == "nt",
    reason="this harness needs pwsh and a POSIX shell for the fake gh",
)


@needs_pwsh
def test_a_new_release_is_created_with_the_notes_file_and_nothing_split(tmp_path: Path) -> None:
    blocks = _argv(tmp_path, view_exits=1)
    assert blocks[0] == ["release", "view", "v0.2.0"]
    assert blocks[1] == [
        "release",
        "create",
        "v0.2.0",
        "out/Drishti-0.2.0-setup.exe",
        "out/Drishti-0.2.0-setup.exe.sha256",
        "--verify-tag",
        "--title",
        "Drishti 0.2.0",
        "--notes-file",
        "docs/release-notes/v0.2.0.md",
    ]
    for block in blocks:
        assert "-" not in block, f"a flag arrived split into characters: {block}"


@needs_pwsh
def test_an_existing_release_is_uploaded_to_instead(tmp_path: Path) -> None:
    blocks = _argv(tmp_path, view_exits=0)
    assert blocks[0] == ["release", "view", "v0.2.0"]
    assert blocks[1] == [
        "release",
        "upload",
        "v0.2.0",
        "out/Drishti-0.2.0-setup.exe",
        "out/Drishti-0.2.0-setup.exe.sha256",
        "--clobber",
    ]
