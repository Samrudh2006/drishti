"""The screen: what the capture path hands over, and the two rules that bound it.

Every service line that says "the screen" is downstream of this surface. The two
rules that make that a bounded disclosure rather than a warning - a frame is masked
to the app being shared, and no frame is sent while a password field in it may have
focus - are asserted here, in the words a person reads.
"""

from __future__ import annotations

from drishti.config import Config
from drishti.disclosure import ADDRESS_FIELDS, ROLES, SURFACES, services, text, unclaimed


def test_every_capture_field_has_a_role() -> None:
    assert unclaimed("capture") == []


def test_a_capture_field_that_loses_its_role_fails_here(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The drift this file owns: the display setting loses the line that names it."""
    import drishti.disclosure as disclosure

    monkeypatch.delitem(disclosure.ROLES, "display")
    assert disclosure.unclaimed("capture") == ["display"]


def test_the_display_is_a_setting_on_this_machine() -> None:
    assert SURFACES["capture"] == ("display",)
    assert ROLES["display"] == ("this machine", "")
    assert "display" not in ADDRESS_FIELDS


def test_the_frame_itself_is_never_a_destination() -> None:
    """There is no field whose value is "send the screen here": the screen travels
    inside the prompt to a service that is already a line of its own."""
    assert all("display" not in service.line() for service in services(Config()))


def test_the_words_bound_the_screen() -> None:
    body = text(Config())
    assert "The screen is sent as pictures" in body
    assert "masked to the app you are sharing" in body
    assert "no frame is sent while a password field" in body


def test_the_planner_line_says_it_receives_the_screen() -> None:
    planner = next(service for service in services(Config()) if service.role == "planner")
    assert "screen" in planner.receives
