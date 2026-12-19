"""The window lookup runs in the element helper, never in the session's process.

`a76b895c`'s Windows run died at 17%: `uiautomation.ControlFromHandle` raised an access
violation on a window that had gone, called from `uia_win.window`. An access violation is
not an exception, so the `except` around it never ran - and the comment that justified the
call claimed UI Automation answers a dead window with an error. It does not.

No check makes that call safe in-process. Running it in the helper does: a fault kills a
child, the caller gets `ReaderDied`, and the session continues with a missing window.
"""

from __future__ import annotations

import pytest

from drishti.structure import uia_win


def _as_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Platform:
        platform = "win32"

    monkeypatch.setattr(uia_win, "sys", _Platform())


def test_the_window_lookup_refuses_outside_the_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    _as_windows(monkeypatch)
    monkeypatch.setattr(uia_win, "IN_THE_HELPER", False)
    reader = uia_win.UiaReader()
    with pytest.raises(uia_win.UiaUnavailable) as caught:
        reader.window("Notepad")
    assert "element helper process" in str(caught.value)


def test_a_read_outside_the_helper_asks_the_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    from drishti.structure import reader

    _as_windows(monkeypatch)
    monkeypatch.setattr(uia_win, "IN_THE_HELPER", False)
    asked: dict[str, object] = {}

    def read_via_helper(auto=None, *, title_contains="", max_depth=None):
        asked.update(auto=auto, title=title_contains, depth=max_depth)
        return []

    monkeypatch.setattr(reader, "read_elements", read_via_helper)
    assert uia_win.read_elements(title_contains="Notepad", max_depth=4) == []
    assert asked == {"auto": None, "title": "Notepad", "depth": 4}, "the parent must not read in-process"


def test_the_helper_is_the_only_place_that_sets_the_flag() -> None:
    """The other half: a flag nothing sets would make the guard pass for the wrong reason."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    helper = (root / "src" / "drishti" / "structure" / "win_helper.py").read_text(encoding="utf-8")
    assert "uia_win.IN_THE_HELPER = True" in helper, "the helper must mark itself"
    assert "\n    uia_win.IN_THE_HELPER = True" in helper, "the flag belongs in main(), not at import"
    source = (root / "src" / "drishti" / "structure" / "uia_win.py").read_text(encoding="utf-8")
    assert "IN_THE_HELPER = False" in source, "the default outside the helper is False"


def test_importing_the_helper_module_does_not_mark_this_process_as_the_helper() -> None:
    """The bug this caught on 642a7e69: the parent imports `win_helper` for its flag.

    `client/__main__.py` does `from ...win_helper import FLAG, main`, and with the flag set
    at import time every session's own process was marked as the helper, so the refusal in
    `uia_win.window` never fired and the Windows run died in `ControlFromHandle` again.
    """
    import importlib

    from drishti.structure import uia_win

    importlib.import_module("drishti.structure.win_helper")
    assert uia_win.IN_THE_HELPER is False, "importing the helper module must not mark this process"
