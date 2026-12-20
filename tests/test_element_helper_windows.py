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

import importlib.util
import json
import os
import sys
import time

import pytest

pytestmark = pytest.mark.windows

TITLE = "drishti-element-helper-probe"

# The probe is a window whose controls Windows *names*. The first version of this file
# used tkinter, and that made the test unable to prove what it claims: Tk 8.6 implements
# no MSAA and no UI Automation provider at all (no WM_GETOBJECT, no IAccessible in
# win/tkWinX.c or win/tkWinWindow.c), so every Tk widget is in the tree with a correct box
# and an empty Name, AutomationId and HelpText. A Tk window can never answer "Save" for
# any client, and a test that asked it to was measuring the toolkit, not the walk.
#
# This one is WinForms through PowerShell: the shipped Windows runtime, a real window in
# another process, and controls whose Text Windows publishes as the accessibility name.
APP = r'''
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$form = New-Object System.Windows.Forms.Form
$form.Text = 'drishti-element-helper-probe'
$form.Width = 320
$form.Height = 220
$form.StartPosition = 'Manual'
$form.Left = 240
$form.Top = 160

# Four controls are added before the button on purpose: the named control is the SIXTH
# child of the window. A walk that visits only the first four of a node's children - the
# claim this file answers - would return a table that reads as complete and does not hold
# "Save" at all.
foreach ($index in 1..4) {
    $earlier = New-Object System.Windows.Forms.Label
    $earlier.Text = "row $index"
    $earlier.Location = New-Object System.Drawing.Point(20, (10 * $index))
    $earlier.Width = 200
    $form.Controls.Add($earlier)
}

$button = New-Object System.Windows.Forms.Button
$button.Text = 'Save'
$button.Location = New-Object System.Drawing.Point(20, 60)
$button.Width = 120
$form.Controls.Add($button)

$field = New-Object System.Windows.Forms.TextBox
$field.Location = New-Object System.Drawing.Point(20, 100)
$field.Width = 200
$form.Controls.Add($field)

[void]$form.Show()
$form.Activate()
while ($true) {
    [System.Windows.Forms.Application]::DoEvents()
    Start-Sleep -Milliseconds 100
}
'''

# The same window as before this file was corrected, kept because it is now the case that
# matters most: a toolkit that publishes boxes and no words. It is the regression guard
# for the reader not inventing a name it was never given.
TK_APP = '''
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


def _require_the_uia_client() -> None:
    """The walk needs the optional `uia` client, and a runner without it has proved nothing.

    The package is asked for with `find_spec`, the same question `readiness._has` asks and
    the one `tests/test_structure_cli.py` pins: importing it here would answer something
    else as well, because on a Windows runner the import can raise `RPC_E_CHANGED_MODE`
    when pytest's thread is already in an apartment, and a client that is installed and
    broken would then be reported as a client that is missing.

    A failure and not a skip: the walk is applicable on Windows, and `tests/conftest.py`
    already fails a Windows run for a skipped `windows` test, so a skip here would only
    replace that sentence with a worse one. CI installs the client with
    `pip install -e ".[dev,uia]"`, the same install the gating `windows` job uses.
    """
    if importlib.util.find_spec("uiautomation") is not None:
        return
    pytest.fail(
        "this machine has no UI Automation client installed, so the walk this file exists to "
        'prove could not run. Install it with: pip install -e ".[dev,uia]"',
        pytrace=False,
    )


def _skip_no_desktop(what: str) -> None:
    pytest.skip(
        f"this machine has no Windows desktop, so what could not be proved here is {what}. "
        "The transport half - a helper that dies with a real native fault, the parent surviving it, "
        "the exit code, the restart and the next read - is proved on this machine by "
        "tests/test_element_helper.py"
    )


@pytest.fixture
def probe_window(tmp_path):
    """A real window in another process, whose controls Windows publishes names for."""
    import subprocess

    if sys.platform != "win32":
        _skip_no_desktop("that a real window's controls come back named through the helper")
    _require_the_uia_client()
    script = tmp_path / "helper_probe_window.ps1"
    script.write_text(APP, encoding="utf-8")
    process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
    )
    try:
        # Wait for the window rather than sleeping a guessed time: PowerShell has to load
        # two assemblies and WinForms has to create the handle before UIA can see it.
        from drishti.structure.reader import read_elements
        from drishti.structure.uia_win import UiaUnavailable

        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            try:
                if read_elements(title_contains=TITLE):
                    break
            except UiaUnavailable:
                pass
            time.sleep(0.5)
        yield
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover - a hung fixture
            process.kill()


@pytest.fixture
def tk_probe_window(tmp_path):
    """The toolkit that publishes boxes and no words: the case the reader must not invent for."""
    import subprocess

    if sys.platform != "win32":
        _skip_no_desktop("that a window whose toolkit publishes no names comes back as boxes with none")
    _require_the_uia_client()
    script = tmp_path / "helper_probe_window.py"
    script.write_text(TK_APP, encoding="utf-8")
    process = subprocess.Popen([sys.executable, str(script)])  # noqa: S603 - fixed argv, no shell
    try:
        time.sleep(3.0)
        yield
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_a_toolkit_that_publishes_no_names_is_a_table_of_boxes_and_the_reader_counts_them(
    tk_probe_window, tmp_path
) -> None:
    """Tk 8.6 names nothing, and the reader says how many controls it could not name.

    This is not a claim that the walk works on Tk - it cannot, for any client, because Tk
    8.6 has no accessibility provider to walk. It is the guard on the other half: the
    reader reports the boxes it found and counts the ones with no words, instead of
    inventing a name or letting the caller conclude the control is not on the screen.
    A future Tk that names its widgets (TIP 733 puts MSAA in Tk 9.1) passes this too, and
    the printed table says which toolkit the runner actually had.

    The walk is asked for through the dump and not through `read_elements`, because the
    window lookup runs in the helper on Windows - `tests/test_uia_runs_in_the_helper.py`
    pins that refusal - and the dump is the call that carries the reader's own count of
    nameless controls back across that boundary. `read_elements` returns the table and not
    the number, so this test would otherwise have had to drop the count or keep the walk in
    this process, and the in-process walk is the call that faulted the Windows lane.
    """
    from drishti.structure.elements import tree_from_json
    from drishti.structure.reader_process import ProcessReader

    dumped = tmp_path / "tk.json"
    reader = ProcessReader()
    try:
        summary = reader.dump(str(dumped), TITLE)
    finally:
        reader.close()

    found = tree_from_json(json.loads(dumped.read_text(encoding="utf-8")))
    names = [element.name for element in found]
    print(f"\nTk's table: {len(found)} elements, names {names[:12]}, unnamed {summary['unnamed']}")
    assert found, "the Tk probe window produced no elements at all"
    assert names[0] == TITLE, f"the window itself is not named: {names[:5]}"
    assert summary["unnamed"] == sum(1 for element in found if not element.name), (
        "the reader's count of nameless controls does not match the table it returned"
    )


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

    try:
        found = read_elements(title_contains=TITLE)
        assert found, "the probe window produced no elements through the helper"
        # Save is the sixth child of that window, so this line is also the answer to
        # "does the walk see past the fourth child": a table that stopped at four would
        # read as complete and hold no Save.
        assert any(element.name == "Save" for element in found), [e.name for e in found]
        assert [element.name for element in found].count("Save") == 1, [e.name for e in found]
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
        found = reader.read(reader.window(TITLE))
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
