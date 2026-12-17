"""The two Win32 helpers, pinned where they can be pinned off Windows.

`tests/test_engine_clock.py` pins the tag and that asking for DPI awareness off
Windows does nothing. Everything else in `_win32.py` is the fallback path: Windows 10
1703 and later answer to per-monitor v2, older builds only to v1, and a host that has
already chosen a DPI mode rejects a change. That path decides whether a screenshot's
coordinates are physical pixels or a scaled lie, and it has never been run in a test.

The platform and the two DLLs are faked here, so what is pinned is the order of the
attempts, what each answer means, and the one case that has to fail loudly instead of
carrying on with the wrong coordinates.
"""

from __future__ import annotations

import sys

import pytest

from drishti import _win32


class FakeFunction:
    def __init__(self, answer: int, record: dict[str, object] | None = None, value: int = 0) -> None:
        self.answer = answer
        self.record = record
        self.value = value

    def __call__(self, *args: object) -> int:
        if self.record is not None:
            self.record["called"] = self.record.get("called", 0) + 1
            self.record["args"] = args
        return self.answer


class FakeLibrary:
    def __init__(self, **functions: object) -> None:
        for name, function in functions.items():
            setattr(self, name, function)


@pytest.fixture()
def windows(monkeypatch: pytest.MonkeyPatch):
    """The module on a fake win32, with the once-only flag reset."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(_win32, "_DPI_AWARE", False)

    def fake_windll(name: str, **kwargs: object) -> FakeLibrary:
        return fake_windll.libraries[name]  # type: ignore[attr-defined]

    fake_windll.libraries = {}  # type: ignore[attr-defined]
    monkeypatch.setattr(_win32.ctypes, "WinDLL", fake_windll, raising=False)
    return fake_windll


def test_the_tag_our_injected_events_carry_is_this_number() -> None:
    assert _win32.OUR_TAG == 0x05C7D1FE
    assert isinstance(_win32.OUR_TAG, int)


def test_off_windows_asking_for_dpi_awareness_does_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_win32, "_DPI_AWARE", False)
    monkeypatch.setattr(sys, "platform", "linux")
    _win32.ensure_dpi_aware()
    assert _win32._DPI_AWARE is False


def test_the_newer_context_is_tried_first_and_settles_it(windows) -> None:
    record: dict[str, object] = {}
    windows.libraries["user32"] = FakeLibrary(SetProcessDpiAwarenessContext=FakeFunction(1, record))
    windows.libraries["shcore"] = FakeLibrary()  # must not be reached
    _win32.ensure_dpi_aware()
    assert record["called"] == 1
    assert _win32._DPI_AWARE is True


def test_an_older_build_falls_back_to_v1(windows) -> None:
    record: dict[str, object] = {}
    windows.libraries["user32"] = FakeLibrary()  # no SetProcessDpiAwarenessContext at all
    windows.libraries["shcore"] = FakeLibrary(SetProcessDpiAwareness=FakeFunction(0, record))
    _win32.ensure_dpi_aware()
    assert record["args"] == (2,), "per-monitor is two"
    assert _win32._DPI_AWARE is True


def test_a_rejected_v1_change_is_accepted_when_the_host_is_already_per_monitor(windows) -> None:
    """Windows refuses a change when a mode is already set. If the mode is the one
    we wanted, that is success, not a failure."""
    record: dict[str, object] = {}
    windows.libraries["user32"] = FakeLibrary(SetProcessDpiAwarenessContext=FakeFunction(0))

    def get_awareness(handle: object, out: object) -> int:
        record["got"] = True
        out._obj.value = 2  # type: ignore[attr-defined]
        return 0

    windows.libraries["shcore"] = FakeLibrary(
        SetProcessDpiAwareness=FakeFunction(1),
        GetProcessDpiAwareness=get_awareness,
    )
    _win32.ensure_dpi_aware()
    assert record.get("got") is True
    assert _win32._DPI_AWARE is True


def test_a_rejected_v1_change_with_another_mode_in_force_fails_loudly(windows) -> None:
    windows.libraries["user32"] = FakeLibrary(SetProcessDpiAwarenessContext=FakeFunction(0))

    def get_awareness(handle: object, out: object) -> int:
        out._obj.value = 0  # type: ignore[attr-defined]
        return 0

    windows.libraries["shcore"] = FakeLibrary(
        SetProcessDpiAwareness=FakeFunction(1),
        GetProcessDpiAwareness=get_awareness,
    )
    with pytest.raises(RuntimeError, match="Per-monitor DPI awareness unavailable"):
        _win32.ensure_dpi_aware()
    assert _win32._DPI_AWARE is False, "a failure does not leave the flag set"


def test_a_failed_query_also_fails_loudly(windows) -> None:
    windows.libraries["user32"] = FakeLibrary(SetProcessDpiAwarenessContext=FakeFunction(0))
    windows.libraries["shcore"] = FakeLibrary(
        SetProcessDpiAwareness=FakeFunction(1),
        GetProcessDpiAwareness=FakeFunction(1),
    )
    with pytest.raises(RuntimeError, match="fresh Python process"):
        _win32.ensure_dpi_aware()


def test_it_is_done_once(windows) -> None:
    record: dict[str, object] = {}
    windows.libraries["user32"] = FakeLibrary(SetProcessDpiAwarenessContext=FakeFunction(1, record))
    _win32.ensure_dpi_aware()
    _win32.ensure_dpi_aware()
    assert record["called"] == 1, "the second call must not touch the DLLs again"
