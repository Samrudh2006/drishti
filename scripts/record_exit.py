"""Run one command, keep its output, and write down the code it exited with.

A brain that dies while a proof run is waiting on its port leaves one fact behind
that explains everything, and it is not in its log: the exit code. Windows will
not hand the exit code of a process you did not start, so the process is started
through this: it runs the command, sends its output to a file, and writes the
code to a second file the proof can read when the port never opens.

    python scripts/record_exit.py --code-file brain.exit --log brain.log -- python -m drishti serve --port 8765
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="record_exit", description="run a command and record its exit code")
    parser.add_argument("--code-file", required=True, help="where to write the exit code")
    parser.add_argument("--log", default=None, help="where to send the command's output")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the command, after --")
    args = parser.parse_args(argv)

    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        parser.error("give a command after --")

    code_file = Path(args.code_file)
    code = 127
    try:
        if args.log:
            with open(args.log, "wb") as log:
                code = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode
        else:
            code = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    except FileNotFoundError:
        code = 127
    except OSError:
        code = 126
    finally:
        code_file.parent.mkdir(parents=True, exist_ok=True)
        code_file.write_text(f"{code}\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
