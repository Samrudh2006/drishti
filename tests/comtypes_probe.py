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


def _apartment() -> dict[str, int | str]:
    if sys.platform != "win32":
        return {"state": "not_windows"}
    try:
        import ctypes

        dll = ctypes.WinDLL("combase", use_last_error=True)  # type: ignore[attr-defined]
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
