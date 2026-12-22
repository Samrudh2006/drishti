"""A client bound to one app reads that app, not whatever window is in front.

The failure this file is for, read off the v0.3.4 tag run (51075040241, step 7): the check
started the client with `--target-app drishti-click-probe`, the client opened its own
first-run page in the machine's browser, and the element table the session was shown came
back from the browser - row #1 was a `tab` named `TabView` at (52,61,340,32). The plan
pressed that, the probe's own counter stayed at zero, and the release published nothing.

What is held down here:

* `ocr_read.read_screen` reads the window it is given, not the front one.
* the client resolves its target app to a window and passes it, so the table describes the
  app the client was told to act in.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from drishti.client.app import Client
from drishti.structure import ocr_read


class Reader:
    """A reader that records the window it was asked to read."""

    def __init__(self) -> None:
        self.read_from: list[Any] = []

    def window(self, title_contains: str = "") -> Any:
        return SimpleNamespace(title=title_contains, hwnd=0x1234)

    def read(self, root: Any = None) -> list[Any]:
        self.read_from.append(root)
        return []


def frame() -> Any:
    return SimpleNamespace(jpeg=b"", width=640, height=480, meta={"display": 1})


def test_read_screen_reads_the_window_it_was_given() -> None:
    reader = Reader()
    root = SimpleNamespace(title="drishti-click-probe", hwnd=0x1234)
    ocr_read.read_screen(reader, frame(), root=root)
    assert reader.read_from == [root], "the read went to whatever was in front instead of the window given"


def test_the_client_passes_the_app_it_was_told_to_act_in(monkeypatch: Any) -> None:
    reader = Reader()
    seen: list[Any] = []

    def read_screen(_reader: Any, _frame: Any, **kwargs: Any) -> Any:
        seen.append(kwargs.get("root"))
        return SimpleNamespace(elements=[], source="tree", note="")

    monkeypatch.setattr(ocr_read, "read_screen", read_screen)
    stub = SimpleNamespace(
        target_app="drishti-click-probe",
        _last_frame_jpeg=b"",
        display=(1920, 1080),
        _elements_note="",
    )

    Client._read_elements(stub, reader, 640, 480)  # type: ignore[arg-type]

    assert seen and seen[0] is not None, "the client read the front window with an app named"
    assert seen[0].title == "drishti-click-probe", seen


def test_a_client_with_no_target_app_reads_the_front_window(monkeypatch: Any) -> None:
    reader = Reader()
    seen: list[Any] = []

    def read_screen(_reader: Any, _frame: Any, **kwargs: Any) -> Any:
        seen.append(kwargs.get("root"))
        return SimpleNamespace(elements=[], source="tree", note="")

    monkeypatch.setattr(ocr_read, "read_screen", read_screen)
    stub = SimpleNamespace(target_app="", _last_frame_jpeg=b"", display=(1920, 1080), _elements_note="")

    Client._read_elements(stub, reader, 640, 480)  # type: ignore[arg-type]

    assert seen == [None], seen
