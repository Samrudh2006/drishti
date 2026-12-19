"""The real helper, a real window, and a real fault - on the one machine that has one.

The transport is proved on any machine by `tests/test_element_helper.py`, with a scripted
child that dies the way a broken native call dies. What only Windows can prove is the
other half: that the real walk - UI Automation, over a window another process owns - comes
back through the helper as the same table, that the helper is per-monitor DPI aware (an
unaware helper gets virtualised rectangles and every click lands off by the scale factor),
and that a fault inside the real helper is survived by the parent with its exit code.

On a machine that is not Windows this file does not skip quietly: the skip names what it
could not prove and which test proves the half that does not need a desktop.
"""

from __future__ import annotations

import os
import sys
import time

import pytest

pytestmark = pytest.mark.windows

TITLE = "drishti-element-helper-probe"

APP = '''
import tkinter as tk
from tkinter import ttk

root = tk.Tk()
root.title("drishti-element-helper-probe")
root.geometry("320x180+240+160")
ttk.Button(root, text="Save").pack()
ttk.Entry(root).pack()
root.after(60000, root.destroy)
root.mainloop()
'''


@pytest.fixture
def probe_window(tmp_path):
    import subprocess

    script = tmp_path / "helper_probe_window.py"
    script.write_text(APP, encoding="utf-8")
    process = subprocess.Popen([sys.executable, str(script)])  # noqa: S603 - fixed argv, no shell
    try:
        time.sleep(3.0)
        yield
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_the_real_walk_comes_back_through_the_helper(probe_window) -> None:
    """The table the helper returns is the table the in-process reader returned."""
    if sys.platform != "win32":
        pytest.skip(
            "this machine has no Windows desktop, so what could not be proved here is that the real "
            "UI Automation walk of another program's window survives the helper boundary and that the "
            "helper is per-monitor DPI aware. The transport half - a helper that dies with a real native "
            "fault, the parent surviving it, the exit code, the restart and the next read - is proved on "
            "this machine by tests/test_element_helper.py"
        )
    from drishti.structure.reader import close_shared, read_elements
    from drishti.structure.reader_process import ProcessReader
    from drishti.structure.uia_win import UiaUnavailable

    try:
        try:
            found = read_elements(title_contains=TITLE)
        except UiaUnavailable as missing:
            pytest.skip(f"no UI Automation here: {missing}")
        assert found, "the probe window produced no elements through the helper"
        assert any(element.name == "Save" for element in found), [e.name for e in found]
        assert all(element.rect is not None for element in found if element.role == "button")

        # The helper's own DPI awareness, which decides whether those rectangles are in the
        # space the pointer uses. An unaware helper is silently off by the scale factor.
        reader = ProcessReader()
        try:
            ping = reader.ping()
        finally:
            reader.close()
        assert ping.get("dpi_error") in (None, ""), ping
        assert ping.get("dpi") == 2, f"the helper is not per-monitor DPI aware: {ping.get('dpi')}"
    finally:
        close_shared()


def test_a_fault_in_the_real_helper_is_survived_with_its_exit_code(probe_window) -> None:
    """Fault the real helper on purpose, then read the same window again.

    The seam is the environment variable `win_helper` documents: it makes the first read
    die with a genuine access violation inside the helper, which is the fault this whole
    change exists for. What is asserted is the parent's behaviour, not the helper's.
    """
    if sys.platform != "win32":
        pytest.skip(
            "this machine has no Windows desktop, so what could not be proved here is that a real "
            "access violation inside the real helper leaves the parent alive, with the exit code, and "
            "that the next read through a fresh helper returns the window's elements. The transport "
            "half is proved on this machine by tests/test_element_helper.py"
        )
    from drishti.structure.reader_process import ProcessReader, ReaderDied
    from drishti.structure.uia_win import UiaUnavailable
    from drishti.structure.win_helper import FAULT_ENV

    import subprocess

    deaths: list[dict[str, object]] = []
    count = 0

    def spawn(*args, **kwargs):
        nonlocal count
        count += 1
        env = {**os.environ, **(kwargs.pop("env", None) or {})}
        env.pop(FAULT_ENV, None)
        if count == 2:
            env[FAULT_ENV] = "access-violation"
        return subprocess.Popen(*args, env=env, **kwargs)

    reader = ProcessReader(on_death=deaths.append, spawn=spawn)
    try:
        try:
            found = reader.read(reader.window(TITLE))
        except UiaUnavailable as missing:
            pytest.skip(f"no UI Automation here: {missing}")
        assert found, "the probe window produced no elements before the fault"

        # Only a new subprocess can inherit the fault setting. Deliberately
        # replace the healthy child, then let the same reader recover by itself.
        reader.close()
        with pytest.raises(ReaderDied) as died:
            reader.read(reader.window(TITLE))
        assert died.value.exit_code in (0xC0000005, -1073741819), died.value.exit_code
        assert "access violation" in str(died.value)
        assert deaths and deaths[0]["exit_code"] == died.value.exit_code

        # The next step still runs, through a helper started after the death.
        again = reader.read(reader.window(TITLE))
        assert again, "the read after the death returned nothing"
        assert any(element.name == "Save" for element in again), [e.name for e in again]
        assert reader.starts == 3, "expected the original, faulted and recovered helpers"
    finally:
        reader.close()
