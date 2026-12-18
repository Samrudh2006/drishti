"""Click a control by its name on a real desktop, three ways.

The claim the product rests on is one sentence: Drishti clicks a control by its name
rather than guessing a pixel. A green unit test proves the matcher; only a real window
proves the reader, the match and the click. This script puts up a WinForms window whose
controls are known by name - a button titled "Accept all", a static label titled the
same, and a button titled "Save" - and then runs the packaged exe three times:

  1. a name that exists: must print the count searched, the element number, its role,
     title and coordinates, and the pointer before and after; must click;
  2. a name that cannot exist: must print the count and the nearest titles, must not
     print a pointer line, and must exit 10;
  3. the tie: "Accept all" is carried by both a button and a static label, and the
     button is the one that must be clicked. This is the case where a wrong click
     would look like a right one.

Exit 0 only when all three did what they say. Anything else is a failure with the
output that showed it.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

WINDOW = r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$form = New-Object System.Windows.Forms.Form
$form.Text = 'Drishti name check'
$form.Width = 560
$form.Height = 400
$label = New-Object System.Windows.Forms.Label
$label.Text = 'Accept all'
# A plain WinForms Label is not always exposed to UI Automation, and a tie that never
# happens cannot exercise the tie-break. AccessibleName puts it in the tree by name.
$label.AccessibleName = 'Accept all'
$label.Location = New-Object System.Drawing.Point(30, 30)
$label.Width = 220
$button = New-Object System.Windows.Forms.Button
$button.Text = 'Accept all'
$button.Location = New-Object System.Drawing.Point(30, 70)
$button.Width = 180
$save = New-Object System.Windows.Forms.Button
$save.Text = 'Save'
$save.Location = New-Object System.Drawing.Point(30, 120)
$save.Width = 180
$form.Controls.Add($label)
$form.Controls.Add($button)
$form.Controls.Add($save)
$form.Add_Shown({ $form.Activate() })
[System.Windows.Forms.Application]::Run($form)
"""


def run(exe: str, name: str, seconds: float = 20.0, extra: str = "") -> tuple[int, str]:
    """One invocation of the packaged client, and everything it said."""
    arguments = [exe, "--seconds", str(seconds)]
    arguments += [extra] if extra else ["--click-name", name]
    out = subprocess.run(
        arguments,
        capture_output=True,
        text=True,
        timeout=seconds + 30,
    )
    return out.returncode, (out.stdout or "") + (out.stderr or "")


def check(condition: bool, words: str, said: str) -> None:
    if not condition:
        print(f"FAIL: {words}")
        print("--- the client said ---")
        print(said)
        raise SystemExit(1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True)
    args = parser.parse_args(argv)

    window = Path(tempfile.gettempdir()) / "drishti-name-check.ps1"
    window.write_text(WINDOW, encoding="utf-8")
    host = subprocess.Popen(
        ["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(window)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(4)  # the form has to be up and in front before the reader looks
        print("--- 0. the table the tie needs ---")
        # Polled, not read once. The form is a separate process and its controls reach
        # the accessibility tree a moment after the window appears; a single read four
        # seconds in reported a tie that had not been built yet and failed the run on
        # the harness rather than on the product. The fixture always has the tie - it is
        # the same form every time - so the check waits for it to be visible.
        buttons: list[str] = []
        others: list[str] = []
        named: list[str] = []
        said = ""
        for attempt in range(1, 11):
            code, said = run(args.exe, "", extra="--click-table")
            print(said)
            check(code == 0, f"printing the element table exited {code}, not 0", said)
            rows = [line for line in said.splitlines() if line.startswith("click-table: #")]
            named = [line for line in rows if "'Accept all'" in line]
            buttons = [line for line in named if "role=button" in line]
            others = [line for line in named if "role=button" not in line]
            print(f"attempt {attempt}: {len(rows)} elements, {len(named)} carry 'Accept all'")
            if len(buttons) == 1 and bool(others):
                break
            time.sleep(3)
        check(
            len(buttons) == 1 and bool(others),
            "the tie was never exercised: 'Accept all' is not carried by both a button "
            f"and another control in this table after 10 reads ({len(named)} rows carried it)",
            said,
        )
        print(f"the tie is real: {len(buttons)} button(s) and {len(others)} other control(s) carry the name")

        print("--- 1. a name that exists ---")
        code, said = run(args.exe, "Accept all")
        print(said)
        check(code == 0, f"clicking 'Accept all' by name exited {code}, not 0", said)
        check("searched" in said, "the trace never said how many elements were searched", said)
        check("role=button" in said, "the click did not land on the button", said)
        check("title='Accept all'" in said, "the trace did not name the title it matched", said)
        check("pointer before" in said, "the trace did not record the pointer before the click", said)
        check("pointer at" in said, "the trace did not record the pointer after the click", said)
        check("check: pass" in said, "the click did not report a pass", said)

        print("--- 2. a name that cannot exist ---")
        code, said = run(args.exe, "This control does not exist 7f3a")
        print(said)
        check(code == 10, f"a name that matches nothing exited {code}, not 10", said)
        check("no element matched" in said, "the miss did not say no element matched", said)
        check("nearest by name" in said, "the miss did not name the nearest controls", said)
        check("pointer at" not in said, "a click was sent for a name that matched nothing", said)

        print("--- 3. a name carried by a button and a static label ---")
        code, said = run(args.exe, "Accept all")
        print(said)
        check(code == 0, f"the tie case exited {code}, not 0", said)
        check("role=button" in said, "the tie case clicked the static label instead of the button", said)
    finally:
        host.terminate()
    print("all three click-by-name cases did what they say")
    return 0


if __name__ == "__main__":
    sys.exit(main())
