"""The disclosure screen and the clipboard question name the same host.

Two surfaces read one config: `drishti disclosure` lists where everything goes, and the
question before `clipboard read` names the address the clipboard's contents are sent to.
They were reading it two ways - the screen said "openai", the question said
api.openai.com - so a person comparing them had to decide which one to believe. One
function answers both now, and this file holds the pair together.

Mutation: give `services()` back its own `destination(spec)` and the first test fails
while the clipboard question still names the host, which is the drift this pins.
"""

from __future__ import annotations

from drishti import disclosure
from drishti.config import Config


def test_the_screen_and_the_question_name_the_same_host() -> None:
    config = Config(provider="openai:gpt-5")
    assert disclosure.planner_destination(config) == "api.openai.com"
    assert "planner -> api.openai.com:" in disclosure.text(config)


def test_a_local_model_still_names_the_host_the_screen_names() -> None:
    """The local rung sits in front of the hosted one, so both surfaces name the host."""
    config = Config(provider="openai:gpt-5", local_llm="ollama:qwen3-vl:2b")
    assert disclosure.planner_destination(config) == "api.openai.com"
    assert "planner -> api.openai.com:" in disclosure.text(config)


def test_the_planner_line_is_the_shared_resolver() -> None:
    config = Config(provider="https://api.deepseek.com/v1", decider="openai:gpt-5-mini")
    lines = {service.role: service.destination for service in disclosure.services(config)}
    assert lines["planner"] == "api.deepseek.com"
    assert lines["safety check"] == "api.openai.com"


def test_a_vendor_with_no_configured_address_keeps_its_name() -> None:
    """A limit, said out loud: no base URL for the name means the name is all there is.

    The pointer's vendor has no entry in the default base URLs, so the screen can only
    name it. That is honest - a company's name, not a host - and it is the one line this
    change cannot resolve.
    """
    config = Config()
    assert "pointer -> gemini-computer-use:" in disclosure.text(config)
