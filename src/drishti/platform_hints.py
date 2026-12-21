"""The sentence a platform gets when a piece is missing, in one place.

Three commands told a Linux user to run a Windows one: `drishti doctor` said
"not on PATH; run install.bat", `drishti local` said
"winget install -e --id Ollama.Ollama", and `drishti elements` offered `--dump`,
which is the Windows UI Automation reader. Each sentence was written on the platform
its author ran and nothing made the platform a decision, so the Linux path fell
through to the Windows text.

These are the three a person meets on a first run, gathered here so the next sentence
added has somewhere to branch rather than a fourth `sys.platform` in a fourth module.
It is not the one place the whole product needs: `cli.py` still tests `sys.platform`
in nineteen places, and the commit that lands this file says so rather than pretending
the debt is paid.
"""

from __future__ import annotations

import sys


def client_install_hint() -> str:
    """What to do when `drishti-client` is not on PATH."""
    if sys.platform == "win32":
        # Main's own sentence, not the one this patch was cut against: the Windows hint
        # moved to the installer while this waited, and a re-cut keeps the newer words.
        return "not on PATH; install Drishti from the Windows installer"
    if sys.platform == "darwin":
        return "not on PATH; the macOS client has no installer yet"
    return "not on PATH; run install.sh, or `pip install -e .` from a checkout"


def ollama_install_hint() -> str:
    """How to get the no-key model server on this platform."""
    if sys.platform == "win32":
        return "Start Ollama with `ollama serve`, or install it: winget install -e --id Ollama.Ollama."
    if sys.platform == "darwin":
        return "Start Ollama with `ollama serve`, or install it: brew install ollama."
    return "Start Ollama with `ollama serve`, or install it: curl -fsSL https://ollama.com/install.sh | sh"


def live_tree_hint() -> str:
    """How to read a live window on this platform."""
    if sys.platform == "win32":
        return "nothing to read: give a dumped tree with --from-json, or read a live window with --dump"
    return (
        "nothing to read: give a dumped tree with --from-json; on this desktop the live tree "
        "is read by the client (`drishti-client --click-table`), not by this command"
    )
