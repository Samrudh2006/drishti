"""The client's half of the selection: read it, and replace it only while it is the same.

The brain asks; this side answers. The tests here hold the promise on this side of the
wire, which is the side that actually writes: a replacement whose expected text is no
longer selected writes nothing, and says why. A client with no selection reader says so
instead of claiming a replacement it did not make.
"""

from __future__ import annotations

import sys
import threading
from types import ModuleType

import pytest

from drishti.client import selection
from drishti.engine import selectionwire


class Fake:
    """A selection a test can move between the read and the write."""

    def __init__(self, text: str = "hey can u send it asap", app: str = "Notepad") -> None:
        self.text = text
        self.app = app
        self.written: list[str] = []
        self.refuses = False

    def read(self) -> tuple[str, str, str] | None:
        if self.text is None:
            return None
        return self.text, self.app, "Untitled - Notepad"

    def replace(self, text: str) -> bool:
        if self.refuses:
            return False
        self.written.append(text)
        self.text = text
        return True


def test_a_read_answers_with_the_text_and_where_it_came_from() -> None:
    name, payload = selection.answer(selectionwire.READ, {"query_id": "sel_1"}, Fake())
    assert name == selectionwire.RESULT
    assert payload["text"] == "hey can u send it asap"
    assert payload["app"] == "Notepad"


def test_nothing_selected_is_an_answer_not_an_error() -> None:
    name, payload = selection.answer(selectionwire.READ, {"query_id": "sel_1"}, Fake(text=None))
    assert name == selectionwire.RESULT
    assert payload["text"] is None
    assert payload["reason"] == selection.NO_SELECTION


def test_a_client_with_no_source_says_so() -> None:
    name, payload = selection.answer(selectionwire.READ, {"query_id": "sel_1"}, None)
    assert name == selectionwire.RESULT and payload["text"] is None
    name, payload = selection.answer(selectionwire.REPLACE, {"query_id": "sel_2", "text": "x", "expect": "y"}, None)
    assert name == selectionwire.REPLACED and payload["ok"] is False
    assert payload["reason"] == selection.NOT_WRITABLE


def test_a_replacement_while_the_selection_is_unchanged_is_written() -> None:
    source = Fake()
    name, payload = selection.answer(
        selectionwire.REPLACE,
        {"query_id": "sel_2", "text": "Could you please send it?", "expect": "hey can u send it asap"},
        source,
    )
    assert name == selectionwire.REPLACED and payload["ok"] is True
    assert source.written == ["Could you please send it?"]


def test_a_selection_that_moved_is_not_written_and_says_why() -> None:
    """The case the whole message shape exists for: this side reads again, and refuses
    on its own rather than trusting the brain to have checked."""
    source = Fake()
    name, payload = selection.answer(
        selectionwire.REPLACE,
        {"query_id": "sel_2", "text": "Could you please send it?", "expect": "hey can u send it asap"},
        Fake(text="something else entirely"),
    )
    assert name == selectionwire.REPLACED
    assert payload["ok"] is False
    assert payload["reason"] == selection.SELECTION_CHANGED
    assert source.written == []


def test_an_app_that_refuses_the_write_is_reported() -> None:
    source = Fake()
    source.refuses = True
    name, payload = selection.answer(
        selectionwire.REPLACE, {"query_id": "sel_2", "text": "new", "expect": "hey can u send it asap"}, source
    )
    assert payload["ok"] is False and payload["reason"] == selection.NOT_WRITABLE


@pytest.mark.parametrize(
    "data",
    [
        {"query_id": "sel_2", "text": "", "expect": "a"},
        {"query_id": "sel_2", "text": "x"},
        {"query_id": "", "text": "x", "expect": "a"},
    ],
)
def test_a_replacement_without_a_text_or_an_expectation_is_not_answered(data: dict[str, object]) -> None:
    assert selection.answer(selectionwire.REPLACE, dict(data), Fake()) is None


def test_a_source_that_cannot_read_is_not_readable() -> None:
    """A capability is what this client can do here, so a reader that cannot read says so."""

    class Blind(selection.WindowsSelection):
        def can_read(self) -> bool:
            return False

    assert selection.readable(None) is False
    assert selection.readable(Blind()) is False
    assert selection.readable(Fake()) is True, "a source with no answer is taken at its word"


def test_installed_is_a_spec_and_not_an_import(monkeypatch: pytest.MonkeyPatch) -> None:
    """The capability question is answered without importing the COM library.

    `uiautomation` sits on `comtypes`, which initialises COM on whichever thread imports
    it, and nothing uninitialises it on the event loop - so `capabilities()`, which asks
    this on the loop, must not be the thing that imports it. Installed is a spec; usable
    is a call made on the desktop worker, which owns an apartment and closes it.
    """
    reader = selection.WindowsSelection()
    monkeypatch.setattr(selection.importlib.util, "find_spec", lambda name: object())
    assert reader.can_read() is True
    monkeypatch.setattr(selection.importlib.util, "find_spec", lambda name: None)
    assert reader.can_read() is False


def test_a_request_this_client_does_not_know_is_left_alone() -> None:
    assert selection.answer("ax.query", {"query_id": "q"}, Fake()) is None


def test_a_very_long_selection_is_cut_to_what_the_wire_accepts() -> None:
    long_text = "a" * (selection.MAX_SELECTION + 500)
    name, payload = selection.answer(selectionwire.READ, {"query_id": "sel_1"}, Fake(text=long_text))
    assert name == selectionwire.RESULT
    assert len(payload["text"]) == selection.MAX_SELECTION


def test_the_first_importer_of_comtypes_is_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    """The question is which thread opened the apartment, and it is answered by a name.

    `comtypes` opens the apartment on the importing thread and closes it from `atexit` on
    the main thread, so the two being different is the imbalance behind the Windows abort.
    A finder records the name and declines the import, so the recording costs nothing and
    changes nothing about what gets imported.
    """
    from drishti.client import comthread

    monkeypatch.setattr(comthread, "FIRST", {})
    monkeypatch.delitem(sys.modules, "comtypes", raising=False)
    comthread.watch()
    assert comthread._Watch().find_spec("comtypes") is None, "the watcher must not handle the import"
    assert comthread.FIRST["thread"] == threading.current_thread().name


def test_a_comtypes_that_arrived_before_the_watcher_is_named_as_already_here(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If it is in `sys.modules` before we look, say so instead of naming a thread we did not see.

    That case is the one that would mean pytest or a plugin opened the apartment before any of
    our code ran, which is a different fix from anything inside our entry point.
    """
    from drishti.client import comthread

    monkeypatch.setattr(comthread, "FIRST", {})
    monkeypatch.setitem(sys.modules, "comtypes", ModuleType("comtypes"))
    comthread.watch()
    assert comthread.FIRST["already_imported"].startswith("already-imported")
    assert threading.current_thread().name in comthread.FIRST["already_imported"]
    assert "thread" not in comthread.FIRST


def test_the_suite_installs_the_watcher_before_the_first_test_module_loads() -> None:
    """The abort happens in the suite, not at the entry point, so conftest has to watch.

    Without this the runs that abort print no thread name at all and the quiet runs print
    `MainThread`, which reads as evidence and is not.
    """
    from drishti.client import comthread

    suite = sys.modules.get("conftest") or sys.modules.get("tests.conftest")
    assert suite is not None and getattr(suite, "COMTHREAD_WATCHED", False), (
        "tests/conftest.py must call comthread.watch() at import"
    )
    assert any(isinstance(finder, comthread._Watch) for finder in sys.meta_path)


def test_the_apartment_state_is_asked_on_the_thread_that_asks() -> None:
    """The apartment answer is per thread and initializes nothing, so it is safe to ask.

    Off Windows there is no answer to give and saying so is the answer: the line this feeds
    must never be the thing that fails.
    """
    from drishti.client import comthread

    state = comthread.apartment_state()

    if sys.platform == "win32":
        # APTTYPE_NA and APTTYPE_MAINSTA are apartments too: the check used to accept
        # only two names, so a main single-threaded apartment failed it as "type 3".
        assert state in {"none", "STA", "MTA", "NA", "MAINSTA"} or state.startswith("unknown"), state
    else:
        assert state == "n/a (not Windows)", state
    assert comthread.os_thread_id() is None or isinstance(comthread.os_thread_id(), int)
