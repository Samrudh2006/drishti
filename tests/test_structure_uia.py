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


def _say(phase: str, wait: float, elements: list[Element]) -> bool:
    """Print what one read returned, to the log rather than to a summary nobody may see."""
    found = any(PAGE_WORD in element.name or PAGE_WORD in element.value for element in elements)
    deepest = max((element.depth for element in elements), default=-1)
    print(
        f"page probe [{phase}] after {wait:.0f}s: {len(elements)} elements, deepest depth {deepest}, "
        f"page word {'FOUND' if found else 'absent'}: "
        + " | ".join(f"{element.depth}:{element.role} {element.label()!r}" for element in elements[:60]),
        file=sys.__stdout__,
        flush=True,
    )
    return found


def _launch(page: Path, *, force_accessibility: bool, profile: Path) -> subprocess.Popen[bytes]:
    """A Chrome of our own, with its own profile so a second launch is a second browser.

    Without --user-data-dir a launch joins whatever Chrome is already running and the
    flags are ignored, which would make the forced-accessibility phase a lie.
    """
    args = [
        _chrome_exe(),
        "--new-window",
        "--no-first-run",
        "--no-default-browser-check",
        f"--user-data-dir={profile}",
        page.as_uri(),
    ]
    if force_accessibility:
        args.insert(1, "--force-renderer-accessibility")
    return subprocess.Popen(args)  # noqa: S603 - the browser is named by this test, not by input


def _reads(title: str, waits: tuple[float, ...], *, max_depth: int | None = None) -> list[tuple[float, list[Element]]]:
    seen: list[tuple[float, list[Element]]] = []
    for wait in waits:
        time.sleep(wait)
        seen.append((wait, read_the_screen(title_contains=title, max_depth=max_depth)))
    return seen


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="UI Automation is Windows-only, so only a Windows runner can answer this",
)
def test_a_page_s_own_word_reaches_the_element_table(tmp_path: Path) -> None:
    """Does the Windows reader see the page, or only the browser's own chrome?

    The answer, from run 50437760440: only the chrome. Three reads returned 35, 71 and 72
    elements - Minimize, Maximize, Close, Back, Forward, Reload, the address bar, and at
    three seconds a `document` node named after the page's title with nothing under it.
    The page's own heading and its button were in none of them, so a search for a page
    element on Windows cannot succeed: that is the `ours` job's "no element matched
    'Play'" and it is the whole cluster.

    So this asks which of three explanations it is, in one run:
      * time - Chrome builds a page's UIA tree on demand; a ten-second read may have it;
      * depth - the walk stops at MAX_DEPTH (8) and Chrome buries the page under panes;
      * the engine - Chrome exposes the page only with --force-renderer-accessibility.
    Each read prints its count, its deepest depth and its first sixty elements to the job
    log, so the answer is in the log even if the suite hangs afterwards.
    """
    page = tmp_path / "page.html"
    page.write_text(
        f'<!doctype html><html><head><title>{PAGE_TITLE}</title></head>'
        f"<body><h1>{PAGE_WORD}</h1><button>probe button</button></body></html>",
        encoding="utf-8",
    )
    found: list[str] = []

    plain = _launch(page, force_accessibility=False, profile=tmp_path / "profile-plain")
    try:
        for wait, elements in _reads(PAGE_TITLE, (2.0, 8.0)):
            if _say("plain", wait, elements):
                found.append(f"plain after {wait:.0f}s")
        deep = _reads(PAGE_TITLE, (0.0,), max_depth=16)[0][1]
        if _say("plain, depth 16", 10.0, deep):
            found.append("plain at depth 16")
    finally:
        plain.terminate()
        plain.wait(timeout=30)

    forced = _launch(page, force_accessibility=True, profile=tmp_path / "profile-forced")
    try:
        for wait, elements in _reads(PAGE_TITLE, (3.0, 6.0)):
            if _say("forced accessibility", wait, elements):
                found.append(f"forced accessibility after {wait:.0f}s")
    finally:
        forced.terminate()
        forced.wait(timeout=30)

    assert found, (
        "the page's own word never reached the element table: not after ten seconds, not at "
        "depth 16, and not with Chrome's accessibility engine forced on. The reader is not "
        "seeing the page at all"
    )


def test_a_titled_read_resolves_the_window_without_a_client() -> None:
    """A title is a request for a window, not for a client.

    Every caller that asks for a window by title and does not hold a uiautomation module
    object - the platform dispatch among them - used to get the foreground window, so the
    title was quietly ignored and the caller read whatever happened to be in front. The
    probe caught it: its first read, before Chrome had opened, returned the runner's agent
    window and not a refusal.
    """

    class Auto:
        def GetForegroundControl(self) -> Any:
            return FakeControl("WindowControl", "Something Else", children=(FakeControl("ButtonControl", "Else"),))

        def GetRootControl(self) -> Any:
            return FakeControl(
                "WindowControl",
                "root",
                children=(
                    FakeControl("WindowControl", "Drishti page probe - Google Chrome", children=(FakeControl("DocumentControl", "page"),)),
                ),
            )

    names = [element.name for element in read_elements(Auto(), title_contains="drishti page probe")]
    assert "Drishti page probe - Google Chrome" in names, names
    assert "Something Else" not in names, names
