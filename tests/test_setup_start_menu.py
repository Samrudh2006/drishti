"""The packaged Start entry opens Setup without trying to start a second client."""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.client import __main__ as entry
from drishti.client import instance, panel, setup
from drishti.config import Config


def test_the_install_finish_and_default_start_shortcut_open_setup() -> None:
    installer = (Path(__file__).resolve().parents[1] / "packaging" / "drishti-installer.iss").read_text(
        encoding="utf-8"
    )
    start_link = next(line for line in installer.splitlines() if line.startswith('Name: "{group}\\{#AppName}"'))
    finish = next(line for line in installer.splitlines() if line.startswith('Filename: "{app}\\{#AppExe}";'))
    signin = next(line for line in installer.splitlines() if line.startswith("Root: HKCU"))
    assert 'Parameters: "--setup"' in start_link and 'Parameters: "--setup"' in finish
    assert "--setup" not in signin


def test_second_start_request_is_consumed_once_and_becomes_stale(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "show-setup.request"
    monkeypatch.setattr(instance, "setup_request", lambda: path)
    monkeypatch.setattr(entry, "_already_running", lambda: True)
    assert entry._main_locked(["--setup"]) == 0
    when_written = path.stat().st_mtime
    assert instance.take_setup_request(now=lambda: when_written + 1)
    assert not instance.take_setup_request(now=lambda: when_written + 2)
    assert instance.request_setup()
    assert not instance.take_setup_request(now=lambda: path.stat().st_mtime + 61)
    assert not path.exists()


def test_the_native_renderer_reports_the_loaded_local_page_on_its_main_thread() -> None:
    page = setup.SetupServer(cfg=Config(), pieces=lambda: [])
    url = page.start()
    calls: list[object] = []

    class Loaded:
        callback: Any = None

        def __iadd__(self, callback: Any) -> Loaded:
            self.callback = callback
            return self

    loaded = Loaded()

    def create(title: str, path: str, **size: int) -> Any:
        calls.extend((title, path, size))
        return SimpleNamespace(events=SimpleNamespace(loaded=loaded))

    def start(**config: Any) -> None:
        assert threading.current_thread() is threading.main_thread()
        loaded.callback()

    try:
        assert panel.run_window(url, webview=SimpleNamespace(create_window=create, start=start)) == 0
        assert page.native_panel_loaded.is_set()
        assert calls[:2] == [panel.TITLE, url]
        assert panel.run_window("https://example.invalid/", webview=None) == 2
    finally:
        page.stop()


def test_a_child_that_exits_without_loading_never_counts_as_a_ready_panel(monkeypatch: pytest.MonkeyPatch) -> None:
    forms: list[list[str]] = []

    def spawn(argv: list[str], **options: Any) -> Any:
        forms.append(argv)
        return SimpleNamespace(poll=lambda: 1)

    monkeypatch.setattr(panel.subprocess, "Popen", spawn)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert panel.open_panel("http://127.0.0.1:51285/s/tok/", loaded=threading.Event()) is None
    assert forms == [[sys.executable, panel.WINDOW_FLAG, "http://127.0.0.1:51285/s/tok/"]]
