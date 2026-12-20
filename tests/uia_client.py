"""Whether this machine has the optional UI Automation client, asked once and asked right.

The client is the `uia` extra (`uiautomation`, a Windows-only wrapper over the
UIAutomationCore typelib). Three files walk a real window with it, and each of them used to
turn *any* `UiaUnavailable` into a skip that said "no UI Automation here" - including the
one raised because the probe window had not appeared yet, and the one raised because the
walk itself had stopped working. The skip was not true in either case, and on a Windows
runner `tests/conftest.py` fails the session for it, so the red named the wrong fault.

So the question is asked of the package, with `find_spec`, the way `readiness._has` asks it
and `tests/test_structure_cli.py` pins it. Importing it here would answer something else as
well: on a Windows runner the import can raise `RPC_E_CHANGED_MODE` when pytest's thread is
already in an apartment, and a client that is installed and broken would then be reported
as a client that is missing.
"""

from __future__ import annotations

import importlib.util

import pytest


def require_client() -> None:
    """Fail, not skip, when the client is absent: the walk is applicable on Windows.

    A runner without the client has proved nothing about the walk, and a skip would say it
    had. CI installs the client with `pip install -e ".[dev,uia]"`, the same install the
    gating `windows` job uses.
    """
    if importlib.util.find_spec("uiautomation") is not None:
        return
    pytest.fail(
        "this machine has no UI Automation client installed, so the walk these tests exist "
        'to prove could not run. Install it with: pip install -e ".[dev,uia]"',
        pytrace=False,
    )
