"""The element path on Linux, and the client that pushes the table.

Two gaps, closed together because either one alone changes nothing:

* the session read a tree only on Windows (`platform != "windows"` returned early), so
  `structure/atspi_linux.py` - written, tested, and imported by `reader.make_reader` -
  was never called by a running session;
* the Python client never sent `ax.elements`, so a brain that is not on the client's
  machine had no table and every line it wrote was a coordinate.

The remote case gets its own rule, and it is the one that matters for honesty: a brain
on another machine cannot read the client's tree, and an empty table with no sentence
reads as "this screen has no controls on it". So the reason travels to the planner in
words.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.client.app import Client
from drishti.client.ax import actionable
from drishti.elements import NO_TABLE_REMOTE, ElementStore
from drishti.engine.adapter import OurBrain
from drishti.engine.types import Frame
from drishti.server.session import Session
from drishti.structure.elements import Element, Rect

FRAME = Frame(jpeg=b"", width=1280, height=720, t=1.0)


class FakeReader:
    """A reader shaped like the real ones: a window to watch, and a list to read."""

    def __init__(self, elements: list[Any], fail: Exception | None = None) -> None:
        self._elements = elements
        self._fail = fail
        self.reads = 0

    def window(self, title_contains: str = "") -> tuple[str, str]:
        return ("app", "/org/a11y/atspi/accessible/root")

    def read(self, root: Any = None) -> list[Any]:
        self.reads += 1
        if self._fail is not None:
            raise self._fail
        return list(self._elements)


def button(name: str, x: int, y: int) -> Element:
    return Element(eid=f"e-{name}", role="button", name=name, rect=Rect(x, y, 80, 24))


def session_stub(*, platform: str = "linux", same_machine: bool = True) -> Any:
    """The session object `refresh_elements` actually touches, and nothing else."""
    stub = object.__new__(Session)
    stub.same_machine = same_machine
    stub.platform = platform
    stub.elements = ElementStore()
    stub.ring = SimpleNamespace(newest=lambda: FRAME)
    stub.elements_unread = False
    stub.displays = {}
    stub._read_deadline = 2.0
    stub.element_clock = lambda: 1.0
    stub._element_reader = None
    stub._element_cache = None
    stub._element_window_key = None
    return stub


def test_the_log_says_how_many_controls_carry_no_words(capsys: pytest.CaptureFixture[str]) -> None:
    """The count the helper computes, in the line that already explains a read.

    A window that publishes no names is a table of boxes, and a client that pressed
    nothing looks the same afterwards whether the window had no controls or had thirty
    it could not name. The number is the one thing that tells those apart.
    """
    stub = session_stub()
    reader = FakeReader([button("Save", 200, 10), button("Cancel", 300, 10), button("", 400, 10)])
    reader.unnamed = 1
    stub._element_reader = reader

    Session.refresh_elements(stub)

    err = capsys.readouterr().err
    assert "elements: the reader found 3; 1 of them carry no words at all" in err, err
    assert "cannot be resolved by name" in err, err


def test_a_count_of_none_is_stated_and_not_left_out(capsys: pytest.CaptureFixture[str]) -> None:
    """Zero and "not collected" read the same in a log, so zero is said in words."""
    stub = session_stub()
    reader = FakeReader([button("Save", 200, 10), button("Cancel", 300, 10)])
    reader.unnamed = 0
    stub._element_reader = reader

    Session.refresh_elements(stub)

    err = capsys.readouterr().err
    assert "elements: the reader found 2, and every one of them carries words" in err, err


def test_a_reader_with_no_counter_says_nothing_about_the_count(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AT-SPI counts no unnamed controls, so claiming a zero for it would be a made-up fact."""
    stub = session_stub()
    stub._element_reader = FakeReader([button("Save", 200, 10)])

    Session.refresh_elements(stub)

    err = capsys.readouterr().err
    assert "elements: the reader found 1" in err, err
    assert "no words" not in err and "carries words" not in err, err


def test_a_linux_session_reads_its_own_screen() -> None:
    """AT-SPI is the Linux reader, and the session now asks for it."""
    stub = session_stub(platform="linux")
    stub._element_reader = FakeReader([button("Save", 200, 10), button("Cancel", 300, 10)])
    Session.refresh_elements(stub)
    assert stub.elements.count == 2, "the Linux reader's table never reached the store"
    assert stub.elements.note == ""


def test_a_windows_session_still_reads_through_its_own_reader() -> None:
    stub = session_stub(platform="windows")
    stub._element_reader = FakeReader([button("Save", 200, 10)])
    Session.refresh_elements(stub)
    assert stub.elements.count == 1


def test_a_desktop_with_no_reader_says_so_instead_of_reading_nothing() -> None:
    stub = session_stub(platform="macos")
    Session.refresh_elements(stub)
    assert stub.elements.count == 0
    assert "no accessibility reader for" in stub.elements.note
    assert "macos" in stub.elements.note


def test_a_brain_on_another_machine_says_it_cannot_read_the_table() -> None:
    """The client's tree belongs to a desktop this process is not on."""
    stub = session_stub(platform="windows", same_machine=False)
    Session.refresh_elements(stub)
    assert stub.elements.count == 0
    assert stub.elements.note == NO_TABLE_REMOTE
    assert "not on the client's machine" in stub.elements.note


def test_a_remote_brain_keeps_the_table_the_client_sent() -> None:
    """A client that pushes `ax.elements` is the way a remote brain gets a table."""
    stub = session_stub(platform="windows", same_machine=False)
    stub.elements.receive(
        {
            "table": "c1",
            "frame_seq": 1,
            "frame": [1280, 720],
            "elements": [{"n": 1, "role": "button", "x": 10, "y": 10, "w": 80, "h": 24, "title": "Save"}],
        }
    )
    Session.refresh_elements(stub)
    assert stub.elements.count == 1
    assert stub.elements.note == ""


def test_the_planner_is_told_why_there_is_no_table() -> None:
    """An empty table with no sentence is the claim this rule exists to prevent."""
    store = ElementStore()
    store.note = NO_TABLE_REMOTE
    brain = OurBrain(provider=None, decider=None, ring=None, executor=None, gate=None, clock=None)
    brain.elements = store
    messages = brain._messages(FRAME, "save the file", [])
    assert NO_TABLE_REMOTE in messages[1].content


def test_a_table_in_the_store_clears_the_reason() -> None:
    store = ElementStore()
    store.note = NO_TABLE_REMOTE
    store.receive(
        {
            "table": "c1",
            "frame_seq": 1,
            "frame": [1280, 720],
            "elements": [{"n": 1, "role": "button", "x": 10, "y": 10, "w": 80, "h": 24}],
        }
    )
    assert store.note == ""


class FakeWS:
    """The socket, as far as `send` is concerned."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, text: Any) -> None:
        # A frame is a binary header plus a picture; everything else is JSON.
        self.sent.append({"type": "frame"} if isinstance(text, bytes) else json.loads(text))


_ACTOR = object()  # one actor: a client with an actor is one that can carry `press #N`


def client(*, target_app: str = "notepad", actor: Any = _ACTOR) -> Client:
    built = Client(
        "ws://127.0.0.1:9/v1/session",
        mode="drive",
        dispatcher=SimpleNamespace(actor=actor, supports_elements=True, drawings=None, driving=None),
        target_app=target_app,
    )
    built._ws = FakeWS()
    return built


def test_a_frame_carries_the_table_with_it() -> None:
    """The push is wired into the frame loop, not into a method nobody calls."""
    built = client()
    built._elements_reader = FakeReader([button("Save", 200, 10)])

    async def state(**kw: Any) -> None:
        return None

    built.state = state  # type: ignore[method-assign]
    asyncio.run(built.frame(b"\xff\xd8\xff", width=1280, height=720))
    assert [message["type"] for message in built._ws.sent] == ["frame", "media.frame.meta", "ax.elements"], (
        built._ws.sent
    )


def test_the_client_pushes_the_table_it_reads() -> None:
    built = client()
    built._elements_reader = FakeReader([button("Save", 200, 10), button("Cancel", 300, 10)])
    asyncio.run(built.elements(1280, 720))
    sent = built._ws.sent
    assert [message["type"] for message in sent] == ["ax.elements"], sent
    data = sent[0]["data"]
    # The id names the readers that made the table, the way the brain's own ids do
    # (`uia-42`, `atspi-42`): a table read from a picture says so, and a log line about
    # a wrong press can say which reader it came from.
    assert data["table"].startswith("c1-")
    assert data["table"].split("-", 1)[1] in {"uia", "atspi", "ocr", "tree"}
    assert [element["title"] for element in data["elements"]] == ["Save", "Cancel"]
    assert data["frame"] == [1280, 720]


def test_an_unchanged_tree_costs_one_small_message() -> None:
    built = client()
    built._elements_reader = FakeReader([button("Save", 200, 10)])
    asyncio.run(built.elements(1280, 720))
    built._elements_at = 0.0  # past the 1 Hz bound without sleeping
    asyncio.run(built.elements(1280, 720))
    second = built._ws.sent[-1]["data"]
    assert second == {"table": built._elements_table, "frame_seq": built._seq, "frame": [1280, 720], "unchanged": True}


def test_a_client_that_cannot_act_on_elements_sends_no_table() -> None:
    """Names the brain is told to use and cannot press are worse than no names."""
    built = client(actor=None)
    built._elements_reader = FakeReader([button("Save", 200, 10)])
    asyncio.run(built.elements(1280, 720))
    assert built._ws.sent == []


def test_a_client_with_no_target_app_sends_no_table() -> None:
    """The brain refuses tables from a client not bound to one app."""
    built = client(target_app="")
    built._elements_reader = FakeReader([button("Save", 200, 10)])
    asyncio.run(built.elements(1280, 720))
    assert built._ws.sent == []


def test_a_reader_that_fails_sends_nothing_rather_than_an_empty_table() -> None:
    built = client()
    built._elements_reader = FakeReader([], fail=RuntimeError("no bus"))
    asyncio.run(built.elements(1280, 720))
    assert built._ws.sent == []


def test_a_table_whose_elements_are_all_off_the_frame_is_not_sent() -> None:
    """Every element dropped is a scale or an origin, not a screen with no controls."""
    built = client()
    built._elements_reader = FakeReader([button("Save", 5000, 4000)])
    asyncio.run(built.elements(1280, 720))
    assert built._ws.sent == []


def test_the_linux_spellings_of_a_link_and_a_tab_sort_with_the_controls() -> None:
    """`hyperlink` and `tabitem` are what AT-SPI calls a link and a page tab."""
    text = SimpleNamespace(role="text", name="Some paragraph")
    link = SimpleNamespace(role="hyperlink", name="Docs")
    tab = SimpleNamespace(role="tabitem", name="General")
    ordered = actionable([text, link, tab])
    assert [element.role for element in ordered] == ["hyperlink", "tabitem", "text"]


def test_the_client_module_still_imports_nothing_from_the_session() -> None:
    """The push is the client's own read: no brain, no session, no model."""
    source = Path("src/drishti/client/app.py").read_text(encoding="utf-8")
    assert "from drishti.server" not in source
