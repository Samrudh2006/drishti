"""Push to main unless the gate that last judged this head said no.

The rule was "never push while ci on main is running", because two pushes landed on top of
a running gate and added duplicate runs. On 19 December that rule cost more than it saved: a
docs-only website push started a full run every few minutes, ci queues rather than cancels on
main, and the landing queue waited out four complete runs in an hour for a verdict the next
push replaced anyway. A pending run is superseded by the push, so waiting for it buys nothing.

The rule now: a run that is pending, queued or in progress does not stop the push; a run that
has completed red on the current head does, unless this push is the fix for that red, which
the caller states with --fixing-red and the reason. Landings go in groups of three or four,
because that rule only stays honest if runs are not cancelling each other all day.

What it does not decide: whether the tree is worth pushing. That is the gate on the branch
head, run by hand.

What it does check beyond ci: that the test tree collects at all. A collection error
deletes the whole suite and turns one bad import into a red on every job, which is the
failure that looked like seven faults on 20 December.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

API = "https://api.github.com"


def _get(url: str, token: str) -> dict:
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as answer:  # noqa: S310 - a fixed https host
        return json.load(answer)


def ci_on_main(repo: str, token: str) -> tuple[str, str, int, str]:
    """The newest ci run on main: its status, its head, its id, and its conclusion."""
    runs = _get(f"{API}/repos/{repo}/actions/runs?branch=main&per_page=30", token)
    for run in runs.get("workflow_runs", []):
        if run.get("name") == "ci":
            return (
                str(run.get("status")),
                str(run.get("head_sha", ""))[:7],
                int(run.get("id", 0)),
                str(run.get("conclusion") or ""),
            )
    return "none", "", 0, ""


# Every commit that lands on main carries him as both author and committer. This was a
# habit for a day, and habits are what let eight commits authored "Instinct Agent
# <agent@instinct.com>" into the history on 18 December: the committer on those was
# right, so a check that looked at one field would have passed them. Both fields are
# checked here, on exactly the commits this push would add.
HIM = ("Samrudh Dwivedula", "samrudhdwivedula12@gmail.com")


def fetch() -> None:
    """Bring the remote-tracking ref up to date, before a check reads it.

    Every check here reads `origin/main` through a local ref, and a ref nobody fetched is a
    ref that says the branch is on top when it is not: on 19 December this file printed its
    all-clear against a head three commits old, and git answered with a non-fast-forward
    rejection. Called before each check, because a check is only as fresh as the fetch before it.
    """
    subprocess.run(["git", "fetch", "origin"], capture_output=True, text=True, check=False)  # noqa: S603,S607 - a fixed remote


def stale_base() -> str:
    """Why HEAD is not on top of origin/main, or "" when it is.

    A branch created from a stale local `main` produces a false conflict and, worse, a
    false report: on 19 December a phase-3 patch was said to conflict with the record when
    it applied cleanly - the base was three commits behind. `origin/main` must be an
    ancestor of HEAD, which is true of every honest landing and false the moment the local
    main has not been fetched and reset.
    """
    fetch()
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    up = subprocess.run(["git", "rev-parse", "--short", "origin/main"], capture_output=True, text=True, check=True).stdout.strip()
    on_top = subprocess.run(
        ["git", "merge-base", "--is-ancestor", "origin/main", "HEAD"], capture_output=True, text=True
    ).returncode
    if on_top == 0:
        return ""
    return f"HEAD {head} is not on top of origin/main {up}: rebase onto it before landing"


def strangers_being_pushed() -> list[str]:
    """The commits in origin/main..HEAD whose author or committer is not him."""
    out = subprocess.run(  # noqa: S603 - a fixed command in this repository
        ["git", "log", "--format=%h|%an|%ae|%cn|%ce|%s", "origin/main..HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    wrong: list[str] = []
    for line in out.splitlines():
        if not line.strip():
            continue
        sha, author, author_mail, committer, committer_mail, subject = line.split("|", 5)
        if (author, author_mail) != HIM or (committer, committer_mail) != HIM:
            wrong.append(f"{sha} author={author} <{author_mail}> committer={committer} <{committer_mail}> {subject}")
    return wrong


def _run_collection(cmd: list[str], root: Path) -> subprocess.CompletedProcess[str]:
    """Run the collection check, from the tree being pushed."""
    return subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=False)  # noqa: S603 - a fixed command


def find_pytest() -> str:
    """An interpreter that can import pytest, or "" when there is none.

    The gate ran `sys.executable` and refused the first push with "No module named
    pytest" - which is the gate working, on the wrong problem: the check could not run,
    and a check that cannot run must never read as a pass. So the interpreter is found
    first, the environment can name one with DRISHTI_PYTEST, and nothing here guesses a
    path.
    """
    candidates = [os.environ.get("DRISHTI_PYTEST", ""), sys.executable, shutil.which("python3") or "", shutil.which("python") or ""]
    for candidate in candidates:
        if not candidate:
            continue
        probe = subprocess.run([candidate, "-c", "import pytest"], capture_output=True, text=True, check=False)  # noqa: S603
        if probe.returncode == 0:
            return candidate
    return ""


def collection_error(
    root: Path,
    *,
    run: Callable[[list[str], Path], subprocess.CompletedProcess[str]] | None = None,
    python: str | None = None,
) -> str:
    """Why the test tree does not collect, or "" when it does.

    A collection error is not one red test, it is the whole suite deleted: pytest stops
    before it runs anything, so every job reports failure for one import line. On 20
    December that made SEVEN reds - linux 3.11, 3.12, 3.13, macos, windows, windows-312,
    windows-313, run 50580229118 - look like seven faults. They were one:
    `ImportError: cannot import name '_consent_answer'`, a function an hour-earlier commit
    had deliberately replaced, and a test file that still imported it. The commit that
    deleted the function ran the two test files its patch named and not the collection.

    So the collection runs before every push, because it is the cheapest check that can
    see the difference between "a test failed" and "there are no tests".
    """
    interpreter = python if python is not None else find_pytest()
    if not interpreter:
        return "no interpreter on this machine can import pytest, so the collection was not checked"
    cmd = [interpreter, "-m", "pytest", "--co", "-q", "-p", "no:cacheprovider"]
    try:
        done = (run or _run_collection)(cmd, root)
    except OSError as exc:
        return f"the collection check could not run ({exc}), so this push is not checked"
    if done.returncode == 0:
        return ""
    tail = [line for line in (done.stdout + done.stderr).strip().splitlines() if line.strip()][-6:]
    return "the test tree does not collect, so every job would go red for one import:\n  " + "\n  ".join(tail)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="push to main, or refuse because ci on main is running")
    parser.add_argument("--repo", default="Samrudh2006/drishti")
    parser.add_argument("--token-file", default="/tmp/patK.txt")
    parser.add_argument("--dry-run", action="store_true", help="say what it would do and exit")
    parser.add_argument(
        "--pytest",
        default=os.environ.get("DRISHTI_PYTEST", ""),
        metavar="PYTHON",
        help="interpreter that can import pytest, for the collection check; found automatically when omitted",
    )
    parser.add_argument(
        "--fixing-red",
        default="",
        metavar="WHY",
        help="push over a head whose last completed run is red, because this push is the fix; WHY says how",
    )
    args = parser.parse_args(argv)

    token = Path(args.token_file).read_text(encoding="utf-8").strip()
    fetch()
    status, head, run_id, conclusion = ci_on_main(args.repo, token)
    if status in ("in_progress", "queued", "pending", "requested", "waiting"):
        # Not a refusal. This push supersedes that run: ci queues on main, so the run still
        # working is judging a head that is about to be replaced, and its verdict is not one
        # anybody can act on.
        print(f"ci on main is {status} at {head} (run {run_id}); pushing, because this push supersedes it")
    elif conclusion == "failure":
        if not args.fixing_red:
            print(
                f"refusing: the last completed ci run on main is red at {head} (run {run_id}), and this "
                "push does not say how it fixes that. Pass --fixing-red with the reason when it is the fix.",
                file=sys.stderr,
            )
            return 2
        print(f"ci on main is red at {head} (run {run_id}); pushing because this is the fix: {args.fixing_red}")
    else:
        print(f"ci on main is {status} at {head}; pushing")
    behind = stale_base()
    if behind:
        print(f"refusing: {behind}", file=sys.stderr)
        return 4
    strangers = strangers_being_pushed()
    if strangers:
        print(
            "refusing: these commits do not carry him as both author and committer:\n  "
            + "\n  ".join(strangers),
            file=sys.stderr,
        )
        return 3
    uncollected = collection_error(Path.cwd(), python=args.pytest or None)
    if uncollected:
        print(f"refusing: {uncollected}", file=sys.stderr)
        return 5
    if args.dry_run:
        return 0
    url = f"https://Samrudh2006:{token}@github.com/{args.repo}.git"
    code = subprocess.call(["git", "push", url, "HEAD:main"])  # noqa: S603 - a fixed host and this repo
    if code == 0:
        # The push moves the remote and leaves this checkout's `origin/main` behind it, so the
        # next branch cut starts on a base missing the commits just pushed - and a clean rebase
        # onto that base looks exactly like success. On 20 December two staged branches were cut
        # from a ref three commits old for this reason. Fetching here means the ref is never
        # behind a push this script made, rather than relying on a person to remember.
        fetch()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
