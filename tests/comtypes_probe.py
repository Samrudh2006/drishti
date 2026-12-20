"""Test-process COM first-import evidence. Load with -p before plugin discovery."""
from __future__ import annotations

import atexit
import json
import os
import sys
import threading
import weakref
from pathlib import Path
from types import ModuleType
from typing import Any

_ENABLED = sys.platform == "win32" or os.environ.get("DRISHTI_COM_PROBE_FORCE") == "1"
_stage: str | None = None
_owner: weakref.ReferenceType[threading.Thread] | None = None
_owner_facts: dict[str, Any] | None = None
_seen = False
_attempt = 0
_previous_run = threading.Thread.run


def _record(event: str, **facts: Any) -> None:
    record = {"event": event, "pid": os.getpid(), **facts}
    path = os.environ.get("DRISHTI_COM_PROBE_FILE")
    if path:
        with Path(path).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=True) + "\n")
            stream.flush()
    print(f"comtypes-probe: {json.dumps(record, ensure_ascii=True)}", file=sys.__stderr__ or sys.stderr, flush=True)


def _thread_facts(thread: threading.Thread) -> dict[str, Any]:
    return {"thread": thread.name, "native_id": thread.native_id, "daemon": thread.daemon}


_COM_BASE: Any = None


def _com_base() -> Any:
    """combase, loaded once for the process.

    `ctypes.WinDLL` loads the library on construction and frees it again when the object is
    dropped, so asking per call loads and unloads combase on every thread exit - and thread
    exit is the exact window the `0x80000003` abort appears in (`_set_tstate_lock` in
    `_bootstrap_inner`, seen in run 6ed728e2's dump). One handle for the process, never
    freed, takes a DLL unload out of that window without changing what is measured.
    """
    global _COM_BASE
    if _COM_BASE is None:
        import ctypes

        _COM_BASE = ctypes.WinDLL("combase", use_last_error=True)  # type: ignore[attr-defined]
    return _COM_BASE


def _apartment() -> dict[str, int | str]:
    if sys.platform != "win32":
        return {"state": "not_windows"}
    try:
        import ctypes

        dll = _com_base()
        query = dll.CoGetApartmentType
        query.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
        query.restype = ctypes.c_long
        kind, qualifier = ctypes.c_int(), ctypes.c_int()
        hr = int(query(ctypes.byref(kind), ctypes.byref(qualifier))) & 0xFFFFFFFF
    except (AttributeError, OSError) as exc:
        return {"state": f"unavailable: {type(exc).__name__}"}
    if hr == 0x800401F0:  # CO_E_NOTINITIALIZED
        return {"state": "not_initialized"}
    if hr != 0:
        return {"state": f"unknown: 0x{hr:08x}"}
    return {"state": "initialized", "kind": kind.value, "qualifier": qualifier.value}


class _Probe:
    def find_spec(self, fullname: str, path: object = None, target: ModuleType | None = None) -> None:
        global _attempt, _owner, _owner_facts, _seen
        if fullname == "comtypes":
            _attempt += 1
            _seen = True
            thread = threading.current_thread()
            _owner = weakref.ref(thread)
            _owner_facts = _thread_facts(thread)
            _record("import_attempt", attempt=_attempt, stage=_stage, **_thread_facts(thread), apartment_before=_apartment())
        return None


def _tell_the_line(fact: str, state: object) -> None:
    """Feed the product-side atexit line, so the three samples print as one sentence."""
    from drishti.client import comthread

    comthread.FIRST.setdefault(fact, str(state))


def _run(thread: threading.Thread) -> None:
    try:
        _previous_run(thread)
    finally:
        if _owner is not None and _owner() is thread:
            sample = _apartment()
            _tell_the_line("apartment_as_the_body_exits", sample.get("state"))
            _record("owner_run_exit", **_thread_facts(thread), module_loaded="comtypes" in sys.modules, apartment_at_run_exit=sample)


def install(stage: str) -> None:
    global _stage, _seen
    if not _ENABLED:
        return
    if _stage is None:
        _stage = stage
        atexit.register(_report_process_exit)
        # Before any COM work: the exception that kills a run will not wait for the probe to
        # be ready, and a handler installed after the fault never sees it.
        watching = watch_exceptions() if seh_wanted() else False
        _record(
            "exception_watch",
            installed=watching,
            requested=seh_wanted(),
            env=_SEH_ENV,
            skipped_hex=f"0x{_SEH_SKIPPED:08X}",
            limit=_SEH_LIMIT,
        )
        from drishti.client import comthread

        if "comtypes" in sys.modules:
            _seen = True
            _record("preloaded", before=stage, importer="unknown; already loaded before observer")
        else:
            comthread.watch()
            sys.meta_path.insert(0, _Probe())
            threading.Thread.run = _run  # type: ignore[method-assign]
    elif stage == "conftest" and "comtypes" in sys.modules:
        _record("preloaded_at_conftest", observed_importer=_owner_facts)


def report_session_end() -> None:
    if _stage is None:
        return
    thread = _owner() if _owner is not None else None
    if thread is threading.current_thread():
        _record("owner_session_end", **_thread_facts(thread), apartment_at_session_end=_apartment())
    elif _owner_facts is not None:
        _record("owner_status_at_session_end", **_owner_facts, alive=thread is not None and thread.is_alive())
    else:
        _record("session_end", import_observed=_seen, module_loaded="comtypes" in sys.modules)


def _report_process_exit() -> None:
    # Registered before an observed comtypes import: normal Python atexit LIFO
    # reaches this after its shutdown callback. Missing after a crash is unknown.
    thread = threading.current_thread()
    _record("process_exit", **_thread_facts(thread), observed_importer=_owner_facts,
            module_loaded="comtypes" in sys.modules, apartment_at_atexit=_apartment())

# ---- every exception, including the ones faulthandler is built to ignore ---------------
#
# `faulthandler` prints nothing at all for a code whose top bit is clear, or for 0xE06D7363
# (MSVC C++) and 0xE0434352 (CLR), because those are not errors as far as it is concerned.
# A run that dies with no line therefore cannot be told apart from a run that was killed.
# A vectored exception handler sees every exception before any other handler, so this one
# names the code and the address for anything the process is asked to handle - and, because
# it always continues the search, it changes nothing about what happens next.

# ---- arming it, and why it is off by default ------------------------------------------
#
# `DRISHTI_SEH_PROBE=1` arms it. Unset, nothing is installed and no line is ever written.
#
# Off by default because the handler is a Python callback: on a thread that has never held
# Python state, ctypes has to take the GIL to call it, and if a Python thread holds the GIL
# while it is blocked in a COM call, that deadlocks. A deadlock does not fail a step, it
# hangs the step until the job times out - and the `windows` job is the gate on the build.
#
# To arm it for one run, without touching a workflow:
#   1. branch from the commit you want to measure.
#   2. in `seh_wanted` below, replace the body with `return True`. One line, nothing else.
#   3. push the branch. The `windows` job is the one to read; 312 and 313 run the same suite.
#   4. grep the job log for `seh-probe:`. Each line is one exception: `n=` counts them,
#      `code=` and `address=` name it, and the last line before the log stops is the fault.
#   5. delete the branch. The default comes back with it, and nothing reached main.
#
# If the run hangs instead of logging, that IS the GIL answer, not a failed experiment: kill
# the run, keep the branch, and stop there. Do not add a fourth instrument.
_SEH_ENV = "DRISHTI_SEH_PROBE"
_SEH_SKIPPED = 0x406D1388  # thread naming: raised once per named thread, pure noise
_SEH_LIMIT = 500  # a run that throws benignly in a loop must not drown the log
_SEH_CONTINUE_SEARCH = 0  # what a vectored handler returns to say "not mine"
_seh_lines = 0
_seh_inside = False
_seh_callback: Any = None


def _seh_line(number: int, code: int, address: int, parameters: list[int]) -> bytes:
    """One line per exception: small, single-line, and written without a buffer."""
    shown = " ".join(f"0x{value:X}" for value in parameters)
    return (
        f"seh-probe: pid={os.getpid()} n={number} code=0x{code:08X} address=0x{address:016X}"
        f" params={len(parameters)} [{shown}]\n"
    ).encode("ascii", "replace")


def _seh_log_fd() -> int:
    """The descriptor the suite armed the fault dump on, or fd 2 when there is none."""
    try:
        from tests import fault_dump

        fd = fault_dump.armed_fd()
    except (ImportError, AttributeError):
        # Landed before the suite's own arming, or without it: fd 2 is still the runner's
        # when nothing has captured it, so the line is written there rather than lost.
        fd = None
    return 2 if fd is None else fd


def _seh_handler(pointers: Any) -> int:
    """Name the exception and hand it on untouched.

    Re-entrant calls return immediately: this runs while the process is already in trouble,
    and formatting a line allocates, which can raise the very exception being reported.
    Nothing raised in here may reach ctypes either - a Python callback that raises returns
    0 from ctypes, which would look like "not mine" after having said nothing at all.
    """
    global _seh_lines, _seh_inside
    if _seh_inside:
        return _SEH_CONTINUE_SEARCH
    _seh_inside = True
    try:
        record = pointers.contents.ExceptionRecord.contents
        code = int(record.ExceptionCode)
        if code == _SEH_SKIPPED or _seh_lines >= _SEH_LIMIT:
            return _SEH_CONTINUE_SEARCH
        _seh_lines += 1
        count = min(int(record.NumberParameters), 15)
        parameters = [int(record.ExceptionInformation[index]) for index in range(count)]
        line = _seh_line(_seh_lines, code, int(record.ExceptionAddress or 0), parameters)
        try:
            os.write(_seh_log_fd(), line)
        except OSError:
            pass
    except BaseException:  # a handler that raises is worse than one that stays quiet
        pass
    finally:
        _seh_inside = False
    return _SEH_CONTINUE_SEARCH


def seh_wanted() -> bool:
    """Whether this run asked for the exception watch. Off unless `DRISHTI_SEH_PROBE=1`."""
    return os.environ.get(_SEH_ENV) == "1"


def watch_exceptions() -> bool:
    """Install the handler first, so it runs before anything else can consume an exception.

    `1` means "first": the handler goes to the front of the vectored list, ahead of the
    handlers installed later and ahead of every frame-based `__try`/`__except`. Returns
    whether it is installed, so a run can record whether the instrument was on.
    """
    global _seh_callback
    if sys.platform != "win32":
        return False
    if _seh_callback is not None:
        return True
    try:
        import ctypes

        class _ExceptionRecord(ctypes.Structure):
            _fields_ = [
                ("ExceptionCode", ctypes.c_uint32),
                ("ExceptionFlags", ctypes.c_uint32),
                ("ExceptionRecord", ctypes.c_void_p),
                ("ExceptionAddress", ctypes.c_void_p),
                ("NumberParameters", ctypes.c_uint32),
                ("ExceptionInformation", ctypes.c_size_t * 15),
            ]

        class _ExceptionPointers(ctypes.Structure):
            _fields_ = [
                ("ExceptionRecord", ctypes.POINTER(_ExceptionRecord)),
                ("ContextRecord", ctypes.c_void_p),
            ]

        signature = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.POINTER(_ExceptionPointers))  # type: ignore[attr-defined]
        handler = signature(_seh_handler)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        add = kernel32.AddVectoredExceptionHandler
        add.argtypes = [ctypes.c_ulong, signature]
        add.restype = ctypes.c_void_p
        if not add(1, handler):
            return False
    except (AttributeError, OSError, TypeError, ValueError):
        return False
    _seh_callback = handler
    return True
