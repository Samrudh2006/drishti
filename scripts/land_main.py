"""Push to main only when the ci gate on main is not running.

Two pushes landed tonight on top of a running gate. Neither lost a check - main's ci does
not cancel in progress - but both added a whole duplicate run, and workflow minutes per
push is a row this project is trying to bring down. Discipline did not hold twice, so the
push goes through this instead: it reads `ci` on main, and refuses unless the last run is
finished.

What it does not decide: whether the tree is worth pushing. That is the gate on the branch
head, run by hand. This only refuses to add a run to a queue that is already working.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.github.com"


def _get(url: str, token: str) -> dict:
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as answer:  # noqa: S310 - a fixed https host
        return json.load(answer)


def ci_on_main(repo: str, token: str) -> tuple[str, str, int]:
    """The newest ci run on main: its status, its head, and its id."""
    runs = _get(f"{API}/repos/{repo}/actions/runs?branch=main&per_page=30", token)
    for run in runs.get("workflow_runs", []):
        if run.get("name") == "ci":
            return str(run.get("status")), str(run.get("head_sha", ""))[:7], int(run.get("id", 0))
    return "none", "", 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="push to main, or refuse because ci on main is running")
    parser.add_argument("--repo", default="Samrudh2006/drishti")
    parser.add_argument("--token-file", default="/tmp/patK.txt")
    parser.add_argument("--dry-run", action="store_true", help="say what it would do and exit")
    args = parser.parse_args(argv)

    token = Path(args.token_file).read_text(encoding="utf-8").strip()
    status, head, run_id = ci_on_main(args.repo, token)
    if status in ("in_progress", "queued", "pending", "requested", "waiting"):
        print(
            f"refusing: ci on main is {status} at {head} (run {run_id}). "
            "Wait for it to finish; a duplicate run is minutes against the row we are trying to bring down.",
            file=sys.stderr,
        )
        return 2
    print(f"ci on main is {status} at {head}; pushing")
    if args.dry_run:
        return 0
    url = f"https://Samrudh2006:{token}@github.com/{args.repo}.git"
    return subprocess.call(["git", "push", url, "HEAD:main"])  # noqa: S603 - a fixed host and this repo


if __name__ == "__main__":
    raise SystemExit(main())
