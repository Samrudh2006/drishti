"""The UI Automation walk, exercised with fake controls.

What a fake cannot prove is what Windows reports; what it does prove is that we
walk the tree in order, stop at the caps, skip what is not on screen, and turn
control types into roles the vocabulary understands.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from drishti.structure.elements import Element, Snapshot, tree_from_json
from drishti.structure.reader import read_elements as read_the_screen
from drishti.structure.uia_win import UiaReader, UiaUnavailable, merge_children, read_elements, role_for


class FakeRect:
    def __init__(self, left: int, top: int, right: int, bottom: int) -> None:
        self.left, self.top, self.right, self.bottom = left, top, right, bottom


class FakeValue:
    def __init__(self, value: str) -> None:
        self.Value = value


class FakeControl:
    def __init__(
        self,
        control_type: str = "ButtonControl",
        name: str = "Save",
        automation_id: str = "",
        rect: tuple[int, int, int, int] | None = (0, 0, 40, 20),
        enabled: bool = True,
        offscreen: bool = False,
        children: tuple[Any, ...] = (),
        value: str | None = None,
        broken: bool = False,
    ) -> None:
        self.ControlTypeName = control_type
        self.Name = name
        self.AutomationId = automation_id
        self.BoundingRectangle = FakeRect(*rect) if rect else None
        self.IsEnabled = enabled
        self.IsOffscreen = offscreen
        self._children = list(children)
        self._value = value
        self._broken = broken

    def GetChildren(self) -> list[Any]:
        if self._broken:
            raise RuntimeError("element vanished")
        return list(self._children)

    def GetValuePattern(self) -> FakeValue:
        if self._value is None:
            raise RuntimeError("no value pattern")
        return FakeValue(self._value)


@pytest.mark.parametrize(
    "reported,role",
    [
        ("ButtonControl", "button"),
        ("EditControl", "edit"),
        ("RadioButtonControl", "radio"),
        ("DataItemControl", "listitem"),
        ("TitleBarControl", "window"),
        ("SomethingNewControl", "somethingnew"),
        ("", "pane"),
    ],
)
def test_control_types_become_roles(reported: str, role: str) -> None:
    assert role_for(reported) == role


def test_the_walk_is_depth_first_and_keeps_depth() -> None:
    tree = FakeControl(
        "WindowControl",
        "Notepad",
        children=(
            FakeControl("ButtonControl", "Save"),
            FakeControl("PaneControl", "Body", children=(FakeControl("EditControl", "Text", value="hi"),)),
        ),
    )
    elements = UiaReader().read(tree)
    assert [(e.role, e.name, e.depth) for e in elements] == [
        ("window", "Notepad", 0),
        ("button", "Save", 1),
        ("pane", "Body", 1),
        ("edit", "Text", 2),
    ]


def test_actions_come_from_the_role_and_value_from_the_value_pattern() -> None:
    elements = UiaReader().read(FakeControl("EditControl", "Search", value="rock"))
    assert elements[0].actions == frozenset({"type", "click", "focus"})
    assert elements[0].value == "rock"


def test_offscreen_empty_and_nameless_nodes_are_skipped() -> None:
    root = FakeControl(
        "WindowControl",
        "App",
        children=(
            FakeControl("ButtonControl", "Hidden", offscreen=True),
            FakeControl("ButtonControl", "Zero", rect=(10, 10, 10, 10)),
            FakeControl("TextControl", "", rect=(0, 0, 5, 5)),
            FakeControl("ButtonControl", "Visible"),
        ),
    )
    reader = UiaReader()
    elements = reader.read(root)
    assert [e.name for e in elements] == ["App", "Visible"]
    assert reader.skipped == 3


def test_a_control_that_vanishes_does_not_end_the_read() -> None:
    root = FakeControl(
        "WindowControl",
        "App",
        children=(FakeControl("ButtonControl", "Gone", broken=True), FakeControl("ButtonControl", "Here")),
    )
    reader = UiaReader()
    elements = reader.read(root)
    assert [e.name for e in elements] == ["App", "Here"]
    assert reader.errors == 1


def test_the_element_cap_stops_the_walk() -> None:
    many = tuple(FakeControl("ButtonControl", f"B{i}") for i in range(50))
    reader = UiaReader(max_elements=5)
    elements = reader.read(FakeControl("WindowControl", "App", children=many))
    assert len(elements) == 5
    assert reader.skipped >= 1


def test_the_depth_cap_stops_the_walk() -> None:
    deep: Any = FakeControl("ButtonControl", "Deep")
    for level in range(6):
        deep = FakeControl("PaneControl", f"P{level}", children=(deep,))
    reader = UiaReader(max_depth=2)
    elements = reader.read(deep)
    assert max(e.depth for e in elements) <= 2
    assert reader.skipped >= 1


def test_an_unreadable_element_does_not_hide_the_rest() -> None:
    class Exploding(FakeControl):
        def __init__(self) -> None:
            pass

        @property
        def ControlTypeName(self) -> str:
            raise RuntimeError("stale pointer")

    root = FakeControl("WindowControl", "App", children=(Exploding(), FakeControl("ButtonControl", "Ok")))
    reader = UiaReader()
    assert [e.name for e in reader.read(root)] == ["App", "Ok"]
    assert reader.errors >= 1


def test_a_dump_is_json_another_box_can_render(tmp_path: Path) -> None:
    root = FakeControl("WindowControl", "Notepad", children=(FakeControl("ButtonControl", "Save"),))
    path = tmp_path / "tree.json"
    summary = UiaReader().dump(str(path), root)
    assert summary["elements"] == 2
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["skipped"] == 0 and payload["errors"] == 0
    elements = tree_from_json(payload)
    assert '[2] button "Save" (click)' in Snapshot(elements).render()


def test_the_window_can_be_picked_by_title() -> None:
    class Auto:
        def __init__(self) -> None:
            self.windows = [FakeControl("WindowControl", "Calculator"), FakeControl("WindowControl", "Notepad")]

        def GetRootControl(self) -> Any:
            return FakeControl("PaneControl", "Desktop", children=tuple(self.windows))

        def GetForegroundControl(self) -> Any:
            return self.windows[0]

    auto = Auto()
    reader = UiaReader(auto)
    assert reader.window("notepad").Name == "Notepad"
    assert reader.window().Name == "Calculator"
    with pytest.raises(UiaUnavailable, match="no window title contains"):
        reader.window("Excel")


def test_without_the_client_it_says_so_instead_of_crashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Absence of the client is simulated, not assumed from the platform.

    This test passed on Linux and failed on Windows, where the [uia] extra really
    does install uiautomation: it asserted a raise that only happens where the
    module is missing, so it was testing the machine rather than the code.
    """
    monkeypatch.setitem(sys.modules, "uiautomation", None)
    with pytest.raises(UiaUnavailable, match="uiautomation is not available"):
        UiaReader().auto()


def test_read_elements_helper_takes_the_client() -> None:
    class Auto:
        def GetForegroundControl(self) -> Any:
            return FakeControl("WindowControl", "App", children=(FakeControl("ButtonControl", "Go"),))

    assert [e.name for e in read_elements(Auto())] == ["App", "Go"]


def test_merge_children_flattens_deep_indentation() -> None:
    deep = FakeControl("PaneControl", "P0", children=(FakeControl("PaneControl", "P1", children=(FakeControl("ButtonControl", "Deep"),)),))
    merged = merge_children(UiaReader().read(deep))
    assert max(e.depth for e in merged) == 2


PAGE_TITLE = "drishti page probe"
PAGE_WORD = "drishti-page-word-4821"


def _chrome_exe() -> str:
    """The browser to put a page in front of the reader, or a skip that says why not."""
    found = shutil.which("chrome") or shutil.which("chrome.exe")
    if found:
        return found
    for guess in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ):
        if Path(guess).exists():
            return guess
    pytest.skip("no Chrome here, so there is no page for the reader to see")


def _read_until_the_window_is_up(title: str, seconds: float = 30.0) -> list[Element]:
    """The element table once the browser's window exists.

    A window that has not been created yet is not an empty page, so the two are kept
    apart: UiaUnavailable means the window is not there yet and the poll continues,
    while a table of any length is the reader's real answer.
    """
    deadline = time.monotonic() + seconds
    while True:
        try:
            return read_the_screen(title_contains=title)
        except UiaUnavailable as exc:
            if "no window title contains" not in str(exc) or time.monotonic() > deadline:
                raise
            time.sleep(0.5)


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="UI Automation is Windows-only, so only a Windows runner can answer this",
)
def test_a_page_s_own_word_reaches_the_element_table(tmp_path: Path) -> None:
    """Does the Windows reader see the page, or only the browser's own chrome?

    One question, nothing else in the way: a Chrome window showing a page whose body
    contains a known word - is that word anywhere in the element table? The Windows
    session lane failed because a search for 'Play' matched nothing in 74 elements and
    the nearest names it could see were the window, a pane and 'Minimize'. A tree made
    of browser chrome is a tree no task on Windows can find anything in, and that would
    make the Windows cluster one defect rather than a dozen.

    A browser builds its page's accessibility tree on demand and not instantly, so the
    word is looked for on the first read, again a second later, and again three seconds
    after that. If a later read has it, the answer is "late, not absent", which is a
    different fix from "absent".
    """
    page = tmp_path / "page.html"
    page.write_text(
        f'<!doctype html><html><head><title>{PAGE_TITLE}</title></head>'
        f"<body><h1>{PAGE_WORD}</h1><button>probe button</button></body></html>",
        encoding="utf-8",
    )
    browser = subprocess.Popen(  # noqa: S603 - the browser is named by this test, not by input
        [_chrome_exe(), "--new-window", "--no-first-run", "--no-default-browser-check", page.as_uri()],
    )
    try:
        reads: list[tuple[float, list[Element]]] = []
        for wait in (0.0, 1.0, 3.0):
            time.sleep(wait)
            elements = _read_until_the_window_is_up(PAGE_TITLE)
            reads.append((wait, elements))
            # sys.__stdout__ and not print(): pytest captures print() and shows it only in
            # the summary at the end of the run, and the run this probe rides in timed out
            # after thirty minutes at 49% of the suite, so its summary never came and the
            # table it had already read was lost with it. Uncaptured output reaches the job
            # log as it happens, so a hang somewhere else cannot take the answer with it.
            print(
                f"page probe: the read after {wait:.0f}s returned {len(elements)} elements: "
                + ", ".join(f"{element.role} {element.label()!r}" for element in elements[:40]),
                file=sys.__stdout__,
                flush=True,
            )
            if any(PAGE_WORD in element.name or PAGE_WORD in element.value for element in elements):
                return
    finally:
        browser.terminate()
        browser.wait(timeout=30)
    waited, last = reads[-1]
    table = ", ".join(f"{element.role} {element.label()!r}" for element in last[:40])
    raise AssertionError(
        f"the page's own word {PAGE_WORD!r} is in none of the {len(last)} elements the Windows "
        f"reader returned, on the first read or after {waited + 4:.0f}s. The table it did return: "
        f"{table}"
    )
