"""The element table on real Windows, read off a real window.

Everything else about the Windows walk is tested with fake controls, and that file says
what a fake cannot prove: what Windows actually reports. This one asks Windows, because
the product addresses every click and every keystroke by element from this table - if
the table is thin or its numbering moves between reads, the whole thing is thin.

It runs on the Windows runner and nowhere else, and it prints the numbers it found so
the log carries them: how many elements, which names, and whether two reads of the same
unchanged window agree.
"""

from __future__ import annotations

import sys
import time

import pytest

from tests.uia_client import require_client

pytestmark = [
    pytest.mark.windows,
    pytest.mark.skipif(
        sys.platform != "win32",
        reason="a real Windows window's table comes from UI Automation, which no other desktop has. "
        "tests/test_elements_linux.py proves the Linux table and tests/test_element_helper.py proves "
        "the transport on any machine",
    ),
]

TITLE = "drishti-element-probe"

APP = '''
import tkinter as tk
from tkinter import ttk

root = tk.Tk()
root.title("drishti-element-probe")
root.geometry("320x200+120+120")
frame = ttk.Frame(root)
frame.pack(fill="both", expand=True)
ttk.Label(frame, text="Name").pack()
ttk.Entry(frame).pack()
ttk.Button(frame, text="Save").pack()
ttk.Button(frame, text="Cancel").pack()
root.after(30000, root.destroy)
root.mainloop()
'''


@pytest.fixture
def probe_window(tmp_path):
    import subprocess

    require_client()
    script = tmp_path / "probe_window.py"
    script.write_text(APP, encoding="utf-8")
    process = subprocess.Popen([sys.executable, str(script)])  # noqa: S603 - fixed argv, no shell
    try:
        # The window has to exist before UIA can see it. Poll the reader rather than
        # sleeping a fixed time, and give up rather than hang if it never appears.
        from drishti.structure.uia_win import UiaUnavailable, read_elements

        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            try:
                found = read_elements(title_contains=TITLE)
            except UiaUnavailable:
                # The window is not up yet, or the walk is not working. Both are retried
                # until the deadline and then named by the failure below: a skip here used
                # to say "no UI Automation here" for either, which was true of neither.
                found = []
            if found:
                yield found
                return
            time.sleep(0.5)
        pytest.fail("the probe window never appeared in the element tree")
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_a_real_window_gives_a_table_with_the_controls_it_has(probe_window) -> None:
    elements = probe_window
    names = [element.name for element in elements]
    print(f"\nelements: {len(elements)}")
    print(f"names: {names[:12]}")

    assert len(elements) >= 3, f"a window with a label, an entry and two buttons gave {len(elements)} elements"
    buttons = [element for element in elements if element.role == "button" and element.name in {"Save", "Cancel"}]
    assert {element.name for element in buttons} == {"Save", "Cancel"}, names
    for button in buttons:
        assert button.rect is not None, f"{button.name} has no box, so it cannot be clicked"
        assert button.rect.width > 0 and button.rect.height > 0, f"{button.name} has an empty box"
    entries = [element for element in elements if element.role == "edit"]
    assert entries, "the entry is missing from the table"


def test_two_reads_of_the_same_screen_number_the_same_way(probe_window) -> None:
    """The index is the address a click uses, so it has to be stable between reads."""
    from drishti.structure.uia_win import read_elements

    first = [(element.role, element.name) for element in probe_window]
    second = [(element.role, element.name) for element in read_elements(title_contains=TITLE)]
    print(f"\nfirst read: {len(first)} elements, second read: {len(second)}")
    assert second == first, (
        "two reads of an unchanged window disagree, so an index from one cannot be used on the other: "
        f"{[pair for pair in zip(first, second) if pair[0] != pair[1]][:5]}"
    )
