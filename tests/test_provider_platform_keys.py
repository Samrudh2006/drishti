"""A model's key call means the client's keys, not the brain's."""

import pytest

from drishti.engine.keys import declare_platform
from drishti.engine.provider.gemini_computer_use import action_to_lines, normalize_gemini_key


@pytest.fixture(autouse=True)
def _undeclare() -> None:
    yield
    declare_platform(None)


def _lines(platform: str) -> list[str]:
    declare_platform(platform)
    return action_to_lines(
        "type_text_at",
        {"x": 10, "y": 10, "text": "hi", "clear_before_typing": True},
        width=100,
        height=100,
    )


def test_select_all_is_ctrl_on_a_windows_client() -> None:
    assert "press ctrl+a" in _lines("windows")


def test_select_all_is_cmd_on_a_macos_client() -> None:
    assert "press cmd+a" in _lines("macos")


def test_select_all_is_ctrl_on_a_linux_client() -> None:
    assert "press ctrl+a" in _lines("linux")


def test_a_delete_means_the_client_delete() -> None:
    """Gemini's own Delete is the forward one on every platform, so it stays that."""
    for platform in ("windows", "macos", "linux"):
        declare_platform(platform)
        assert normalize_gemini_key("delete") == "forwarddelete"


def test_a_plan_written_for_windows_reads_as_windows_keys() -> None:
    """The bug class: a Linux brain must not decide a Windows client's keys."""
    declare_platform("windows")
    lines = action_to_lines(
        "type_text_at",
        {"x": 10, "y": 10, "text": "hi", "clear_before_typing": True},
        width=100,
        height=100,
    )
    assert "press ctrl+a" in lines
    assert "press cmd+a" not in lines
