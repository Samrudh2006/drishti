"""The skip for a machine without usable Tcl/Tk, proved rather than reasoned about.

The first Tk-less runner image must not be where this machinery gets debugged, so the child
is made Tk-less here on purpose: TCL_LIBRARY points at nothing and Tk fails exactly the way
it fails on an image whose Tcl is not installed. What is asserted is that the child's own
words are recognised, that a real failure for another reason is not, and that the message
which actually appears on this platform is one of the words.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from tests.tk_guard import NO_TK_MARKERS, no_tk_said


def _child(env_extra: dict[str, str], code: str) -> subprocess.CompletedProcess[str]:
    env = {"PATH": "/usr/bin:/bin", "TCL_LIBRARY": "/nonexistent/tcl", **env_extra}
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        check=False,
    )


@pytest.mark.skipif(sys.platform == "win32", reason="the child env trick is proved on a POSIX box; Windows uses the same recogniser")
def test_a_machine_with_no_tcl_is_recognised_from_the_childs_own_words() -> None:
    done = _child({}, "import tkinter\ntkinter.Tk()\n")
    if done.returncode == 0:
        # macOS's Python links a framework Tcl that ignores TCL_LIBRARY, so the trick that
        # makes a Tk-less child on Linux does nothing there. That is this test's premise
        # failing, not the recogniser: it skips by name rather than pretending, and the
        # recorded-messages test below covers the recogniser on every platform.
        pytest.skip("this platform's Tcl ignores TCL_LIBRARY, so a child cannot be made Tk-less this way")
    said = done.stderr
    assert no_tk_said(said), f"the child said something this does not recognise: {said[-400:]}"
    print(f"\nthe Tk-less child said: {said.strip().splitlines()[-1][:160]}")


@pytest.mark.parametrize(
    "said",
    [
        # This box, measured: Linux, Python 3.12, TCL_LIBRARY pointing at nothing.
        "_tkinter.TclError: Cannot find a usable init.tcl in the following directories: \n"
        "This probably means that Tcl wasn't installed properly.",
        # The Windows runner, measured: run 50869089633, test_overlay.py's skip line.
        "Tcl/Tk is unavailable here: Can't find a usable tk.tcl in the following directories: ",
        # A Python with no tkinter at all.
        "ModuleNotFoundError: No module named 'tkinter'",
    ],
    ids=["linux-init-tcl", "windows-tk-tcl", "no-tkinter-module"],
)
def test_every_message_we_have_evidence_for_is_recognised(said: str) -> None:
    """The recogniser is proved against the words actually seen, not only against a trick."""
    assert no_tk_said(said), said


def test_a_missing_tkinter_module_is_recognised() -> None:
    said = "Traceback (most recent call last):\nModuleNotFoundError: No module named 'tkinter'\n"
    assert no_tk_said(said)


def test_a_real_failure_for_another_reason_is_not_recognised() -> None:
    """A probe that died of something else must fail, not skip.

    This is the half that keeps the skip honest: if every failure read as "no Tk here",
    a broken probe would skip on every machine and the guard would never run anywhere.
    """
    said = (
        "Traceback (most recent call last):\n"
        '  File "probe.py", line 4, in <module>\n'
        "    root.title('x')\n"
        "AttributeError: 'NoneType' object has no attribute 'title'\n"
    )
    assert not no_tk_said(said)


def test_the_message_this_platform_actually_produces_is_in_the_list() -> None:
    """Whichever spelling this box uses, it is one of the words - not a near miss."""
    if sys.platform == "win32":
        pytest.skip("the child env trick needs a POSIX box")
    done = _child({}, "import tkinter\ntkinter.Tk()\n")
    said = done.stderr
    if not said.strip():
        pytest.skip("this Python has no tkinter at all, so there is no Tcl message to read")
    matched = [marker for marker in NO_TK_MARKERS if marker in said]
    assert matched, f"none of the words matched what this platform says: {said[-400:]}"
