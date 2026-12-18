"""The setup panel: our own window, and a fallback that is only a fallback.

Pressing the floating icon on a fresh install has to open setup in a window of ours, not a
tab. `client/panel.py` wraps WebView2 through `pywebview` around the loopback page the
client already serves - the page is not re-implemented and the server does not change.

Both failures have to be survivable, because a press that does nothing is worse than a tab:
a build without `pywebview`, and a machine with the module and no WebView2 runtime. Each
comes back as None with a sentence, and the caller opens the page as it did before.

Nothing here draws a window: `create` and `start` are injected, so what is tested is the
decision - whether a panel is claimed, what it is given, and what happens when it cannot
start. A real window is the runner's business.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.client import panel as panel_module


class FakeWindow:
    def __init__(self) -> None:
        self.destroyed = 0

    def destroy(self) -> None:
        self.destroyed += 1


class Calls:
    def __init__(self, fail: Exception | None = None) -> None:
        self.created: list[tuple[Any, ...]] = []
        self.started = 0
        self.fail = fail

    def create(self, *args: Any, **kwargs: Any) -> FakeWindow:
        if self.fail is not None:
            raise self.fail
        self.created.append((*args, kwargs))
        return FakeWindow()

    def start(self, *args: Any, **kwargs: Any) -> None:
        self.started += 1


def test_the_panel_is_our_window_with_the_page_loaded_into_it() -> None:
    calls = Calls()
    made = panel_module.Panel(create=calls.create, start=calls.start, thread=_immediate())
    assert made.open("http://127.0.0.1:51285/s/tok/") is True
    title, url = calls.created[0][0], calls.created[0][1]
    assert title == panel_module.TITLE == "Drishti: first run"
    assert url == "http://127.0.0.1:51285/s/tok/", "the page's own URL, not the shell"
    assert calls.started == 1


def test_a_build_without_pywebview_returns_none_so_the_caller_can_fall_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(*args: Any, **kwargs: Any) -> Any:
        raise ImportError("no webview here")

    made = panel_module.Panel(create=None, start=None)
    monkeypatch.setattr(panel_module.Panel, "_run", lambda self, start: None)
    # No create/start given, and the import cannot succeed on this box: the answer is a
    # sentence and False, never an exception out of a press.
    monkeypatch.setitem(__import__("sys").modules, "webview", None)
    assert made.open("http://127.0.0.1:1/s/t/") is False
    assert "cannot start" in made.error


def test_a_window_that_cannot_be_made_is_a_sentence_not_a_crash() -> None:
    calls = Calls(fail=RuntimeError("no runtime"))
    made = panel_module.Panel(create=calls.create, start=calls.start, thread=_immediate())
    assert made.open("http://127.0.0.1:1/s/t/") is False
    assert "could not be made" in made.error and "no runtime" in made.error
    assert calls.started == 0


def test_open_panel_is_none_when_the_panel_cannot_open() -> None:
    class Broken:
        error = ""

        def open(self, url: str) -> bool:
            self.error = "nope"
            return False

    assert panel_module.open_panel("http://127.0.0.1:1/s/t/", panel=Broken()) is None  # type: ignore[arg-type]


def test_open_panel_is_the_panel_when_it_opens() -> None:
    calls = Calls()
    made = panel_module.Panel(create=calls.create, start=calls.start, thread=_immediate())
    assert panel_module.open_panel("http://127.0.0.1:1/s/t/", panel=made) is made


def test_closing_destroys_the_window_once_and_a_second_close_is_harmless() -> None:
    calls = Calls()
    made = panel_module.Panel(create=calls.create, start=calls.start, thread=_immediate())
    made.open("http://127.0.0.1:1/s/t/")
    window = made._window
    made.close()
    made.close()
    assert window.destroyed == 1


def test_a_panel_that_fails_while_running_says_so() -> None:
    def start() -> None:
        raise RuntimeError("the runtime went away")

    calls = Calls()
    made = panel_module.Panel(create=calls.create, start=start, thread=_immediate())
    made.open("http://127.0.0.1:1/s/t/")
    assert "closed with an error" in made.error


class _Immediate:
    """A thread that runs its target at once, so a test does not wait on one."""

    def __init__(self, target: Any = None, args: tuple[Any, ...] = (), daemon: bool = False) -> None:
        self._target = target
        self._args = args

    def start(self) -> None:
        if self._target is not None:
            self._target(*self._args)


def _immediate() -> Any:
    """The thread factory the panel takes: a callable that returns the runner."""
    return _Immediate
