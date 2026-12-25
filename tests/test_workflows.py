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

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))

# Scorecard's Pinned-Dependencies reads every workflow in the repository, including the
# ones outside this project's own .github/workflows - voiceagent keeps its Android
# workflow in a nested one. A check that only looks at WORKFLOWS is green about a
# directory it never opened.
ALL_WORKFLOWS = sorted(set(WORKFLOWS) | set(ROOT.glob("*/.github/workflows/*.yml")))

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
    # The rust job's toolchain and its build cache. `stable` is deliberate rather than a
    # pin that drifted: the job exists to check that the crates build against whatever
    # stable is today, and a version number here would make it check last month's
    # compiler instead. The cache action keys on clients/Cargo.lock, so a dependency
    # change misses the cache rather than serving stale artifacts.
    "dtolnay/rust-toolchain@stable",
    "Swatinem/rust-cache@v2",
    # The Android release build: a JDK and the SDK on the runner, which the app's own
    # workflow also uses, pinned here like every other action so a version cannot drift
    # into the tree unnoticed.
    "actions/setup-java@v4",
    "android-actions/setup-android@v3",
    # The emulator that runs the instrumented tests on a real Android image. The project's
    # own workflow pins the same version for the same job.
    "reactivecircus/android-emulator-runner@v2",
}


def text(name: str) -> str:
    return (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")


def test_there_is_a_workflow_for_every_gate() -> None:
    names = {path.name for path in WORKFLOWS}
    assert {"ci.yml", "codeql.yml"} <= names, names


# The workflows whose run is the verdict a landing waits for, and which queue on main
# rather than cancelling: a landing window that loses the run it was waiting for costs more
# than the run it saved.
#
# `ci.yml` is deliberately not in this set. It queued for that reason until 20 December,
# when the queue itself became the cost: a new head waited behind the full suite of the
# head it replaced, so a landing's verdict arrived after the next landing was ready, and
# twice a run never concluded at all. A superseded run's verdict is for a head that is no
# longer main and that nobody will act on, so `ci` now cancels and starts the head that is
# main. The trade is stated in `ci.yml`'s own comment: if the next push arrives before the
# run reports, that push's verdict is never produced.
QUEUE_ON_MAIN = {
    "ci.yml",
    "windows-engine.yml",
    "client-exe.yml",
    "brain-exe.yml",
    "windows-session.yml",
}


def test_every_workflow_cancels_the_run_it_replaced() -> None:
    """Without this, five pushes in ten minutes is five full runs of everything."""
    for path in WORKFLOWS:
        body = path.read_text(encoding="utf-8")
        assert "concurrency:" in body, f"{path.name} has no concurrency group"
        assert "group:" in body, f"{path.name} has a concurrency block with no group"
        if path.name in QUEUE_ON_MAIN:
            # The gate itself queues on main: a cancelled run on main means the next push
            # inherits a tree nobody checked. The Windows workflows that judge a landing
            # queue for the same reason - a landing window that loses the run it was
            # waiting for costs more than the run it saved. Every other workflow cancels
            # its stale run.
            assert "cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}" in body, (
                f"{path.name} cancels its run on main, so a push to main is never verified"
            )
        else:
            assert "cancel-in-progress: true" in body, f"{path.name} queues behind the push it replaced"


def test_every_workflow_asks_for_the_token_it_needs_and_no_more() -> None:
    for path in WORKFLOWS:
        body = path.read_text(encoding="utf-8")
        assert re.search(r"^permissions:", body, re.MULTILINE), f"{path.name} takes the default token"
        # Exactly one workflow publishes a release, and attaching an asset to one needs
        # `contents: write`. Every other workflow checks out read-only.
        if path.name == "windows-installer.yml":
            assert "contents: write" in body, f"{path.name} publishes a release without the scope to do it"
        else:
            assert "contents: read" in body, f"{path.name} does not declare a read-only checkout"
            assert "contents: write" not in body, f"{path.name} asks for a write it does not use"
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


def asked_version(body: str, action: str) -> str:
    """The version a workflow asks for `action` at.

    Every action is pinned to a commit SHA so that Scorecard's Pinned-Dependencies has
    nothing to report, and the version a person reads is the trailing comment:
    `uses: actions/checkout@<sha> # v7`. The subject of these checks is the version,
    not the SHA, so it is read from there - otherwise pinning the actions would quietly
    turn this file's version checks into checks that always pass.
    """
    for line in body.splitlines():
        if "uses:" not in line:
            continue
        spec = line.split("uses:", 1)[1].strip()
        ref = spec.split()[0] if spec else ""
        if not ref.startswith(action + "@"):
            continue
        if "#" in spec:
            return spec.split("#", 1)[1].strip()
        return ref.split("@", 1)[1]
    return ""


def test_no_workflow_pins_an_action_the_runners_have_left_behind() -> None:
    for path in WORKFLOWS:
        for line in path.read_text(encoding="utf-8").splitlines():
            if "uses:" not in line or "docker://" in line:
                continue
            spec = line.split("uses:", 1)[1].strip()
            if spec.startswith("./"):
                continue
            action = spec.split()[0].split("@", 1)[0]
            version = asked_version(line, action)
            used = f"{action}@{version}"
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


def _script_flags(path: Path) -> dict[str, bool]:
    """Every `--flag` a script's argparse accepts, and whether it has a default."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    flags: dict[str, bool] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "add_argument"):
            continue
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("--"):
                # Required means `required=True`, not "has no default": a store_true flag
                # has no default and is still optional.
                flags[arg.value] = any(
                    keyword.arg == "required" and getattr(keyword.value, "value", False) is True
                    for keyword in node.keywords
                )
    return flags


def _uses_subcommands(path: Path) -> bool:
    """Whether this script takes a subcommand, which makes required flags per-subcommand."""
    return "add_subparsers" in path.read_text(encoding="utf-8")


def test_a_workflow_passes_only_flags_the_script_it_calls_accepts() -> None:
    """A flag the script does not have is a release that dies at its last step.

    The v0.3.0 installer passed `--pull-timeout 300` to `first_task_measure.py` long
    after the script stopped taking it - the pull had moved to its own step - and nothing
    noticed, because that job only runs on a tag. A job that only runs at release time is
    the last to learn that its inputs changed, so the argument lists are checked here, on
    every push, from the script's own source rather than from a list kept by hand.
    """
    for path in WORKFLOWS:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.lstrip().startswith("#"):
                continue  # a comment that names a script is not a call to it
            for match in re.finditer(r"(scripts/ci/[\w_]+\.py)([^\n]*)", line):
                script = ROOT / match.group(1)
                if not script.exists():
                    continue
                flags = _script_flags(script)
                passed = set(re.findall(r"--[a-z][a-z0-9-]+", match.group(2)))
                unknown = passed - set(flags)
                assert not unknown, (
                    f"{path.name} passes {sorted(unknown)} to {match.group(1)}, which does not accept them"
                )
                # A script with subcommands has a required argument per subcommand, so
                # "this flag is required" is only true of the subcommand the line names;
                # the unknown-flag half above is the one that holds for every script.
                if not _uses_subcommands(script):
                    required = {flag for flag, is_required in flags.items() if is_required}
                    missing = required - passed
                    assert not missing, f"{path.name} calls {match.group(1)} without {sorted(missing)}"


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
    for action, why in (("actions/cache/restore", "the restore of the model weights"),
                        ("actions/cache/save", "the save that stops the next run downloading them again")):
        assert asked_version(body, action) == "v5", f"windows-installer.yml dropped {why}: {action}@v5"
    for check, why in (
        ("actions/cache/restore", "the restore of the model weights"),
        ("actions/cache/save", "the save that stops the next run downloading them again"),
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
        # The desktop tests are not a separate step any more: the shards collect the whole
        # suite and split it, so the windows-marked tests run inside them, and the aggregate
        # is what fails when a shard did not run at all.
        # The shard step goes through the abort allowance, which runs the shard itself:
        # `scripts/ci/shard_with_abort_allowance.py` is where `windows_shard.py run` is now
        # called from, and the second half of this test holds that it still is.
        ("shard_with_abort_allowance.py --shard", "the suite on Windows, in shards"),
        ("windows_shard.py aggregate", "the gate that fails when a shard did not run"),
        ("--cov-fail-under=80", "the coverage floor"),
        ("the coverage report is not empty", "the check that the floor measured something"),
        ('python: ["3.11", "3.12", "3.13"]', "every Python version the product runs on"),
        ("the wheel is not empty of our package", "the wheel check"),
    ):
        assert check in ci, f"ci.yml dropped {why}: {check}"


def test_the_abort_allowance_still_runs_the_shard_itself() -> None:
    """The wrapper may decide what a death means; it may not stop running the shard.

    The step in ci.yml names the allowance now, so the string "windows_shard.py run" moved
    into the script. This holds it there, and holds the thing the allowance must never do:
    a real test failure is not retried and not allowed through.
    """
    wrapper = (ROOT / "scripts" / "ci" / "shard_with_abort_allowance.py").read_text(encoding="utf-8")
    assert "windows_shard.py" in wrapper and '"run"' in wrapper, wrapper[:400]
    assert "if summary.get(\"failures\")" in wrapper or "summary.get(\"failures\")" in wrapper, (
        "the allowance must read the failure records before it decides anything"
    )


def _job(ci: str, name: str) -> str:
    """One job's lines, from its `  name:` header to the next header at the same indent."""
    lines = ci.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("  ") and not line.startswith("    ") and line.strip() == f"{name}:":
            body: list[str] = []
            for later in lines[index + 1:]:
                if later.startswith("  ") and not later.startswith("    ") and later.strip():
                    break
                body.append(later)
            return "\n".join(body)
    raise AssertionError(f"ci.yml has no job named {name}")


def test_a_red_does_not_hide_the_shards_behind_it() -> None:
    """A step that runs only when the step before it passed is a step that can vanish.

    On 20 December three results were lost to that shape in one night: the by-name click
    step sat behind a coordinate press that was red on every run, tests/test_practice_page.py
    sat behind tests/test_client_setup.py, and `-rf` sat behind the `-rs` that replaced it.
    The shards are the same shape in the job graph: `needs: windows-manifest` alone meant a
    manifest that failed at collection skipped all four of them, so a run said collection
    broke and nothing about the suite behind it.

    The gate is not weakened by the fix, and this test holds both halves: the shards run
    whatever the manifest did, and the aggregate still fails the gate when the manifest is
    not `success`. Written as text for the reason at the top of this file.
    """
    ci = text("ci.yml")
    shards = _job(ci, "windows-shard")
    # The job's own key, not a step's: the shard's upload steps already carry `if: always()`,
    # and those do not make the shard run when the manifest did not.
    before_steps = shards.split("\n    steps:")[0]
    assert "\n    if: always()" in before_steps, (
        "windows-shard runs only after a successful manifest, so a collection failure hides "
        "every shard's result"
    )
    assert "needs: windows-manifest" in before_steps, "the shards no longer declare what they follow"
    gate = _job(ci, "windows")
    assert "needs.windows-manifest.result != 'success'" in gate, (
        "the aggregate no longer fails when the manifest did not succeed, so always() on the "
        "shards would let a broken collection read green"
    )
    assert "exit 1" in gate, "the prerequisite step names a failure and does not fail the gate"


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

def test_a_step_that_reads_an_exit_status_ends_the_step_itself() -> None:
    """A branch that reads exit 2 has to end the step, whichever verdict it reaches.

    Run 50353299286 printed the icon check's deliberate warning - the icon appeared, no
    browser opened, and the session could not post into the pill window - and then
    reported "Process completed with exit code 1". The warning branch wrote its line and
    fell through, so the step exited on the check's own status, and a run that had
    honestly said "could not prove this here" was recorded as a product failure.

    The verdict belongs to the branch that reads the status, so that branch ends the step.
    On 22 December that verdict changed: exit 2 is "could not measure", and a check that
    cannot measure must fail rather than report a green that proves nothing, so these
    branches throw instead of exiting 0. Both end the step; falling through is what this
    holds against. Written as a text check for the reason at the top of this file: no YAML
    parser.
    """
    checked = 0
    for path in WORKFLOWS:
        text = path.read_text(encoding="utf-8")
        for branch in re.finditer(r"if \(\$LASTEXITCODE -eq 2\) \{(?P<body>.*?)\n\s*\}", text, re.S):
            checked += 1
            body = branch.group("body")
            assert "exit 0" in body or "throw " in body, (
                f"{path.name}: the exit-2 branch neither accepts the status nor fails on it, so "
                "the step falls through and the check's own status decides the run"
            )
    assert checked, "no workflow treats exit 2 as its own answer any more"


def test_every_action_is_pinned_to_a_commit_and_says_its_version() -> None:
    """A tag can be moved under the repository; a commit cannot.

    Scorecard's Pinned-Dependencies was about 147 of the 167 open alerts, and every one
    of them was a `uses:` naming a tag or a branch. The version stays readable as the
    trailing comment, so a person still sees what was asked for and a reviewer can tell
    a bump from a re-point.

    The subject is every workflow in the repository, not only this one's. Scorecard reads
    all of them, and the first sweep missed a second workflow directory
    (voiceagent/.github/workflows) whose eight actions were still on tags - this check
    was green because it never opened that file.
    """
    for path in ALL_WORKFLOWS:
        for line in path.read_text(encoding="utf-8").splitlines():
            if "uses:" not in line or "docker://" in line:
                continue
            spec = line.split("uses:", 1)[1].strip()
            if spec.startswith("./"):
                continue
            ref = spec.split()[0]
            assert re.fullmatch(r"[^@\s]+@[0-9a-f]{40}", ref), f"{path.name} uses {ref}, which is not a commit SHA"
            said = spec.split("#", 1)[1].strip() if "#" in spec else ""
            assert said, f"{path.name} pins {ref} without saying which version it is"
