"""Name the failures of a run whose own report never printed.

`windows-312` exists to track one stdlib abort and does not gate. On 24 December it went
red three times with nothing to read: the process printed `lost sys.stderr` and exited 1,
so pytest's `-rsf` summary never reached the log, the job uploads no artifact, and the
only trace of three failing tests was three `F`s at 98% of the progress line. Learning
what they were cost a rebuilt head.

pytest writes the JUnit file when the session ends, which happened here: the run reached
100% and exited. A file survives what a closed stderr does not. This prints one line per
failure and per error from that file, and says plainly when it cannot read one.
"""

from __future__ import annotations

import argparse
import xml.etree.ElementTree as ET
from pathlib import Path


def first_line(text: str | None) -> str:
    """The first line of a failure message, which is the sentence that names it."""
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:240]
    return ""


def named(path: Path) -> list[str]:
    """One line per failure and per error in the report, in file order."""
    try:
        tree = ET.parse(path)
    except (OSError, ET.ParseError) as broken:
        return [f"the report could not be read: {broken}"]
    lines: list[str] = []
    for case in tree.iter("testcase"):
        where = f"{case.get('classname', '')}::{case.get('name', '')}".strip(":")
        for kind in ("failure", "error"):
            for problem in case.findall(kind):
                message = first_line(problem.get("message") or problem.text)
                lines.append(f"FAILED {where} [{kind}]: {message}")
    if not lines:
        lines.append("no failure and no error is recorded in the report")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xml", default="windows-312.xml")
    args = parser.parse_args(argv)
    path = Path(args.xml)
    if not path.exists():
        print(f"the report {path} was not written, so this run named nothing", flush=True)
        return 1
    for line in named(path):
        print(line, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
