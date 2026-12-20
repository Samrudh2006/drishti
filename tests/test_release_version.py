"""The publish step's version check, held in both directions.

The check exists to refuse an exe whose version is not the tag's. It was refusing the
right number too, because Windows returns `FileVersion` as a twenty-character field and
the step compared it with no trim. The fix trims, so the thing this file has to prove is
that trimming did not turn the check into a formality: the padded string is accepted and
a genuinely different version is still refused.

`PADDED_0_2_0` is not invented for the test. It is the exact value the 0.2.0 installer's
version resource returned on the runner, copied out of run 50586319513's log: `0.2.0`
followed by fifteen spaces, twenty characters in all.

The last test is the one that keeps the workflow honest: it reads the step's own text and
requires that the step calls this module instead of carrying a second comparison that can
drift from it.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci" / "release_version.py"
WORKFLOW = ROOT / ".github" / "workflows" / "windows-installer.yml"

PADDED_0_2_0 = "0.2.0" + " " * 15


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release_version_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release_version = _module()


def test_the_padded_string_is_the_one_windows_returned() -> None:
    """If this width is wrong the rest of the file is testing a string nobody sees."""
    assert len(PADDED_0_2_0) == 20
    assert PADDED_0_2_0.strip() == "0.2.0"


def test_the_padded_version_is_accepted() -> None:
    assert release_version.same_version(PADDED_0_2_0, "v0.2.0") is True
    # A stray space on the tag side would be a typo, and it is not a different version.
    assert release_version.same_version(PADDED_0_2_0, " v0.2.0 ") is True


def test_a_different_version_is_still_refused() -> None:
    """The half that proves the trim is a fix and not a removal of the check."""
    assert release_version.same_version("0.2.1", "v0.2.0") is False
    assert release_version.same_version("0.1.9", "v0.2.0") is False
    assert release_version.same_version("0.2.0.0", "v0.2.0") is False
    assert release_version.same_version("", "v0.2.0") is False
    assert release_version.same_version("0.2.0", "v0.2.1") is False


def test_the_message_names_the_value_it_compared() -> None:
    """The old message interpolated the tag, so padding read as a `v`-prefix problem."""
    line = release_version.mismatch_line(PADDED_0_2_0, "v0.2.0")
    assert line == "the exe is version '0.2.0               ' and the tag names '0.2.0'"
    assert "'v0.2.0'" not in line


def test_the_workflow_calls_this_module() -> None:
    """One comparison, in one place: the step may not carry its own copy of it."""
    text = WORKFLOW.read_text(encoding="utf-8")
    start = text.index("name: publish the release the tag names")
    end = text.index("name:", start + 10) if "name:" in text[start + 10:] else len(text)
    step = text[start:end]
    assert "scripts/ci/release_version.py" in step
    # The untrimmed comparison that failed on padding must not come back.
    assert "$info.FileVersion -ne" not in step


def test_the_command_line_says_pass_and_fail_the_same_way_the_step_reads_it() -> None:
    passed = subprocess.run(
        [sys.executable, str(SCRIPT), "--file-version", PADDED_0_2_0, "--tag", "v0.2.0"],
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )
    assert passed.returncode == 0, (passed.stdout, passed.stderr)
    assert passed.stdout.strip() == "the exe says 0.2.0 and the tag names 0.2.0"

    refused = subprocess.run(
        [sys.executable, str(SCRIPT), "--file-version", "0.2.1", "--tag", "v0.2.0"],
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )
    assert refused.returncode == 1, (refused.stdout, refused.stderr)
    assert refused.stdout.strip() == "the exe is version '0.2.1' and the tag names '0.2.0'"
