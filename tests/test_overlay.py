"""The indicator must not swallow clicks and must not appear in the frame."""

from __future__ import annotations

import ctypes
from pathlib import Path
import sys

import pytest

from drishti.client import overlay

WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")


def test_the_style_includes_every_bit_it_needs() -> None:
    style = overlay.overlay_style(0)
    assert overlay.has_overlay_style(style)
    assert style & overlay.WS_EX_LAYERED
    assert style & overlay.WS_EX_TRANSPARENT
    assert style & overlay.WS_EX_NOACTIVATE
    assert style & overlay.WS_EX_TOOLWINDOW


def test_existing_style_bits_are_kept() -> None:
    assert overlay.overlay_style(0x00000010) & 0x00000010


def test_a_plain_window_is_not_an_overlay() -> None:
    assert overlay.has_overlay_style(0) is False
    assert overlay.has_overlay_style(overlay.WS_EX_LAYERED) is False


def test_capture_exclusion_is_the_strong_value() -> None:
    # WDA_MONITOR (1) blanks the window instead of removing it; 0x11 is the one that works.
    assert overlay.WDA_EXCLUDEFROMCAPTURE == 0x11
    assert overlay.WDA_EXCLUDEFROMCAPTURE != overlay.WDA_MONITOR


def test_off_windows_it_refuses_instead_of_pretending() -> None:
    if sys.platform == "win32":
        pytest.skip("this is the Windows path")
    with pytest.raises(OSError):
        overlay.apply(1234)
    assert overlay.prepare_tk_window(object()) is None


# If this test skips on a Windows runner because Tcl/Tk is not usable there, the whole
# shard fails - not this test. `tests/conftest.py::pytest_sessionfinish` fails a Windows
# session for any Windows-only skip that is not a stated gap, which is the rule that stops
# a Windows job claiming credit for a test it never ran, and it is right.
#
# So a red shard with 0 failures and 0 errors is this: look for "Can't find a usable
# tk.tcl" in the log. Seen on windows-shard (3) of runs 51783835726 and 51783814875,
# where the suite reported 2324 passed / 65 skipped / 0 failures and pytest returned 1.
# It is the runner image missing Tcl/Tk, not the tree; a rebuild on a runner that has Tk
# passes without a change. Raising this to a stated gap would be the wrong fix - it would
# make the job green while proving nothing about the overlay.
@pytest.mark.windows
@WINDOWS
def test_a_real_window_becomes_click_through_and_uncapturable() -> None:
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        # The same allowance the test below carries, and for the same reason: this Python
        # has no usable Tcl/Tk runtime, so there is no real window to ask. It is a gap in
        # the machine, not in the product, and it is named here so it reads as a skip in
        # the report rather than as a failure of the overlay.
        pytest.skip(f"Tcl/Tk is unavailable here: {exc}"[:200])
    try:
        applied = overlay.prepare_tk_window(root)
        assert applied is not None
        assert applied.click_through is True
        assert applied.excluded is True
    finally:
        root.destroy()


class _FakeUser32:
    """Just enough user32 to watch the affinity a window ends up with."""

    def __init__(self) -> None:
        self.style = 0
        self.affinity = 0
        self.calls: list[int] = []

    def GetWindowLongW(self, _hwnd: int, _index: int) -> int:
        return self.style

    def SetWindowLongW(self, _hwnd: int, _index: int, style: int) -> int:
        self.style = style
        return style

    def SetWindowDisplayAffinity(self, _hwnd: int, affinity: int) -> int:
        self.affinity = affinity
        self.calls.append(affinity)
        return 1


class _FakeWindll:
    def __init__(self, user32: _FakeUser32) -> None:
        self.user32 = user32


def _fake_windows(monkeypatch: pytest.MonkeyPatch) -> _FakeUser32:
    user32 = _FakeUser32()
    monkeypatch.setattr(overlay, "IS_WIN", True)
    monkeypatch.setattr(overlay, "_windll", lambda: _FakeWindll(user32))
    return user32


def test_clearing_the_exclusion_actually_clears_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """A window that was excluded is capturable after `exclude=False`.

    Skipping the call instead of clearing it left the window excluded, so the one
    thing a caller asks for with False did not happen. The affinity is what the
    demo capture depends on, so it is asserted, not inferred from the return value.
    """
    user32 = _fake_windows(monkeypatch)

    excluded = overlay.apply(1234, exclude=True)
    assert excluded.excluded is True
    assert user32.affinity == overlay.WDA_EXCLUDEFROMCAPTURE

    cleared = overlay.apply(1234, exclude=False)
    assert cleared.excluded is False
    assert user32.affinity == overlay.WDA_NONE
    assert user32.calls == [overlay.WDA_EXCLUDEFROMCAPTURE, overlay.WDA_NONE]

    again = overlay.apply(1234, exclude=True)
    assert again.excluded is True
    assert user32.affinity == overlay.WDA_EXCLUDEFROMCAPTURE


def test_the_styles_survive_a_clear(monkeypatch: pytest.MonkeyPatch) -> None:
    user32 = _fake_windows(monkeypatch)
    applied = overlay.apply(1234, exclude=False)
    assert applied.click_through is True
    assert user32.style & overlay.WS_EX_TRANSPARENT


@pytest.mark.windows
@WINDOWS
def test_a_real_excluded_window_reports_itself_capturable_after_a_clear() -> None:
    """The real API, on a real window: GetWindowDisplayAffinity agrees with us."""
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        # Not a product failure: this Python has no usable Tcl/Tk runtime, so there
        # is no real window to ask. Skipped by name, with the reason, so it shows in
        # the report instead of reading as a regression or passing by luck.
        # "is unavailable here" is one of STATED_CAPABILITY's phrases in conftest, and the
        # allowance needs BOTH the name in STATED_GAP_TESTS and one of those phrases in this
        # message. It said "no usable Tcl/Tk on this machine" for weeks, which matched none of
        # them: the allowance was only ever reachable on runners where Tcl/Tk exists and the
        # test does not skip, so it read as an intermittent failure rather than a broken guard.
        pytest.skip(f"Tcl/Tk is unavailable here: {exc}"[:200])
    try:
        applied = overlay.prepare_tk_window(root, exclude=True)
        assert applied is not None and applied.excluded is True
        cleared = overlay.apply(applied.hwnd, exclude=False)
        assert cleared.excluded is False
        reading = ctypes.c_uint(overlay.WDA_EXCLUDEFROMCAPTURE)
        assert overlay._windll().user32.GetWindowDisplayAffinity(applied.hwnd, ctypes.byref(reading))
        assert reading.value == overlay.WDA_NONE
    finally:
        root.destroy()


def test_a_windows_that_refuses_the_strong_exclusion_falls_back_to_blanking(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows 10 before 2004, 8.1 and some remote sessions refuse 0x11.

    The overlay then stayed in the frame with nothing said about it, so the model could
    read our own status text off the screen it was deciding on. WDA_MONITOR still keeps
    the pixels out of the capture, and the result says which mechanism is in force.
    """
    user32 = _fake_windows(monkeypatch)
    real = user32.SetWindowDisplayAffinity

    def refuse_the_strong_one(hwnd: int, affinity: int) -> int:
        if affinity == overlay.WDA_EXCLUDEFROMCAPTURE:
            user32.calls.append(affinity)
            return 0  # refused, as it is on those builds
        return real(hwnd, affinity)

    user32.SetWindowDisplayAffinity = refuse_the_strong_one  # type: ignore[method-assign]

    applied = overlay.apply(1234, exclude=True)
    assert applied.exclusion == "blanked", (
        "the strong exclusion was refused and nothing fell back to the older one, so the "
        f"overlay is still in the frame (exclusion={applied.exclusion!r})"
    )
    assert applied.excluded is True
    assert applied.ok is True
    assert user32.affinity == overlay.WDA_MONITOR


def test_a_windows_that_refuses_both_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    """When nothing works the result must not read as success."""
    user32 = _fake_windows(monkeypatch)

    def refuse(hwnd: int, affinity: int) -> int:
        user32.calls.append(affinity)
        return 0

    user32.SetWindowDisplayAffinity = refuse  # type: ignore[method-assign]
    applied = overlay.apply(1234, exclude=True)
    assert applied.excluded is False
    assert applied.exclusion == "none"
    assert applied.ok is False
    assert user32.calls == [overlay.WDA_EXCLUDEFROMCAPTURE, overlay.WDA_MONITOR]


def test_a_window_that_is_still_in_the_frame_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    """The line a caller logs when the exclusion did not take."""
    user32 = _fake_windows(monkeypatch)

    def refuse(hwnd: int, affinity: int) -> int:
        user32.calls.append(affinity)
        return 0

    user32.SetWindowDisplayAffinity = refuse  # type: ignore[method-assign]
    applied = overlay.apply(1234, exclude=True)
    note = overlay.failure_note(applied, "indicator")
    assert "not out of capture" in note and "indicator" in note, note


def test_a_failed_result_reads_as_a_failure_and_a_good_one_says_nothing() -> None:
    failed = overlay.Applied(hwnd=0, style=0, excluded=False, exclusion="failed: OSError: refused")
    assert "could not be applied" in overlay.failure_note(failed, "indicator")
    good = overlay.Applied(hwnd=1, style=overlay.overlay_style(0), excluded=True)
    assert overlay.failure_note(good, "indicator") == ""
    assert overlay.failure_note(None, "indicator") == ""


def test_a_window_that_could_not_be_prepared_is_a_failed_result_not_a_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """`None` means "does not apply here", so a real failure must not come back as None."""
    monkeypatch.setattr(overlay, "IS_WIN", True)

    class NoWindow:
        def update_idletasks(self) -> None:
            raise RuntimeError("no such window")

    applied = overlay.prepare_tk_window(NoWindow())
    assert applied is not None, "a window that could not be prepared came back as 'not applicable'"
    assert applied.ok is False
    assert applied.exclusion.startswith("failed")
    assert "could not be applied" in overlay.failure_note(applied, "indicator")


def test_the_stated_gap_skip_message_speaks_the_gates_language() -> None:
    """The allowance needs a named test AND a recognised phrase in the message.

    It has been named in conftest's STATED_GAP_TESTS since it was added, and for weeks its
    message said "no usable Tcl/Tk on this machine", which contains none of STATED_CAPABILITY's
    phrases. So the allowance was only reachable on runs where Tcl/Tk exists and the test does
    not skip: the guard read as an intermittent Windows failure rather than a broken allowance.
    This keeps the two halves agreeing, and it fails here rather than in a run.
    """
    # conftest is loaded by pytest, not importable as a module from here, so the phrase list is
    # read the same way the gate reads it: out of the file.
    conftest_source = (Path(__file__).with_name("conftest.py")).read_text(encoding="utf-8")
    phrases = next(
        line for line in conftest_source.splitlines() if line.startswith("STATED_CAPABILITY = ")
    )
    source = Path(__file__).read_text(encoding="utf-8")
    skip = next(line for line in source.splitlines() if "pytest.skip(" in line and "Tcl/Tk" in line)
    assert any(phrase in skip for phrase in phrases), (
        f"the skip message {skip.strip()!r} carries none of the phrases in {phrases}, "
        "so the Tcl/Tk allowance in conftest.STATED_GAP_TESTS can never match it"
    )
