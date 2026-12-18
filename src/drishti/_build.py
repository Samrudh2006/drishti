"""Which build this is. Written by the packaging job; empty in a source checkout.

A log without a build number cannot be acted on: the first question anyone asks about a
report from somebody's laptop is which build it was, and "one of a dozen from this week" is
not an answer. The job that builds the exe overwrites SHA here before PyInstaller runs, so
the number inside a downloaded build names the commit it came from.
"""

from __future__ import annotations

SHA = ""
