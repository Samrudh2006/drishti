"""The COM library is loaded before the worker thread exists, not inside it.

Three Windows runs on 19 December died with `Windows fatal exception: code 0x80000003`, each
with a collection running on a thread doing first-time work. The third stack put it inside
`ctypes/__init__.py` from `client/desktop.py:75 initialise_com`, which meant `import ctypes`
and `ctypes.WinDLL("ole32")` were running on the desktop worker - a thread started moments
earlier, while other threads were allocating.

The property these tests hold: the library is loaded on the main thread at import, and the
worker's `initialise_com` only asks the already-loaded handle for an apartment.
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any

import pytest

from drishti.client import desktop

SOURCE = Path(desktop.__file__).read_text(encoding="utf-8")


def body_of(name: str) -> str:
    """The source of one function in the module, from its `def` to the next one."""
    text = inspect.getsource(getattr(desktop, name))
    return text


def test_initialise_com_does_not_load_the_library() -> None:
    """A `CDLL` built in this function runs on the worker thread, which is the crash."""
    body = body_of("initialise_com")
    assert "WinDLL" not in body, "the library is loaded inside initialise_com, on the worker thread"
    assert "import ctypes" not in body, "ctypes is imported inside initialise_com, on the worker thread"
    assert "_load_ole32" in body, "initialise_com no longer uses the warmed handle"


def test_the_module_loads_the_library_at_import_on_windows() -> None:
    """The load happens at import, under a platform guard, before any worker exists."""
    tail = SOURCE.rsplit("def initialise_com", 1)[1]
    assert 'if sys.platform == "win32":' in tail, "no import-time load under a win32 guard"
    assert "_load_ole32()" in tail.split('if sys.platform == "win32":', 1)[1], (
        "the win32 guard does not call the loader"
    )


def test_the_warmed_handle_is_what_an_apartment_is_asked_from(monkeypatch: pytest.MonkeyPatch) -> None:
    """`initialise_com` uses the handle, and reports what the platform answered."""

    class Ole:
        def __init__(self) -> None:
            self.asked = 0

        def CoInitializeEx(self, *_args: Any) -> int:
            self.asked += 1
            return 0

    ole = Ole()
    monkeypatch.setattr(desktop, "_OLE32", ole)
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    assert desktop.initialise_com() == 0
    assert ole.asked == 1


def test_a_refusal_is_reported_and_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    """A client with no apartment is still a client."""

    class Ole:
        def CoInitializeEx(self, *_args: Any) -> int:
            raise OSError("no apartment for this thread")

    monkeypatch.setattr(desktop, "_OLE32", Ole())
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    assert desktop.initialise_com() == -1


def test_off_windows_there_is_no_library_and_no_apartment() -> None:
    """The whole path is Windows-only, and says so by doing nothing anywhere else."""
    if desktop.sys.platform == "win32":  # pragma: no cover - the Windows job runs the rest
        pytest.skip("this is the non-Windows behaviour")
    assert desktop._load_ole32() is None
    assert desktop.initialise_com() == desktop.S_OK


def test_closing_an_apartment_does_not_load_the_library() -> None:
    """The pair of `initialise_com` was still building a `CDLL` on a thread that leaves.

    `close_com` ran in the desktop thread's `finally` block and did
    `import ctypes; ctypes.WinDLL("ole32")` there - first-time work, allocating, on a
    thread on its way out. That is the shape of the abort this module has died on, and
    the opening side was fixed without its closing side. Deleting the load fails this.
    """
    body = body_of("close_com")
    assert "WinDLL" not in body, "close_com builds a library on the thread that is leaving"
    assert "import ctypes" not in body, "close_com imports ctypes on the thread that is leaving"
    assert "_OLE32" in body, "close_com no longer uses the warmed handle"


def test_closing_asks_the_warmed_handle(monkeypatch: pytest.MonkeyPatch) -> None:
    """One `CoUninitialize` on the handle that opened the apartment, and no other."""

    class Ole:
        def __init__(self) -> None:
            self.closed = 0

        def CoUninitialize(self) -> None:
            self.closed += 1

    ole = Ole()
    monkeypatch.setattr(desktop, "_OLE32", ole)
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    desktop.close_com()
    assert ole.closed == 1, "closing the apartment did not reach the warmed handle"


def test_closing_with_nothing_open_loads_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """No apartment came through this module, so closing it does no first-time work.

    A load here would be the very thing the fix removes, so the loader is made to fail
    loudly: if `close_com` reaches for it, this test says so instead of loading ole32.
    """

    def refuse() -> Any:
        raise AssertionError("close_com loaded the library instead of closing nothing")

    monkeypatch.setattr(desktop, "_OLE32", None)
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    monkeypatch.setattr(desktop, "_load_ole32", refuse)
    desktop.close_com()
