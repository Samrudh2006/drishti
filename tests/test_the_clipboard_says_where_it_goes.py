"""The clipboard question names the address its contents go to.

"Read the clipboard?" is answerable only by someone who already knows where the answer
goes. The person reading the pill does not: the clipboard's contents become part of the
prompt, and the prompt goes to whichever model answers. So the sentence says the address
when the answer is a company, and says this machine when it is not.

The failure this file is built against is not a wrong word, it is a right word nobody
supplies: a sentence that names the destination is worth nothing if the gate is never
told it, and then every served session asks the friendlier question instead. The last
test here is the one that holds that wire.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from drishti import disclosure
from drishti.config import Config
from drishti.engine.commands import Command, parse_line
from drishti.engine.safety import SafetyGate
from drishti.engine.types import Frame
from tests.hosts import mentions

JPEG = b"\xff\xd8\xff\xd9"


def hosted(**fields: object) -> Config:
    return Config(**{"provider": "openai:gpt-5", **fields})  # type: ignore[arg-type]


def ask_for(config: Config, spec: str = "") -> str:
    """The sentence a person reads for `clipboard read` on this config."""
    return disclosure.clipboard_read_ask(disclosure.planner_destination(config, spec))


def test_a_hosted_planner_is_named_in_the_question() -> None:
    """Named by the address it sends to, not by the vendor's product name."""
    assert disclosure.planner_destination(hosted()) == "api.openai.com"
    said = ask_for(hosted())
    assert mentions(said, "api.openai.com")
    assert "not this machine" in said


def test_a_planner_url_is_named_by_its_host() -> None:
    config = Config(provider="https://api.deepseek.com/v1")
    assert disclosure.planner_destination(config) == "api.deepseek.com"
    assert mentions(ask_for(config), "api.deepseek.com")


def test_the_question_says_what_leaves_and_how() -> None:
    """Not "read the clipboard?": what it holds, and that it goes in the prompt."""
    said = ask_for(hosted())
    assert "whatever you last copied" in said
    assert "as part of the prompt" in said


def test_a_local_model_does_not_hide_the_hosted_planner_behind_it() -> None:
    """The local rung answers first and hands the same prompt on when it fails.

    So a question that said "this machine" while a hosted planner stood behind the local
    one would be a reassurance nobody should give: the clipboard's contents can still
    reach the host, and the sentence has to name it.
    """
    config = hosted(local_llm="ollama:qwen3-vl:2b")
    assert disclosure.planner_destination(config) == "api.openai.com"
    assert mentions(ask_for(config), "api.openai.com")


def test_nothing_hosted_is_left_to_receive_it_is_this_machine() -> None:
    """Offline, or no planner at all: then, and only then, the words stay here."""
    assert disclosure.planner_destination(Config(provider="", local_llm="ollama:qwen3-vl:2b")) == "this machine"
    offline = Config(provider="openai:gpt-5", offline=True)
    assert disclosure.planner_destination(offline) == "this machine"
    assert "on this machine" in ask_for(offline)


def test_a_company_name_pointed_at_loopback_is_this_machine() -> None:
    """`openai-compatible` at 127.0.0.1 is a server on this machine, not a company."""
    config = Config(
        provider="openai-compatible:local",
        base_urls={"openai-compatible": "http://127.0.0.1:8099/v1"},
    )
    assert disclosure.planner_destination(config) == "this machine"


def test_the_vendors_that_run_here_are_the_ones_the_engine_calls_local() -> None:
    """Pin the two lists together: a backend added there must not become a company here."""
    from drishti.engine.local_llm import LOCAL_VENDORS as ENGINE_LOCAL

    assert set(ENGINE_LOCAL) <= set(disclosure.LOCAL_VENDORS)
    assert "demo" in disclosure.LOCAL_VENDORS, "the demo provider is a script in this process"


def test_nothing_configured_claims_no_destination() -> None:
    said = disclosure.clipboard_read_ask("")
    assert "this machine" not in said
    assert "sends it to" not in said


def asked(where: str) -> str:
    """The question the gate puts to a person for `clipboard read`, given a destination."""
    gate = SafetyGate(decider=None, live=True)
    gate.clipboard_destination = where
    said: list[str] = []

    async def hook(cmd: Any, verdict: Any) -> bool:
        said.append(verdict.reason)
        return False  # an unanswered question: this test is about the words, not the answer

    gate.confirm = hook
    cmd = parse_line("clipboard read")
    assert isinstance(cmd, Command)
    asyncio.run(gate.check(cmd, Frame(jpeg=JPEG, width=320, height=200, t=0.0), targets=[]))
    assert len(said) == 1, "clipboard read must ask exactly once"
    return said[0]


def test_the_gate_asks_with_the_sentence_it_was_given() -> None:
    assert mentions(asked("api.deepseek.com"), "api.deepseek.com")


def test_the_gate_that_was_told_nothing_claims_nothing() -> None:
    said = asked("")
    assert "this machine" not in said
    assert "sends it to" not in said


def test_the_served_session_tells_the_gate_where_the_words_go(tmp_path: Path) -> None:
    """The wire, not the sentence: a gate nobody told asks the friendlier question.

    Mutation: drop the assignment in `Session.brain` and this fails while every other
    test in this file stays green, which is the shape of a control nothing calls.
    """
    from drishti.server.session import Session
    from tests.test_engine_vendored_parity import Provider

    session = Session(Config(data_dir=str(tmp_path / "hosted"), provider="openai:gpt-5"))
    try:
        gate = session.brain(model=Provider([]), planning=True).gate
        assert gate.clipboard_destination == "api.openai.com"
    finally:
        if session.telemetry is not None:
            session.telemetry.close()

    local = Session(
        Config(
            data_dir=str(tmp_path / "local"),
            provider="openai:gpt-5",
            local_llm="ollama:qwen3-vl:2b",
        )
    )
    try:
        # A local model does not remove the hosted planner behind it: the wire carries
        # the host, because the host can still receive the prompt.
        assert local.brain(model=Provider([]), planning=True).gate.clipboard_destination == "api.openai.com"
    finally:
        if local.telemetry is not None:
            local.telemetry.close()

    offline = Session(Config(data_dir=str(tmp_path / "offline"), provider="openai:gpt-5", offline=True))
    try:
        assert offline.brain(model=Provider([]), planning=True).gate.clipboard_destination == "this machine"
    finally:
        if offline.telemetry is not None:
            offline.telemetry.close()
