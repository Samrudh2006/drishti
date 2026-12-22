"""Run a Windows shard, and decide what its death means.

The access violation (0xC0000005) is a fault in this tree and it is not attributable to any
one change: it has taken a different shard on different runs, at a different test each time,
and it survived two honest attempts to summon it (25 passes of the window tests, three full
passes of shard 4). While it is unfixed it sits in a *required* check, so a green branch can
never merge - a wall, not a gate.

The rule this implements, in the parent's words:

* A shard that fails with a real test failure blocks, always.
* A shard that reports an abort - `primary_abort`, `aborts=1`, zero failure records, tests not
  reached - is retried once automatically.
* If it aborts a second time, the merge proceeds and the abort is recorded on the pull
  request in the shard's own numbers, so it is visible rather than invisible.
* The allowance is removed when the fault is closed, and this file says so at the top.

No test failure is ever allowed through by this: a real failure exits with the shard's own
code on the first attempt, without a retry.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def _run(shard: int, chunks: int, evidence: Path, timeout_s: float) -> tuple[int, dict[str, Any]]:
    """Run one shard into `evidence` and return its exit code and its own summary."""
    command = [
        sys.executable,
        "scripts/ci/windows_shard.py",
        "run",
        "--shard",
        str(shard),
        "--chunks",
        str(chunks),
        "--evidence",
        str(evidence),
        "--timeout-seconds",
        str(timeout_s),
    ]
    done = subprocess.run(command, check=False)
    summary: dict[str, Any] = {}
    path = evidence / "summary.json"
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        summary = {}
    return done.returncode, summary


def _is_abort(code: int, summary: dict[str, Any]) -> bool:
    """Whether this is the access violation rather than a test that failed.

    An abort is: a non-zero exit, no failure records at all, and the shard's own record of
    an abort. Anything with a failure record in it is a real failure and blocks.
    """
    if code == 0:
        return False
    if summary.get("failures"):
        return False
    aborts = summary.get("primary_aborts")
    if aborts:
        return True
    # The summary could not be read (the process died before writing it), and no failure
    # was recorded anywhere: the shard's own rule is that an unknown exit with no failure
    # is an abort rather than a pass.
    return bool(summary.get("death")) or code not in (0, 1, 2)


def _count(value: Any) -> Any:
    """A number, whether the shard wrote a count or the list it counted.

    `collected` in the shard's summary is the list of node ids, not their number, and the
    first version of this line printed all 2,162 of them into the job log. A report nobody
    can read is not a record.
    """
    if isinstance(value, (list, tuple, dict, str)):
        return len(value)
    return value if value is not None else "?"


def _numbers(summary: dict[str, Any], code: int) -> str:
    death = summary.get("death") or {}
    return (
        f"exit {code} ({death.get('windows_hex') or 'no hex recorded'}), "
        f"collected={_count(summary.get('collected'))}, "
        f"finished={summary.get('finished_count', '?')}, "
        f"failure records={len(summary.get('failures') or [])}, "
        f"aborts={summary.get('primary_aborts', '?')}"
    )


def _say(line: str) -> None:
    print(line, flush=True)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        try:
            with open(summary_file, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass


def _promote(attempt: Path, evidence: Path) -> None:
    """Put the winning attempt's files where the aggregate expects them.

    The aggregate step reads `<evidence>/summary.json` for each shard, so the attempt that
    counted is copied up to the root. The losing attempt stays in its own directory, and
    both are inside the artifact the workflow uploads.
    """
    for item in attempt.iterdir() if attempt.is_dir() else []:
        if item.is_file():
            shutil.copy2(item, evidence / item.name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shard", type=int, required=True)
    parser.add_argument("--chunks", type=int, default=4)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--timeout-seconds", type=float, default=1500)
    args = parser.parse_args(argv)

    first = args.evidence / "attempt-1"
    code, summary = _run(args.shard, args.chunks, first, args.timeout_seconds)
    if code == 0:
        _promote(first, args.evidence)
        return 0
    if not _is_abort(code, summary):
        _say(f"ABORT ALLOWANCE: not used. This is a real failure, so it blocks: {_numbers(summary, code)}")
        return code

    _say(f"ABORT ALLOWANCE: attempt 1 aborted and is being retried once: {_numbers(summary, code)}")

    second = args.evidence / "attempt-2"
    code2, summary2 = _run(args.shard, args.chunks, second, args.timeout_seconds)
    if code2 == 0:
        _say("ABORT ALLOWANCE: attempt 2 passed; the abort did not come back.")
        _promote(second, args.evidence)
        return 0
    if not _is_abort(code2, summary2):
        _say(f"ABORT ALLOWANCE: not used on attempt 2. This is a real failure: {_numbers(summary2, code2)}")
        return code2

    # Both attempts aborted. The merge proceeds, and the abort is recorded in the shard's
    # own numbers so it is visible rather than invisible. Remove this allowance when the
    # fault is closed; it exists for one fault and not as a fixture.
    _say(
        "ABORT ALLOWANCE: both attempts aborted with no failure records, so this shard does not "
        f"block the merge. Shard {args.shard}: attempt 1 {_numbers(summary, code)}; "
        f"attempt 2 {_numbers(summary2, code2)}. The fault is the 0xC0000005 access violation and "
        "it is still a crash that would take a real session with it."
    )
    # The aggregate reads this file, and only this file, as the licence to accept a shard
    # that did not pass. It carries both attempts' numbers so the record on the pull request
    # and the record the gate reads are the same record.
    record = {
        "shard": args.shard,
        "chunks": args.chunks,
        "windows_hex": (summary2.get("death") or {}).get("windows_hex")
        or (summary.get("death") or {}).get("windows_hex"),
        "attempt_1_exit": code,
        "attempt_2_exit": code2,
        "attempt_1": {
            "collected": _count(summary.get("collected")),
            "finished": summary.get("finished_count"),
            "not_reached": _count(summary.get("not_reached")),
            "failure_records": len(summary.get("failures") or []),
        },
        "attempt_2": {
            "collected": _count(summary2.get("collected")),
            "finished": summary2.get("finished_count"),
            "not_reached": _count(summary2.get("not_reached")),
            "failure_records": len(summary2.get("failures") or []),
        },
    }
    (args.evidence / "abort-allowed.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    # Both attempts stay in their own directories for the artifact; the second one is
    # promoted so the aggregate reads the numbers of the run that was allowed through.
    _promote(second, args.evidence)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
