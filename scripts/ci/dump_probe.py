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
import sys
import time
from pathlib import Path

WINDOWS_ONLY = "the dump mechanism is Windows Error Reporting's, so this needs Windows"


def die() -> int:
    """Raise an access violation on a thread CreateThread made, and do not come back."""
    if sys.platform != "win32":
        print(f"dump probe: {WINDOWS_ONLY}")
        return 2
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    thread_proc = ctypes.WINFUNCTYPE(wintypes.DWORD, ctypes.c_void_p)  # type: ignore[attr-defined]

    def body(_param: int) -> int:
        print("dump probe: inside the native thread's callback, about to fault inside native code", flush=True)
        # Three earlier attempts were translated into Python exceptions and the callback
        # returned: a NULL write through a ctypes pointer, ctypes.memmove, and a call to address
        # zero. ctypes catches a structured exception raised inside anything it calls and raises
        # OSError instead, so a real access violation cannot be staged from Python at all - which
        # is itself the answer to one question about the shard: a fault inside a ctypes callback
        # would have been translated, so the shard's death is not in one.
        #
        # What is left is the path WER actually keys on: an unhandled exception raised on a
        # native thread, with the fault's own code. RaiseException is native, the thread is one
        # CreateThread made, and nothing in Python sees it.
        kernel32.RaiseException.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        kernel32.RaiseException(0xC0000005, 0, 0, None)
        return 0

    # Held in a local that outlives the wait: a trampoline freed while the thread is still
    # inside it would be a second, unrelated way to die, and this probe is about the dump.
    proc = thread_proc(body)
    kernel32.CreateThread.argtypes = [ctypes.c_void_p, ctypes.c_size_t, thread_proc, ctypes.c_void_p,
                                      wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CreateThread.restype = wintypes.HANDLE
    thread_id = wintypes.DWORD()
    handle = kernel32.CreateThread(None, 0, proc, None, 0, ctypes.byref(thread_id))
    if not handle:
        print(f"dump probe: CreateThread failed, error {ctypes.get_last_error()}")  # type: ignore[attr-defined]
        return 2
    print(f"dump probe: native thread {thread_id.value} started; waiting for it to fault", flush=True)
    kernel32.WaitForSingleObject(handle, 30_000)
    print("dump probe: the thread returned without faulting, which is a bug in the probe")
    return 2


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
    parser.add_argument("--die", action="store_true", help="crash this process on a native thread")
    parser.add_argument("--check", type=Path, help="say whether a dump appeared in this folder")
    parser.add_argument("--wait", type=float, default=30.0, help="seconds to wait for the dump")
    args = parser.parse_args(argv)
    if args.die:
        return die()
    if args.check is not None:
        return check(args.check, args.wait)
    parser.error("one of --die or --check is required")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
