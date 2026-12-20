"""Name what a collection finalises, so a bare abort inside one has a suspect.

Loaded with `-p tests.ci_gc_probe` before pytest. It does nothing unless it is asked for:
`DRISHTI_GC_PROBE=1`, or a file at `tests/ci_gc_probe.enabled` naming the CI jobs to probe.

Why this exists. Every stack of the Windows `0x80000003` abort is a collection running
inside thread bookkeeping: `_weakrefset.add` in `Thread.__init__` on the setup server's
own thread (`f994695f`), and `_set_tstate_lock` in `_bootstrap_inner` on a thread that
was just started (`5612ee28`, and again at 11 percent of `6ed728e2`). Four commits
removed the *places* a thread is created and the abort moved each time, so the trigger
point is not the fault. The fault is in what the collection finalises, and a bare
`abort()` with no `Fatal Python error` line means the fault is native: a `tp_dealloc`
that calls into a library, or the heap check around it.

How it answers the question. With `gc.DEBUG_SAVEALL` the collector puts every unreachable
object in `gc.garbage` instead of finalising it, so the collection that used to abort
completes. This plugin writes one line naming the thread, its apartment and the types it
caught, and only after that line is on disk drops them - which is where the finalisers
run. If the fault is in a finaliser, it now happens immediately after a line that names
its type. If the run still raises it with nothing named, the fault is in the collector's
own traversal, which is a different bug with a different owner.

What the journal promises, and what it does not. Every type a collection catches is named
**the first time it is caught**, with the thread and apartment that caught it, and the
type list in a record is never truncated: `types` is the whole list and `types_total` says
how long it is, so a reader can tell a complete list from a short one. What it does not do
is print a census of every collection: once a type has been named it is not named again,
so the journal is a catalogue of types rather than a count of objects. When the journal
passes its byte budget it stops writing and writes a `journal_full` record saying so; the
collector stays in `DEBUG_SAVEALL` and keeps seeing everything, so the omission is stated
rather than silent.

Three endings are distinguishable in the journal, and they are three different bugs:
`session_end` means pytest reached its own end; `atexit` without it means something ended
the session but the interpreter still shut down; neither means the process left through
`os._exit` or was terminated, and nothing Python-level got to speak.

Cost, and what it does not do. It keeps unreachable objects alive until each collection
ends, which is a diagnostic run and not a way to run the suite: objects a test expects a
collection to free are freed a moment later. Nothing is kept after the record: the
collection's objects are dropped as soon as the line is written, so a long run does not
grow.
"""

from __future__ import annotations

import atexit
import gc
import json
import os
import sys
import threading
from collections import Counter
from pathlib import Path
from typing import Any, IO

ENABLED_VARIABLE = "DRISHTI_GC_PROBE"
FILE_VARIABLE = "DRISHTI_GC_PROBE_FILE"
# A file in the tree, because the workflow is the one thing that cannot be changed for
# tonight: a repository push is allowed and a workflow push is not. Present, the probe
# runs on the Windows runner and writes to the job log; absent, nothing happens anywhere.
ENABLE_MARKER = Path(__file__).with_name("ci_gc_probe.enabled")
# The types a native finaliser hides behind. With no journal file, a collection that
# catches one of these is written immediately - the fault lands right after the line that
# names it - and everything else waits in a ring printed at the end, so a 9000-test log
# cannot be flooded by pytest's own garbage.
NATIVE_PREFIXES = ("comtypes", "_ctypes", "ctypes", "_tkinter", "tkinter", "uiautomation",
                   "win32", "pywintypes", "_overlapped", "_asyncio", "sounddevice", "_sounddevice")
RING = 20
# Big enough for the whole catalogue of a suite this size, small enough that a run cannot
# fill a disk. Passing it stops the writing, not the seeing.
JOURNAL_BUDGET_BYTES = 8 * 1024 * 1024

_stream: IO[str] | None = None
_ring: list[dict[str, Any]] = []
_seen_types: Counter[str] = Counter()
_collections = 0
_written_bytes = 0
_journal_full = False
_installed = False
_previous_debug: int | None = None


def _type_name(value: object) -> str:
    kind = type(value)
    module = getattr(kind, "__module__", "") or ""
    name = getattr(kind, "__qualname__", None) or getattr(kind, "__name__", "?")
    return f"{module}.{name}" if module and module != "builtins" else str(name)


def _write(record: dict[str, Any]) -> None:
    global _stream, _written_bytes
    if _stream is None:
        path = os.environ.get(FILE_VARIABLE)
        if path:
            _stream = Path(path).open("a", encoding="utf-8")
        else:
            _stream = sys.stderr
    line = json.dumps(record, ensure_ascii=True)
    _stream.write(line + "\n")
    _stream.flush()
    _written_bytes += len(line) + 1


def _apartment() -> str:
    """The collecting thread's COM apartment, which is the column a COM fault shows up in.

    A `Release` during a collection runs on whichever thread triggered it. If that thread
    has no apartment, the record says `none` beside the types, and a line like that
    immediately before an abort is the difference between a guess about COM and a fact
    about it. Asked through the product's own instrument, so the answer is the one the
    product's log uses; on anything but Windows it says so and costs a string.
    """
    try:
        from drishti.client.comthread import apartment_state

        return apartment_state()
    except Exception:  # the measurement must never be the thing that fails
        return "unknown"


def _names_a_native_finaliser(counts: Counter[str]) -> bool:
    """Whether a collection caught an object whose finaliser is native code."""
    return any(name.startswith(NATIVE_PREFIXES) for name in counts)


def _on_collection(phase: str, info: dict[str, Any]) -> None:
    """After a collection: name what it caught, then let the finalisers run."""
    global _collections, _journal_full
    if phase != "stop":
        return
    caught = gc.garbage
    if not caught:
        return
    _collections += 1
    names = Counter(_type_name(item) for item in caught)
    fresh = sorted(name for name in names if name not in _seen_types)
    _seen_types.update(names)
    record = {
        "collection": _collections,
        "generation": info.get("generation"),
        "thread": threading.current_thread().name,
        "apartment": _apartment(),
        "collected": info.get("collected"),
        "caught": len(caught),
        # The whole list, never a slice: a short list that looks complete is the same
        # lie as an element table that drops controls. `types_total` makes it checkable.
        "types": names.most_common(),
        "types_total": len(names),
        "new_types": fresh,
    }
    native = _names_a_native_finaliser(names)
    if os.environ.get(FILE_VARIABLE):
        if not _journal_full and (fresh or native):
            _write(record)
            if _written_bytes > JOURNAL_BUDGET_BYTES:
                _journal_full = True
                _write({"journal_full": True, "collections": _collections, "types_seen": len(_seen_types)})
    elif native:
        _write(record)
    else:
        _ring.append(record)
        del _ring[:-RING]
    del caught[:]


def _at_exit() -> None:
    """Say the interpreter reached its own shutdown, which a hard exit takes away."""
    if _installed:
        _write({"atexit": True, "collections": _collections, "journal_full": _journal_full,
                "types_seen": _seen_types.most_common()})


def wanted() -> bool:
    """Whether this process should probe: asked for, or a Windows CI run with the marker.

    The variable is for a workflow that can be edited. The marker file is for a night when
    the workflow cannot be: it is a normal push, it turns the probe on for the Windows
    runner only, and deleting the file turns it off again in the next commit.
    """
    if os.environ.get(ENABLED_VARIABLE):
        return True
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_OS") != "Windows":
        return False
    if not ENABLE_MARKER.is_file():
        return False
    # The file names the jobs to probe, one per line. Empty means every Windows job, which
    # is rarely what anyone wants: the gate is the run that has to stay a gate, and the
    # tracking job is where a diagnostic belongs.
    wanted_jobs = {line.strip() for line in ENABLE_MARKER.read_text(encoding="utf-8").splitlines() if line.strip()}
    return not wanted_jobs or os.environ.get("GITHUB_JOB", "") in wanted_jobs


def install(path: str | None = None) -> bool:
    """Start naming collections. False when the probe is not asked for."""
    global _installed, _previous_debug
    if _installed:
        return True
    if not wanted():
        return False
    if path:
        os.environ[FILE_VARIABLE] = path
    _previous_debug = gc.get_debug()
    gc.set_debug(_previous_debug | gc.DEBUG_SAVEALL)
    gc.callbacks.append(_on_collection)
    atexit.register(_at_exit)
    _installed = True
    _write({"installed": True, "pid": os.getpid(), "debug": gc.get_debug()})
    return True


def uninstall() -> None:
    """Put the collector back the way it was found."""
    global _installed, _stream
    if not _installed:
        return
    if _on_collection in gc.callbacks:
        gc.callbacks.remove(_on_collection)
    if _previous_debug is not None:
        gc.set_debug(_previous_debug)
    if _stream is not None and _stream is not sys.stderr:
        _stream.close()
    _stream = None
    _installed = False


def pytest_configure(config: Any) -> None:
    install()


def pytest_sessionfinish(session: Any, exitstatus: int) -> None:
    """Say that the session reached its end, which is the fact a mid-run stop takes away.

    A run that ends at 11 percent with no summary leaves the journal as the only witness,
    and "did the process get here" is the first question about it. The catalogue goes with
    it, so a reader gets every type the run finalised even if the per-collection records
    stopped at the budget.
    """
    if not _installed:
        return
    for record in _ring:
        _write(record)
    _ring.clear()
    _write({"session_end": True, "exitstatus": int(exitstatus), "collections": _collections,
            "journal_full": _journal_full, "types_seen": _seen_types.most_common()})
