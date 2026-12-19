"""The properties every workflow in this tree has to keep.

Each of these was a real cost or a real hole before it was a rule: five workflows
that ran the same commit five times over, a run that kept going after the push it
belonged to had been replaced, dependency installs downloaded from scratch on every
job, artifacts kept for ninety days against a 500 MB allowance, and a second
PyInstaller build of the same spec on the same runner as an existing job.

Written as text checks rather than a YAML parse, because PyYAML is not a dependency
of this project and a test that needs one is a test that does not run.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))

# The versions these files pin. A bump moves this table in the same commit, so the
# list cannot drift into "three majors behind and nobody noticed", which is where
# checkout@v4 and setup-python@v5 were when the runners started warning about them.
PINNED = {
    "actions/checkout@v7",
    "actions/setup-python@v7",
    "actions/upload-artifact@v7",
    "actions/download-artifact@v8",
    "github/codeql-action/init@v4",
    "github/codeql-action/analyze@v4",
    "github/codeql-action/upload-sarif@v4",
    "actions/setup-node@v6",
    "ossf/scorecard-action@v2.6.0",
    # The model weights the first-task step needs are the same every run, and two runs
    # died on downloading them. restore/save rather than the combined action: the save
    # has to happen even when the measurement below it fails, or the next run pays again.
    "actions/cache/restore@v5",
    "actions/cache/save@v5",
}


def text(name: str) -> str:
    return (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")


def test_there_is_a_workflow_for_every_gate() -> None:
    names = {path.name for path in WORKFLOWS}
    assert {"ci.yml", "codeql.yml"} <= names, names


def test_every_workflow_cancels_the_run_it_replaced() -> None:
    """Without this, five pushes in ten minutes is five full runs of everything."""
    for path in WORKFLOWS:
        body = path.read_text(encoding="utf-8")
        assert "concurrency:" in body, f"{path.name} has no concurrency group"
        assert "group:" in body, f"{path.name} has a concurrency block with no group"
        if path.name == "ci.yml":
            # The gate itself queues on main: a cancelled run on main means the next push
            # inherits a tree nobody checked. Every other workflow cancels its stale run.
            assert "cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}" in body, (
                "ci.yml cancels its run on main, so a push to main is never verified"
            )
        else:
            assert "cancel-in-progress: true" in body, f"{path.name} queues behind the push it replaced"


def test_every_workflow_asks_for_the_token_it_needs_and_no_more() -> None:
    for path in WORKFLOWS:
        body = path.read_text(encoding="utf-8")
        assert re.search(r"^permissions:", body, re.MULTILINE), f"{path.name} takes the default token"
        assert "contents: read" in body, f"{path.name} does not declare a read-only checkout"
        # Two workflows upload a SARIF file, and uploading one needs that scope. Every
        # other workflow asks for nothing it does not use.
        if path.name not in {"codeql.yml", "scorecard.yml"}:
            assert "security-events: write" not in body, f"{path.name} asks for a write it does not use"


def test_every_python_setup_restores_the_pip_cache() -> None:
    """Measured before this: 40s to 81s of pip install per job, 728s per push."""
    for path in WORKFLOWS:
        lines = path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            if "uses: actions/setup-python@" not in line:
                continue
            window = "\n".join(lines[index : index + 8])
            assert "cache: pip" in window, f"{path.name} installs Python without a pip cache"
            assert "cache-dependency-path:" in window, (
                f"{path.name} has a cache with no dependency file to key it on, which never hits"
            )


def test_no_workflow_pins_an_action_the_runners_have_left_behind() -> None:
    for path in WORKFLOWS:
        for line in path.read_text(encoding="utf-8").splitlines():
            if "uses:" not in line or "docker://" in line:
                continue
            used = line.split("uses:", 1)[1].strip().split()[0]
            if used.startswith("./"):
                continue
            assert used in PINNED, f"{path.name} uses {used}, which is not a version this table pins"


def test_an_artifact_is_not_kept_for_ninety_days() -> None:
    """The allowance is 500 MB and the default retention is 90 days."""
    for path in WORKFLOWS:
        lines = path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            if "uses: actions/upload-artifact@" not in line:
                continue
            window = "\n".join(lines[index : index + 8])
            assert "retention-days:" in window, f"{path.name} uploads an artifact with the default retention"


def test_the_brain_is_built_once_per_push() -> None:
    """ci.yml's package job built the same spec on the same runner as brain-exe.

    It cost 121s on a Windows runner on every push, and the check it existed for
    (`doctor` on the frozen build) now runs in the job that already paid for the
    build. A workflow that builds the brain on a manual dispatch (windows-zip.yml
    does, to make the download) is a different thing: nobody pays for it per push.
    So the rule is one builder per push, not one builder in the tree.
    """
    builders = [
        path.name
        for path in WORKFLOWS
        if "packaging/drishti.spec" in path.read_text(encoding="utf-8")
        and builds_on_a_branch_push(path.read_text(encoding="utf-8"))
    ]
    assert builders == ["brain-exe.yml"], f"the brain spec is built on every push by {builders}"


def builds_on_a_branch_push(workflow: str) -> bool:
    """A push trigger that fires for branch pushes, as opposed to tags only.

    A tag push builds the release copy of something that was already proven, so it
    is not the per-push cost this test exists to prevent. Everything else under
    `push:` is: a workflow that names no filters at all runs on every branch push.
    """
    match = re.search(r"^  push:[ \t]*(.*)$", workflow, re.MULTILINE)
    if not match:
        return False
    rest = match.group(1)
    if rest and not rest.startswith("#"):
        return True  # `push:` with the filters written on the same line
    block: list[str] = []
    for line in workflow[match.end() :].splitlines()[1:]:
        if line.strip() and not line.startswith("    "):
            break
        block.append(line)
    body = "\n".join(block)
    if not body.strip():
        return True  # `push:` with nothing under it: every branch
    only_tags = bool(re.search(r"^\s+tags:", body, re.MULTILINE)) and not re.search(
        r"^\s+(branches|branches-ignore|paths|paths-ignore):", body, re.MULTILINE
    )
    return not only_tags


def test_the_first_task_number_does_not_pay_for_the_same_download_twice() -> None:
    """The weights are restored, the install is timed, and both reach the record.

    Two runs of this step failed on a model download rather than on the app, so the
    weights are cached and the measurement is told where they came from. The install is
    half of "install to first task" and happens in an earlier step, so its duration is
    handed over - a launch-to-task number wearing the install's name is what this step
    reported before, and it was wrong by however long the installer took.
    """
    body = text("windows-installer.yml")
    for check, why in (
        ("actions/cache/restore@v5", "the restore of the model weights"),
        ("actions/cache/save@v5", "the save that stops the next run downloading them again"),
        ("DRISHTI_INSTALL_SECONDS", "the installer's own duration, handed to the measuring step"),
        ("DRISHTI_MODEL_PRESENT", "the record saying whether the weights were cached or pulled"),
        ("from drishti.client.setup import LOCAL_PULL", "the cache key read from the page's own model"),
        ("--pull-timeout 300", "the bound that fails in five minutes instead of an hour"),
    ):
        assert check in body, f"windows-installer.yml dropped {why}: {check}"


def test_ci_still_gates_what_it_gated() -> None:
    """The cuts above are about runs, not about checks: none of these may go."""
    ci = text("ci.yml")
    for check, why in (
        ("ruff check src/drishti tests", "the linter"),
        ("mypy --strict src/drishti", "the type check"),
        ("pytest -q -rs", "the suite on Windows"),
        ("pytest -q -m windows -v -rs", "the desktop tests"),
        ("--cov-fail-under=80", "the coverage floor"),
        ("the coverage report is not empty", "the check that the floor measured something"),
        ('python: ["3.11", "3.12", "3.13"]', "every Python version the product runs on"),
        ("the wheel is not empty of our package", "the wheel check"),
    ):
        assert check in ci, f"ci.yml dropped {why}: {check}"


def test_no_step_has_two_of_the_same_key() -> None:
    """A duplicate mapping key is rejected by GitHub and invisible to a YAML parse.

    cc1d3c5 gave the linux job's checkout step a second `with:` when it already had one, so
    the file became unparseable to Actions and run 50250540493 was named after the file with
    zero jobs. PyYAML takes the last duplicate silently, so a parse would have passed - the
    check is text for that reason, and it looks for the shape that produced it rather than
    for one key name.
    """
    for workflow in WORKFLOWS:
        lines = workflow.read_text(encoding="utf-8").splitlines()
        step: list[tuple[int, str]] = []
        steps: list[list[tuple[int, str]]] = []
        for line in lines:
            stripped = line.strip()
            if line.startswith("      - ") or line.startswith("    - "):
                if step:
                    steps.append(step)
                step = [(len(line) - len(line.lstrip()), stripped)]
            elif step and stripped:
                step.append((len(line) - len(line.lstrip()), stripped))
        if step:
            steps.append(step)
        for index, one in enumerate(steps):
            keys: dict[tuple[int, str], int] = {}
            for indent, text in one:
                if text.endswith(":") and " " not in text[:-1]:
                    keys[(indent, text)] = keys.get((indent, text), 0) + 1
            duplicated = [key for key, count in keys.items() if count > 1]
            assert not duplicated, f"{workflow.name} step {index + 1} repeats a key at the same indent: {duplicated}"

def test_a_step_that_accepts_an_exit_status_ends_the_step_itself() -> None:
    """A branch that turns a status into a warning has to end the step.

    Run 50353299286 printed the icon check's deliberate warning - the icon appeared, no
    browser opened, and the session could not post into the pill window - and then
    reported "Process completed with exit code 1". The warning branch wrote its line and
    fell through, so the step exited on the check's own status, and a run that had
    honestly said "could not prove this here" was recorded as a product failure.

    The verdict belongs to the branch that reads the status, so that branch ends the
    step. Written as a text check for the reason at the top of this file: no YAML parser.
    """
    checked = 0
    for path in WORKFLOWS:
        text = path.read_text(encoding="utf-8")
        for branch in re.finditer(r"if \(\$LASTEXITCODE -eq 2\) \{(?P<body>.*?)\n\s*\}", text, re.S):
            checked += 1
            assert "exit 0" in branch.group("body"), (
                f"{path.name}: the exit-2 branch writes a warning and does not end the step, "
                "so the check's status decides the run instead of the verdict"
            )
    assert checked, "no workflow treats exit 2 as its own answer any more"


def _jobs(path: Path) -> dict[str, str]:
    """The workflow's jobs, as name to text, without a YAML parser.

    A job starts at a two-space-indented key under `jobs:` and runs to the next one.
    Good enough for the questions below, which are about what a job's steps contain.
    """
    body = path.read_text(encoding="utf-8")
    if "\njobs:\n" not in body:
        return {}
    tail = body.split("\njobs:\n", 1)[1]
    found: dict[str, str] = {}
    name: str | None = None
    lines: list[str] = []
    for line in tail.splitlines():
        match = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if match:
            if name:
                found[name] = "\n".join(lines)
            name, lines = match.group(1), [line]
        elif name:
            lines.append(line)
    if name:
        found[name] = "\n".join(lines)
    return found


def _dev_extra_carries_the_reader_on_windows() -> bool:
    body = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    # The array ends at the first line that is just the bracket: the comment inside it
    # quotes ".[dev]", and a split on any bracket would stop there.
    dev = body.split("\ndev = [", 1)[-1].split("\n]", 1)[0]
    return "uiautomation==" in dev and "sys_platform == 'win32'" in dev


def test_the_dev_extra_carries_the_windows_reader_on_windows() -> None:
    """`.[dev]` on a Windows runner has to be able to read a window.

    For sixty ci runs the Windows lanes installed `.[dev]`, which did not carry the
    `uia` extra, so `uiautomation` was absent and the product's own element reader
    could not run in the one place Windows behaviour is tested. windows-engine's
    brain log said so in one line - "the reader could not run (UiaUnavailable:
    uiautomation is not available here)" - and nothing else did. A lane whose whole
    purpose is to prove the engine drives a real desktop was doing it with the
    element reader switched off.
    """
    assert _dev_extra_carries_the_reader_on_windows(), (
        "the dev extra does not carry uiautomation on Windows, so every Windows job that "
        "installs .[dev] runs with the element reader unavailable"
    )


def test_every_windows_job_that_runs_pytest_can_read_a_window() -> None:
    """A Windows job that tests the product has to have the product's reader.

    The install line is what decides it: `.[dev,uia]` names the extra, `.[dev]` relies
    on the extra carrying it (asserted above), and a bare `pip install -e .` has
    neither. This is the guard for that class of mistake - a dependency the product
    needs at runtime, missing from the job that judges it, reported as a red lane
    rather than as a missing module.
    """
    relied_on_dev = _dev_extra_carries_the_reader_on_windows()
    offenders: list[str] = []
    for path in WORKFLOWS:
        for name, job in _jobs(path).items():
            if "windows-latest" not in job and "windows-2022" not in job:
                continue
            if "pytest" not in job:
                continue
            names_the_extra = "uiautomation" in job or re.search(r"\.\[[^\]]*uia[^\]]*\]", job)
            if names_the_extra or relied_on_dev:
                continue
            offenders.append(f"{path.name}:{name}")
    assert not offenders, (
        "these Windows jobs run pytest without the element reader installed: "
        + ", ".join(offenders)
    )
