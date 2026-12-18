"""The local model in the chain the brain actually runs, and the sentence when it hands over.

Three pieces, each with its own reason to exist: the local rung goes first in a
role chain, a local rung that fails says so before the hosted one answers, and a
session with no local model in config builds exactly the provider it built before.
"""

from __future__ import annotations

import asyncio
import tempfile
import types
from typing import Any, AsyncIterator

import pytest

from drishti.config import Config
from drishti.engine import local_llm
from drishti.engine.role_brains import Exhausted, RoleChains, Rung, checked_route, configured_chains
from drishti.engine.types import Message

ROLES = ("router", "vision", "planner")


def answer(chain: RoleChains, call: Any, *, role: str = "router") -> Any:
    """One answer through `chain`, with the rungs it is told to try."""

    async def run() -> Any:
        return await chain.answer(role, [Message("user", "route this")], checked_route, lambda event, **data: None)

    chain.call = call
    return asyncio.run(run())


# ------------------------------------------------------------------------ the chain


def test_the_local_model_is_first_and_the_hosted_hosts_stay_behind_it() -> None:
    chains = configured_chains(groq="k", openrouter="k", local="ollama:qwen3:8b", local_first_seconds=4.0)
    for role in ROLES:
        names = [rung.name for rung in chains.rungs[role]]
        assert names == ["ollama:qwen3:8b", "groq:qwen/qwen3.8-27b", "openrouter:google/gemma-4-26b-a4b-it:free"], role


def test_the_local_rung_is_allowed_the_first_token_budget_and_more_for_the_turn() -> None:
    rung = configured_chains(local="llamacpp:local", local_first_seconds=9.0).rungs["vision"][0]
    assert (rung.vendor, rung.model) == ("llamacpp", "local")
    assert (rung.first_seconds, rung.seconds) == (9.0, 54.0)


def test_no_local_model_means_the_chain_it_had_before() -> None:
    assert configured_chains().rungs["vision"] == ()
    assert [rung.vendor for rung in configured_chains(groq="k").rungs["vision"]] == ["groq"]


def test_a_hosted_spec_is_not_accepted_as_the_local_one() -> None:
    with pytest.raises(ValueError) as caught:
        configured_chains(local="openrouter:google/gemini-3.1-flash-lite")
    assert "is not a local backend" in str(caught.value)
    with pytest.raises(ValueError):
        configured_chains(local="ollama:")


# -------------------------------------------------------------------- the handover


def test_a_local_rung_that_fails_says_so_before_the_hosted_one_answers() -> None:
    said: list[str] = []
    called: list[str] = []

    async def call(rung: Rung, role: str, messages: Any, frames: Any, limit: int) -> AsyncIterator[str]:
        called.append(rung.name)
        if rung.vendor == "ollama":
            raise local_error()
        yield '{"route":"screen"}'

    async def tell(sentence: str) -> None:
        said.append(sentence)

    chains = configured_chains(local="ollama:qwen3:8b", groq="k", on_handover=tell)
    assert answer(chains, call) == "screen"
    assert called == ["ollama:qwen3:8b", "groq:qwen/qwen3.8-27b"]
    assert said == ["Local model ollama:qwen3:8b did not answer; answering with groq:qwen/qwen3.8-27b instead."]


def test_a_local_rung_that_answers_says_nothing() -> None:
    said: list[str] = []

    async def call(rung: Rung, role: str, messages: Any, frames: Any, limit: int) -> AsyncIterator[str]:
        yield '{"route":"screen"}'

    async def tell(sentence: str) -> None:
        said.append(sentence)

    chains = configured_chains(local="ollama:qwen3:8b", groq="k", on_handover=tell)
    assert answer(chains, call) == "screen"
    assert said == []


def test_a_local_rung_that_is_unusable_is_named_as_such() -> None:
    said: list[str] = []

    async def call(rung: Rung, role: str, messages: Any, frames: Any, limit: int) -> AsyncIterator[str]:
        if rung.vendor == "ollama":
            yield '{"route":"made-up"}'
            return
        yield '{"route":"screen"}'

    async def tell(sentence: str) -> None:
        said.append(sentence)

    chains = configured_chains(local="ollama:qwen3:8b", groq="k", on_handover=tell)
    assert answer(chains, call) == "screen"
    assert said == [
        "Local model ollama:qwen3:8b answered with something unusable; answering with groq:qwen/qwen3.8-27b instead."
    ]


def test_a_local_model_with_nothing_behind_it_says_that_too() -> None:
    said: list[str] = []

    async def call(rung: Rung, role: str, messages: Any, frames: Any, limit: int) -> AsyncIterator[str]:
        raise local_error()
        yield ""  # pragma: no cover - a generator that always raises

    async def tell(sentence: str) -> None:
        said.append(sentence)

    chains = configured_chains(local="ollama:qwen3:8b", on_handover=tell)
    with pytest.raises(Exhausted):
        answer(chains, call)
    assert said == ["Local model ollama:qwen3:8b did not answer, and there is no hosted provider behind it."]


def local_error() -> Exception:
    from drishti.engine.provider.base import ProviderError

    return ProviderError("ollama did not answer at http://127.0.0.1:11434")


# ------------------------------------------------------------------------- the pair


def test_a_session_with_no_local_model_gets_the_provider_it_always_had() -> None:
    hosted = object()
    assert local_llm.pair(Config(), hosted) is hosted  # type: ignore[arg-type]


def test_a_ready_local_model_is_wrapped_around_the_hosted_one() -> None:
    config = Config()
    config.local_llm = "ollama:qwen3:8b"
    config.local_first_token_s = 6.0
    hosted = types.SimpleNamespace(name="hosted:model")
    paired = local_llm.pair(
        config,
        hosted,
        state=local_llm.LocalState("ready", ("qwen3:8b",)),  # type: ignore[arg-type]
    )
    assert isinstance(paired, local_llm.LocalFirst)
    assert paired.local.name == "ollama:qwen3:8b"
    assert paired.name == "ollama:qwen3:8b then hosted:model"
    assert paired.budget == 6.0
    assert paired.hosted is hosted


def test_a_local_model_that_is_not_there_leaves_the_hosted_provider_alone() -> None:
    config = Config()
    config.local_llm = "ollama:qwen3:8b"
    hosted = object()
    assert (
        local_llm.pair(config, hosted, state=local_llm.LocalState("not running", ()))  # type: ignore[arg-type]
        is hosted
    )


def test_a_session_wraps_the_provider_only_when_the_person_named_a_local_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from drishti.server.session import Session

    class Socket:
        async def send(self, payload: str) -> None:
            pass

    def session(local: str) -> Any:
        config = Config(data_dir=tempfile.mkdtemp())
        config.provider = "fake:demo"
        config.decider = "local"
        config.local_llm = local
        return Session(config, Socket())

    plain = session("")
    brain = plain.brain(planning=True)
    assert type(brain.provider).__name__ == "FakeProvider"
    plain.tasks.close()

    monkeypatch.setattr(
        local_llm, "choose", lambda config=None, **kwargs: local_llm.Choice("ollama:qwen3:8b", True, "", "")
    )
    local = session("ollama:qwen3:8b")
    brain = local.brain(planning=True)
    assert isinstance(brain.provider, local_llm.LocalFirst)
    assert brain.provider.local.name == "ollama:qwen3:8b"
    assert brain.provider.hosted.name == "demo:scripted"
    local.tasks.close()


def test_an_instant_command_does_not_probe_a_local_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """`brain().raw(...)` is built per instant command: it must not wait on a probe."""
    from drishti.server.session import Session

    class Socket:
        async def send(self, payload: str) -> None:
            pass

    calls: list[str] = []

    def choose(config: Any = None, **kwargs: Any) -> Any:
        calls.append("probe")
        return local_llm.Choice("ollama:qwen3:8b", True, "", "")

    monkeypatch.setattr(local_llm, "choose", choose)
    config = Config(data_dir=tempfile.mkdtemp())
    config.provider = "fake:demo"
    config.decider = "local"
    config.local_llm = "ollama:qwen3:8b"
    session = Session(config, Socket())
    try:
        instant = session.brain()
        assert type(instant.provider).__name__ == "FakeProvider"
        assert calls == []
        planned = session.brain(planning=True)
        assert isinstance(planned.provider, local_llm.LocalFirst)
        assert calls == ["probe"]
    finally:
        session.tasks.close()
