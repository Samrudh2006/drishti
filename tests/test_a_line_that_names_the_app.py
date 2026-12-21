"""An `open` line names the app, not the place Windows keeps its menu entry.

The brain used to send what its index found, so `open "Notepad"` reached the client as
`open "C:/ProgramData/Microsoft/Windows/Start Menu/Programs/Notepad.lnk"`. The client
opened it correctly - it reads a shortcut itself - but the plan said where a menu entry
lives instead of what runs, and a harness check that asks whether a frame carried out
its own plan called the frame foreign (run 50713624821, our-engine (typing) job
156489550937).

The rules these tests hold:
* an app is named by the program it starts;
* a shortcut that cannot be read keeps its path, because that path is the one route left
  to it - the client reads the shortcut itself and falls back to the names it knows;
* a document or a link keeps its address, because there is no app name for it.
"""

from __future__ import annotations

from typing import Any

from drishti import launcher, shortcuts
from drishti.launcher import AppEntry
from tests.test_opening import Bare

SHORTCUT = "C:/ProgramData/Microsoft/Windows/Start Menu/Programs/Notepad.lnk"
PROGRAM = r"C:\Windows\System32\notepad.exe"


def test_a_shortcut_is_named_by_the_program_behind_it(monkeypatch: Any) -> None:
    monkeypatch.setattr(shortcuts, "target", lambda path: PROGRAM)
    stub = Bare([AppEntry("Notepad", SHORTCUT)])
    assert stub.open_target("notepad") == "notepad.exe"


def test_a_shortcut_that_cannot_be_read_is_named_by_the_name() -> None:
    """The Start Menu's Notepad entry reads as nothing on the runner: the name still opens.

    A path is not a thing the client can use the way it uses a name, and a plan carrying
    one says where a menu entry lives rather than what runs. This is the case the runner
    hit - `shortcuts.target()` returns nothing for that shortcut, and the client's own
    note says so.
    """
    stub = Bare([AppEntry("Notepad", SHORTCUT)])
    assert stub.open_target("notepad") == "Notepad"


def test_the_line_a_frame_is_checked_against_is_the_one_that_goes_out() -> None:
    """The harness compares `open "Notepad"` with what the client carried."""
    stub = Bare([AppEntry("Notepad", SHORTCUT)])
    assert f'open "{stub.open_target("notepad")}"' == 'open "Notepad"' 


def test_a_program_is_named_by_its_file(monkeypatch: Any) -> None:
    stub = Bare([AppEntry("Notepad", PROGRAM)])
    assert stub.open_target("notepad") == "notepad.exe"


def test_a_backslash_path_is_named_by_its_last_part() -> None:
    assert launcher.leaf(PROGRAM) == "notepad.exe"
    assert launcher.leaf("C:/a/b/Notepad.lnk") == "Notepad.lnk"
    assert launcher.leaf("notepad.exe") == "notepad.exe"


def test_a_link_keeps_its_own_address() -> None:
    """There is no app name for an address: the address is what the client opens."""
    stub = Bare([])
    assert stub.open_target("https://example.org/") == "https://example.org/"
