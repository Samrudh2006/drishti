"""Post-action read-back confirms text typed once and refuses done on unchanged windows."""

from __future__ import annotations

from drishti.engine.verify_action import can_report_done, verify_typed_once


def test_typed_once_passes() -> None:
    res = verify_typed_once(before="", after="hello from a real laptop", expected="hello from a real laptop")
    assert res.ok is True
    assert res.state == "ok"


def test_typed_twice_fails_as_duplicated() -> None:
    res = verify_typed_once(
        before="",
        after="hello from a real laptophello from a real laptop",
        expected="hello from a real laptop",
    )
    assert res.ok is False
    assert res.state == "duplicated"
    assert "2 times" in res.reason


def test_unchanged_field_fails() -> None:
    res = verify_typed_once(before="existing", after="existing", expected="hello")
    assert res.ok is False
    assert res.state == "unchanged"


def test_unobserved_field_never_passes() -> None:
    res = verify_typed_once(before="", after=None, expected="hello")
    assert res.ok is False
    assert res.state == "unobserved"


def test_cannot_report_done_when_window_did_not_change() -> None:
    assert can_report_done(window_changed=False).ok is False
    assert can_report_done(window_changed=True).ok is True
