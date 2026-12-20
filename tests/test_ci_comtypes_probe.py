"""Canaries for the early pytest COM observer; no native COM is required."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _probe(tmp_path: Path, script: str) -> list[dict[str, Any]]:
    log = tmp_path / "comtypes.jsonl"
    (tmp_path / "comtypes.py").write_text("loaded = True\n", encoding="utf-8")
    (tmp_path / "test_com_probe.py").write_text("def test_noop(): pass\n", encoding="utf-8")
    env = dict(os.environ, DRISHTI_COM_PROBE_FORCE="1", DRISHTI_COM_PROBE_FILE=str(log),
               PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONPATH=os.pathsep.join((str(tmp_path), str(ROOT), str(ROOT / "src"))))
    completed = subprocess.run([sys.executable, "-u", "-c", script, str(tmp_path / "test_com_probe.py")],
                               env=env, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=30, check=False)
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def test_early_plugin_distinguishes_an_import_before_the_probe(tmp_path: Path) -> None:
    events = _probe(tmp_path, '''
import comtypes, pytest, sys
raise SystemExit(pytest.main(['-p','tests.ci_comtypes',sys.argv[1]]))
''')
    # `install()` records `exception_watch` first, unconditionally, so which record comes
    # first is a fact about the probe's own load order and not about the thing this canary
    # is for. The property is that comtypes was ALREADY LOADED when the observer was
    # installed, and that the record says so. Asserting `events[0]` pinned the order and
    # was red on every platform, including the one it was written for.
    preloaded, = (event for event in events if event["event"] == "preloaded")
    assert preloaded["before"] == "early_plugin"
    assert "unknown" in preloaded["importer"]


def test_observer_names_the_importing_worker_and_its_retirement(tmp_path: Path) -> None:
    events = _probe(tmp_path, '''
import threading
from tests import comtypes_probe as probe
probe.install('early_plugin')
def read():
    import comtypes
    assert comtypes.loaded
worker = threading.Thread(target=read, name='owned-worker', daemon=True)
worker.start()
worker.join(5)
probe.install('conftest')
probe.report_session_end()
''')
    # Read by event name rather than by position: this record has grown a field since the
    # test was written and a five-way unpack turned that into `ValueError: too many values
    # to unpack`, which reads as a broken test rather than as a reader that fell behind.
    by_name = {event["event"]: event for event in events}
    first = by_name["import_attempt"]
    retirement = by_name["owner_run_exit"]
    preload = by_name["preloaded_at_conftest"]
    last = by_name["owner_status_at_session_end"]
    process_exit = by_name["process_exit"]
    assert first["event"] == "import_attempt" and first["thread"] == "owned-worker"
    assert retirement["event"] == "owner_run_exit" and retirement["module_loaded"] is True
    assert retirement["native_id"] == first["native_id"]
    assert preload["event"] == "preloaded_at_conftest"
    assert preload["observed_importer"]["thread"] == "owned-worker"
    assert last["event"] == "owner_status_at_session_end" and last["alive"] is False
    assert process_exit["event"] == "process_exit" and process_exit["thread"] == "MainThread"


@pytest.mark.parametrize(("hr", "expected"), [
    (0, {"state": "initialized", "kind": 3, "qualifier": 0}),
    (0x800401F0, {"state": "not_initialized"}),
    (0x80004005, {"state": "unknown: 0x80004005"}),
])
def test_apartment_probe_names_the_native_return(monkeypatch: pytest.MonkeyPatch, hr: int, expected: Any) -> None:
    import ctypes
    from types import SimpleNamespace

    from tests import comtypes_probe

    def query(kind, qualifier):
        kind._obj.value = 3
        qualifier._obj.value = 0
        return hr

    # The combase handle is cached for the life of the process on purpose (see
    # `_com_base`), so the second parametrization was reusing the first one's stub and
    # reporting the first HRESULT for every case. The cache is the right design; a test
    # that swaps the DLL must clear it.
    monkeypatch.setattr(comtypes_probe, "_COM_BASE", None)
    monkeypatch.setattr(comtypes_probe, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_args, **_kw: SimpleNamespace(CoGetApartmentType=query), raising=False)
    assert comtypes_probe._apartment() == expected
