"""A tool description that names a key has to name one the client has."""

import pytest

from drishti.engine.keys import declare_platform
from drishti.engine.provider.chatgpt import TOOL_DESCRIPTION, tool_description, tool_spec


@pytest.fixture(autouse=True)
def _undeclare() -> None:
    yield
    declare_platform(None)


def test_a_macos_client_gets_the_wording_byte_for_byte() -> None:
    declare_platform("macos")
    assert tool_description() == TOOL_DESCRIPTION
    assert tool_description("macos") == TOOL_DESCRIPTION


def test_a_windows_client_is_not_taught_a_command_key() -> None:
    declare_platform("windows")
    text = tool_description()
    assert "cmd" not in text
    assert "press ctrl+t" in text
    assert "Mac" not in text


def test_a_linux_client_is_not_taught_a_command_key() -> None:
    declare_platform("linux")
    text = tool_description()
    assert "cmd" not in text
    assert "press ctrl+t" in text


def test_the_spec_carries_the_platform_wording() -> None:
    declare_platform("windows")
    assert tool_spec()["description"] == tool_description()
    assert tool_spec()["name"] == "drishti_commands"
