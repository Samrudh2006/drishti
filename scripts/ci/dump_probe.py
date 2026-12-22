"""Die of an access violation the way the shard does, so the dump can be read.

The shard's two deaths on 22 December left death.json, an empty faulthandler stream and no
dump at all - although the job configures LocalDumps and uploads the folder, and the upload
step said so in as many words: "No files were found with the provided path". A configured
dump that never appears and a crash that leaves no native frame look identical from the
outside, so the mechanism has to be measured before its silence is believed.

The shape here is the fault's shape, not a convenient one. The access violation is raised on
a thread native code created (CreateThread), inside the callback that thread called, so the
fault is on a native thread rather than an exception on Python's main thread. A probe that
proves the mechanism with a different kind of crash proves the wrong thing.

    python scripts/ci/dump_probe.py --die                 # crash this process
    python scripts/ci/dump_probe.py --check <dir>         # say whether a dump appeared
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

WINDOWS_ONLY = "the dump mechanism is Windows Error Reporting's, so this needs Windows"


def sigsegv() -> int:
    """Die of a real access violation, raised in native code and not through ctypes."""
    import faulthandler

    print("dump probe: about to fault in native code, in this process", flush=True)
    # Private to faulthandler and undocumented, which is why mypy cannot see it: it raises a
    # real SIGSEGV from C rather than through ctypes, which is the whole point here.
    faulthandler._sigsegv()  # type: ignore[attr-defined]
    return 2


def die() -> int:
    """Start a child that dies of an access violation, and say which code it died with.

    The child is a separate process on purpose. Three attempts to fault inside this one were
    all translated into Python exceptions and the callback returned: a NULL write through a
    ctypes pointer, ctypes.memmove, and a call to address zero. A fourth, RaiseException with
    the fault's own code, came back as `OSError: exception: access violation reading 0x0`
    printed as "Exception ignored on calling ctypes callback function". ctypes absorbs a
    structured exception raised inside anything it calls, so a real access violation cannot be
    staged from Python at all.

    That answers one question about the shard on its own: a fault inside a ctypes callback
    would have been translated, so the shard's death is not in one. What is left to measure is
    the process boundary, which is also where the shard dies - windows_shard.py runs the suite
    in a child - so the probe crashes a child of its own and reads its exit code.
    """
    if sys.platform != "win32":
        print(f"dump probe: {WINDOWS_ONLY}")
        return 2
    print("dump probe: starting a child that dies of an access violation", flush=True)
    done = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--sigsegv"], check=False)
    code = done.returncode & 0xFFFFFFFF
    print(f"dump probe: the child exited with 0x{code:08x}")
    if code != 0xC0000005:
        print("dump probe: that is not the fault's own code, so this measured something else")
        return 2
    return 0


def check(folder: Path, wait_s: float) -> int:
    """Whether a dump appeared, in the folder the registry key names."""
    deadline = time.monotonic() + wait_s
    while True:
        dumps = sorted(folder.glob("*.dmp")) if folder.is_dir() else []
        if dumps:
            for dump in dumps:
                print(f"dump probe: {dump.name} is {dump.stat().st_size} bytes")
            return 0
        if time.monotonic() >= deadline:
            print(
                f"dump probe: no dump in {folder} after {wait_s:g}s. LocalDumps is configured and "
                "the folder is the one it names, so this runner does not write a dump for a fault "
                "on a native thread. A death with no dump therefore says nothing about whether "
                "there was a native frame."
            )
            return 1
        time.sleep(1.0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--die", action="store_true", help="start a child that dies of an access violation")
    parser.add_argument("--sigsegv", action="store_true", help="die here, in native code")
    parser.add_argument("--check", type=Path, help="say whether a dump appeared in this folder")
    parser.add_argument("--wait", type=float, default=30.0, help="seconds to wait for the dump")
    args = parser.parse_args(argv)
    if args.sigsegv:
        return sigsegv()
    if args.die:
        return die()
    if args.check is not None:
        return check(args.check, args.wait)
    parser.error("one of --die or --check is required")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
