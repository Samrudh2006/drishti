"""Telling a machine without usable Tcl/Tk from a probe that failed for another reason.

Two tests in the tree open a Tk window and need it to skip, with its reason, on a machine
whose Tcl/Tk is not usable - rather than fail, because a missing toolkit is a gap in the
machine and not in the product, and rather than pass, because a guard that did not run is
not a guard that held. Deciding that from the child's own words lives here so the decision
can be proved on any machine, including one whose Tcl/Tk works: point TCL_LIBRARY at
nothing and the child says exactly what a Tk-less runner says.
"""

from __future__ import annotations

# What a child says when it has no usable Tcl/Tk. Both spellings of the init.tcl message
# are here because they are both real: this box says "Cannot find a usable init.tcl" while
# the Windows runner says "Can't find a usable tk.tcl", and a recogniser that knows one of
# them skips on one platform and fails on the other.
NO_TK_MARKERS = (
    "No module named 'tkinter'",
    'No module named "tkinter"',
    "TclError",
    "Cannot find a usable",
    "Can't find a usable",
    "Tcl wasn't installed properly",
    "no display name",
    "couldn't connect to display",
)


def no_tk_said(text: str) -> bool:
    """Whether the child's own words say this machine has no usable Tcl/Tk."""
    return any(marker in text for marker in NO_TK_MARKERS)
