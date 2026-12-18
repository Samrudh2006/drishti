"""The macOS input backend, proved against a fake Quartz.

A CGEvent cannot be posted on a machine without the Accessibility grant, and macOS
drops it silently when the grant is missing - so a test that "posted" an event and saw
no error would be asserting on nothing. What can be proved anywhere is what this
backend decides: which event type, which point, which keycode, which flags, which
signature, and how text is split before it is handed to
`CGEventKeyboardSetUnicodeString`.

The fake below records the calls pyobjc would make. The signatures are the part that
matters: `CGEventCreateScrollWheelEvent` takes the unit and the count before the
deltas, `CGEventKeyboardSetUnicodeString` takes the number of UTF-16 units and then the
string, and getting either wrong is an ArgumentError on a real Mac that no fake would
have caught - which is why the macOS CI job also runs the real constructors (see
`scripts/ci/macos_desktop_check.py`).
"""

from __future__ import annotations

import sys

import pytest

from drishti.act.events import TYPE_CHUNK, OSEvent
from drishti.act.macos import REFUSAL, QuartzBackend, _chunks
from drishti.engine.inputtag import SIGNATURE


class Made:
    """One event the backend asked Quartz to build."""

    def __init__(self, what: str, **fields: object) -> None:
        self.kind = what
        self.fields = dict(fields)
        self.values: dict[int, int] = {}
        self.flags: int | None = None
        self.text: str | None = None
        self.units: int | None = None


class FakeQuartz:
    """The slice of Quartz this backend touches, recording instead of posting."""

    kCGEventSourceUserData = 42

    def __init__(self, pointer: tuple[float, float] = (0.0, 0.0)) -> None:
        self.pointer = pointer
        self.posted: list[tuple[int, Made]] = []
        self.built: list[Made] = []

    def _add(self, made: Made) -> Made:
        self.built.append(made)
        return made

    def CGEventCreate(self, source: object) -> Made:
        return self._add(Made("source"))

    def CGEventGetLocation(self, event: Made) -> object:
        return type("Point", (), {"x": self.pointer[0], "y": self.pointer[1]})()

    def CGEventCreateMouseEvent(self, source: object, kind: int, point: tuple[float, float], button: int) -> Made:
        return self._add(Made("mouse", kind=kind, point=point, button=button))

    def CGEventCreateKeyboardEvent(self, source: object, code: int, down: bool) -> Made:
        return self._add(Made("key", code=code, down=down))

    def CGEventCreateScrollWheelEvent(self, source: object, unit: int, count: int, *deltas: int) -> Made:
        return self._add(Made("scroll", unit=unit, count=count, deltas=deltas))

    def CGEventSetIntegerValueField(self, event: Made, field: int, value: int) -> None:
        event.values[field] = value

    def CGEventSetFlags(self, event: Made, flags: int) -> None:
        event.flags = flags

    def CGEventKeyboardSetUnicodeString(self, event: Made, units: int, text: str) -> None:
        event.units = units
        event.text = text

    def CGEventPost(self, tap: int, event: Made) -> None:
        self.posted.append((tap, event))


@pytest.fixture()
def quartz() -> FakeQuartz:
    return FakeQuartz(pointer=(10.0, 20.0))


def test_a_click_is_a_move_then_a_press_and_a_release_at_the_point(quartz: FakeQuartz) -> None:
    backend = QuartzBackend(quartz)
    backend.post(OSEvent(kind="mouse_move", x=100.0, y=50.0))
    backend.post(OSEvent(kind="mouse_down", x=100.0, y=50.0, button="left"))
    backend.post(OSEvent(kind="mouse_up", x=100.0, y=50.0, button="left"))

    kinds = [(event.fields["kind"], event.fields["point"]) for _, event in quartz.posted]
    assert kinds == [(5, (100.0, 50.0)), (1, (100.0, 50.0)), (2, (100.0, 50.0))]
    assert backend.posted == 3


def test_every_event_carries_our_signature(quartz: FakeQuartz) -> None:
    """The mark is what tells a takeover detector the input was ours, not the person's."""
    backend = QuartzBackend(quartz)
    backend.post(OSEvent(kind="mouse_move", x=1.0, y=2.0))
    backend.post(OSEvent(kind="key_down", keycode=0, key="a"))
    for _, event in quartz.posted:
        assert event.values[FakeQuartz.kCGEventSourceUserData] == SIGNATURE


def test_a_click_with_no_point_lands_where_the_pointer_is(quartz: FakeQuartz) -> None:
    """The executor builds a click after a move; Quartz has no "click at the cursor"."""
    backend = QuartzBackend(quartz)
    backend.post(OSEvent(kind="mouse_down", button="left"))
    backend.post(OSEvent(kind="mouse_up", button="left"))
    assert [event.fields["point"] for _, event in quartz.posted] == [(10.0, 20.0), (10.0, 20.0)]


def test_a_double_click_sets_the_click_state(quartz: FakeQuartz) -> None:
    backend = QuartzBackend(quartz)
    backend.post(OSEvent(kind="mouse_down", x=5.0, y=6.0, click_state=2))
    assert quartz.posted[-1][1].values[1] == 2


def test_a_key_posts_the_macos_keycode_and_its_flags(quartz: FakeQuartz) -> None:
    """`engine/keys.py` already holds the CGKeyCode, so nothing is translated here."""
    backend = QuartzBackend(quartz)
    backend.post(OSEvent(kind="key_down", keycode=1, key="s", flags=0x00100000))
    backend.post(OSEvent(kind="key_up", keycode=1, key="s", flags=0x00100000))
    down, up = (event for _, event in quartz.posted)
    assert (down.fields["code"], down.fields["down"]) == (1, True)
    assert (up.fields["code"], up.fields["down"]) == (1, False)
    assert down.flags == 0x00100000


def test_a_key_with_no_keycode_is_refused_rather_than_pressed_blind(quartz: FakeQuartz) -> None:
    backend = QuartzBackend(quartz)
    with pytest.raises(ValueError):
        backend.post(OSEvent(kind="key_down", key="not-a-key"))


def test_text_is_typed_as_unicode_and_not_as_remapped_keys(quartz: FakeQuartz) -> None:
    """Telugu has no keycode on a US layout; the unicode path is the one that types it."""
    backend = QuartzBackend(quartz)
    backend.post(OSEvent(kind="unicode", text="నమస్తే"))
    typed = [event for _, event in quartz.posted]
    assert [event.fields["down"] for event in typed] == [True, False]
    assert "".join(event.text or "" for event in typed[::2]) == "నమస్తే"
    assert all(event.units == len((event.text or "").encode("utf-16-le")) // 2 for event in typed)


def test_text_is_split_at_the_chunk_limit_in_utf16_units() -> None:
    """An emoji is two units, so a chunker that counted characters would overflow."""
    text = "a" * 19 + "🙂" + "b" * 5
    chunks = _chunks(text, TYPE_CHUNK)
    assert "".join(chunks) == text
    for chunk in chunks:
        assert len(chunk.encode("utf-16-le")) // 2 <= TYPE_CHUNK
    assert chunks[0] == "a" * 19  # the emoji does not fit beside 19 characters


def test_a_scroll_carries_line_units_and_both_axes(quartz: FakeQuartz) -> None:
    backend = QuartzBackend(quartz)
    backend.post(OSEvent(kind="scroll", x=3.0, y=4.0, dy=-2, dx=1))
    scroll = quartz.posted[-1][1]
    assert scroll.kind == "scroll"
    assert (scroll.fields["unit"], scroll.fields["count"]) == (1, 2)
    assert scroll.fields["deltas"] == (-2, 1)


def test_an_unknown_event_kind_is_refused(quartz: FakeQuartz) -> None:
    backend = QuartzBackend(quartz)
    with pytest.raises(ValueError):
        backend.post(OSEvent(kind="teleport"))


def test_the_refusal_names_the_pane_a_person_has_to_open() -> None:
    """A Mac without the grant drops every event, so the product refuses in words."""
    assert "Accessibility" in REFUSAL
    assert "System Settings" in REFUSAL
    assert "drops" in REFUSAL  # the reason, not just the pane: a silent drop looks like success


def test_available_is_false_without_the_post_events_grant(monkeypatch: pytest.MonkeyPatch) -> None:
    import drishti.act.macos as mac

    monkeypatch.setattr(mac, "_quartz", lambda: FakeQuartz())
    monkeypatch.setattr(mac, "trusted", lambda: False)
    assert mac.available() is False
    monkeypatch.setattr(mac, "trusted", lambda: True)
    assert mac.available() is True


def test_the_live_backend_refuses_on_a_mac_without_the_grant(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dispatch, not just the module: a session must not get a backend that posts
    into nothing."""
    import drishti.act.backend as dispatch
    import drishti.act.macos as mac

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(mac, "available", lambda: False)
    with pytest.raises(RuntimeError) as raised:
        dispatch.live_backend()
    assert "Accessibility" in str(raised.value)

    monkeypatch.setattr(mac, "available", lambda: True)
    monkeypatch.setattr(mac, "_quartz", lambda: FakeQuartz())
    backend = dispatch.live_backend()
    assert isinstance(backend, QuartzBackend)
