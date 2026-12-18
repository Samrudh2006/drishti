"""The macOS actor's decisions, against a fake Quartz and a fake AX layer.

No runner has the Accessibility grant, and macOS drops a posted CGEvent without one, so
what a test can prove here is what the actor decides: which window a name resolves to,
what it does when `open` says the app is not on the machine, which keycode a pressed key
becomes, what the read-back is, and that the verbs themselves are the base class's and
not a second copy.

The fakes are the shapes pyobjc answers in - a list of window dictionaries from
`CGWindowListCopyWindowInfo`, `(err, value)` pairs from AX - so a decision that is wrong
here would be wrong on a Mac with the grant.
"""

from __future__ import annotations

import subprocess
import sys
from typing import Any

import pytest

import drishti.actor_mac as actor_mac
from drishti.actor import DesktopActor, WindowsRefused


class FakeQuartz:
    """`CGWindowListCopyWindowInfo` plus the event calls the input backend makes."""

    kCGEventSourceUserData = 42

    def __init__(self, windows: list[dict[str, Any]] | None = None, pointer: tuple[float, float] = (5.0, 6.0)):
        self.windows = windows or []
        self.pointer = pointer
        self.posted: list[Any] = []

    def CGWindowListCopyWindowInfo(self, options: int, relative: int) -> list[dict[str, Any]]:
        return self.windows

    def CGEventCreate(self, source: object) -> object:
        return object()

    def CGEventGetLocation(self, event: object) -> object:
        return type("Point", (), {"x": self.pointer[0], "y": self.pointer[1]})()

    def CGEventCreateMouseEvent(self, source: object, kind: int, point: tuple[float, float], button: int) -> Any:
        return _Event(kind, point=point, button=button)

    def CGEventCreateKeyboardEvent(self, source: object, code: int, down: bool) -> Any:
        return _Event("key", code=code, down=down)

    def CGEventSetIntegerValueField(self, event: Any, field: int, value: int) -> None:
        event.values[field] = value

    def CGEventSetFlags(self, event: Any, flags: int) -> None:
        event.flags = flags

    def CGEventKeyboardSetUnicodeString(self, event: Any, units: int, text: str) -> None:
        event.text = text
        event.units = units

    def CGEventPost(self, tap: int, event: Any) -> None:
        self.posted.append(event)


class _Event:
    def __init__(self, kind: Any, **fields: Any) -> None:
        self.kind = kind
        self.fields = dict(fields)
        self.values: dict[int, int] = {}
        self.flags: int | None = None
        self.text: str | None = None
        self.units: int | None = None


class FakeAX:
    """The three AX calls the actor makes, plus the read-back."""

    TITLE = "AXTitle"
    FOCUSED_WINDOW = "AXFocusedWindow"

    def __init__(self, value: str | None = None) -> None:
        self.raised: list[Any] = []
        self.focused: list[tuple[Any, str, Any]] = []
        self.value = value

    def application(self, pid: int) -> Any:
        return ("app", pid)

    def windows(self, app: Any) -> list[Any]:
        return [("window", app)]

    def text_attr(self, elem: Any, name: str) -> str:
        return "Untitled" if name == self.TITLE else ""

    def perform(self, ref: Any, action: str = "AXPress") -> bool:
        self.raised.append((ref, action))
        return True

    def set_attribute(self, elem: Any, name: str, value: Any) -> bool:
        self.focused.append((elem, name, value))
        return True

    def focused_text(self) -> str | None:
        return self.value


def window(number: int, owner: str, title: str = "", pid: int = 4242, layer: int = 0) -> dict[str, Any]:
    info: dict[str, Any] = {
        "kCGWindowNumber": number,
        "kCGWindowOwnerName": owner,
        "kCGWindowOwnerPID": pid,
        "kCGWindowLayer": layer,
        "kCGWindowBounds": {"X": 10, "Y": 20, "Width": 400, "Height": 300},
    }
    if title:
        info["kCGWindowName"] = title
    return info


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch) -> tuple[FakeQuartz, FakeAX]:
    quartz = FakeQuartz([window(11, "TextEdit", "Untitled")])
    ax = FakeAX("typed into the field")
    monkeypatch.setattr(actor_mac, "_quartz", lambda: quartz)
    monkeypatch.setattr(actor_mac, "_application_services", lambda: ax)
    return quartz, ax


def _actor() -> actor_mac.MacActor:
    return actor_mac.MacActor("darwin")


def test_opening_an_app_finds_its_window_and_raises_it(fake: tuple[FakeQuartz, FakeAX], monkeypatch: pytest.MonkeyPatch) -> None:
    quartz, ax = fake
    calls: list[list[str]] = []

    def run(argv: list[str], **kwargs: Any) -> Any:
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    actor = _actor()
    actor._open("TextEdit")
    assert calls == [["open", "-a", "TextEdit"]]
    assert actor.window == 11
    assert actor.title == "Untitled"
    assert any("AXRaise" in str(action) for _, action in ax.raised)
    assert ax.focused and ax.focused[-1][1] == "AXFocusedWindow"
    assert any("launched open -a TextEdit" in note for note in actor.notes)


def test_an_app_that_is_not_on_this_mac_is_refused_with_what_open_said(
    fake: tuple[FakeQuartz, FakeAX], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`open`'s own words are the only honest answer to "is this app here"."""
    said = "Unable to find application named 'Notepad'"

    def run(argv: list[str], **kwargs: Any) -> Any:
        return subprocess.CompletedProcess(argv, 1, "", said + "\n")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(WindowsRefused) as raised:
        _actor()._open("Notepad")
    assert said in str(raised.value)


def test_a_url_opens_as_itself_and_takes_the_front_window(
    fake: tuple[FakeQuartz, FakeAX], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The default browser is not known here; the window that came to the front is."""
    quartz, _ax = fake
    quartz.windows = [
        window(11, "Drishti", "our own window", pid=99),
        window(12, "Safari", "Example Domain", pid=4242),
    ]
    calls: list[list[str]] = []

    def run(argv: list[str], **kwargs: Any) -> Any:
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(actor_mac.os, "getpid", lambda: 99)
    actor = _actor()
    actor._open("https://example.com")
    assert calls == [["open", "https://example.com"]]
    assert actor.window == 12
    assert actor.exe == ""  # nothing to match on: the app is whichever one opened it


def test_a_window_with_no_visible_title_is_still_a_window(fake: tuple[FakeQuartz, FakeAX]) -> None:
    """`kCGWindowName` needs the Screen Recording grant; the owner name does not."""
    quartz, _ax = fake
    quartz.windows = [window(11, "TextEdit", "")]  # no title at all
    actor = _actor()
    actor.exe = "TextEdit"
    assert actor._resolve_window() is True
    assert actor.window == 11
    assert actor.title == ""


def test_only_normal_windows_are_candidates(fake: tuple[FakeQuartz, FakeAX]) -> None:
    quartz, _ax = fake
    quartz.windows = [
        window(1, "Window Server", "menu bar", layer=25),
        window(2, "TextEdit", "Untitled", layer=0),
    ]
    actor = _actor()
    assert [info["kCGWindowNumber"] for info in actor._windows()] == [2]
    assert [row["handle"] for row in actor.windows_of("TextEdit")] == [2]


def test_typing_posts_unicode_through_the_backend(fake: tuple[FakeQuartz, FakeAX]) -> None:
    quartz, _ax = fake
    actor = _actor()
    actor.window = 11
    actor.title = "Untitled"
    assert actor._type("నమస్తే hello") == len("నమస్తే hello")
    typed = [event for event in quartz.posted if event.text]
    # Each chunk is a down and an up carrying the same string, which is how a unicode
    # key event is posted: the application reads the text on the down.
    assert {event.text for event in typed} == {"నమస్తే hello"}
    assert len(typed) % 2 == 0


def test_a_press_uses_the_macos_keycode_for_that_key(fake: tuple[FakeQuartz, FakeAX]) -> None:
    quartz, _ax = fake
    actor = _actor()
    actor._press("return")
    codes = [event.fields["code"] for event in quartz.posted]
    assert codes == [36, 36]  # return down and up, as engine/keys.py holds it


def test_backspace_is_the_key_that_rubs_out_here(fake: tuple[FakeQuartz, FakeAX]) -> None:
    """The plan's "backspace" is macOS's delete key, and the plan's "delete" is the same
    key on this platform - the convention engine/keys.py documents."""
    quartz, _ax = fake
    actor = _actor()
    actor._press("backspace")
    actor._press("delete")
    assert [event.fields["code"] for event in quartz.posted] == [51, 51, 51, 51]


def test_the_read_back_is_the_focused_controls_value(fake: tuple[FakeQuartz, FakeAX]) -> None:
    _quartz, ax = fake
    assert _actor().read_text() == "typed into the field"


def test_a_read_back_that_cannot_read_says_none_and_not_empty(fake: tuple[FakeQuartz, FakeAX]) -> None:
    _quartz, ax = fake
    ax.value = None
    assert _actor().read_text() is None


def test_an_unknown_verb_is_refused_by_the_shared_grammar(fake: tuple[FakeQuartz, FakeAX]) -> None:
    from drishti.actor import Unsupported

    with pytest.raises(Unsupported):
        _actor().run({"line": "summon the window"})


def test_the_verbs_are_the_base_classs_and_only_the_os_calls_differ() -> None:
    """One copy of the grammar: if this ever fails, the three actors can drift apart."""
    assert actor_mac.MacActor.run is DesktopActor.run
    assert actor_mac.MacActor._read_back is DesktopActor._read_back
    assert actor_mac.MacActor._open is not DesktopActor._open
    assert actor_mac.MacActor.read_text is not DesktopActor.read_text


def test_the_actor_refuses_to_be_built_off_a_mac() -> None:
    with pytest.raises(RuntimeError):
        actor_mac.MacActor("linux")


def test_the_dispatch_answers_darwin_with_the_mac_actor(monkeypatch: pytest.MonkeyPatch) -> None:
    from drishti.client import dispatch

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(actor_mac, "have_actor", lambda: True)
    assert isinstance(dispatch.desktop_actor(), actor_mac.MacActor)
    monkeypatch.setattr(actor_mac, "have_actor", lambda: False)
    assert dispatch.desktop_actor() is None
