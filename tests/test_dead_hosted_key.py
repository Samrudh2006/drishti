"""A key that is present but refused must not cost the person the model on their machine.

The case, in full: a hosted key sits in the environment, so `hosted_usable()` says yes;
the machine has a vision model pulled and running; the key is dead - expired, revoked,
mistyped. Before this file existed, every turn went to the hosted provider, came back
401, and the run ended "model failed" with a working model on the same machine never
asked. The expiry is not the bug; nothing announced it, and a dead key looked exactly
like a live one to the code that decides where a turn goes.

Two places decide, and both are held here:

* `choose()` and `pair()` - the default setup, where the person never named a local
  model. A refused key has to read the same as no key, or the local model is never
  even considered.
* `LocalFirst` - the handover case, where a slow local model passed the turn to the
  hosted one and the hosted one refused it.

The refusal is remembered for the run, so the next turn does not pay for the same 401.
"""

from __future__ import annotations

from typing import AsyncIterator, Sequence

import pytest

from drishti.config import Config
from drishti.engine import local_llm
from drishti.engine.local_llm import (
    LocalFirst,
    choose,
    clear_refusals,
    is_refusal,
    mark_refused,
    pair,
    refused,
)
from drishti.engine.provider.base import ProviderError
from drishti.engine.provider.errors import AUTH, Failure
from drishti.engine.types import Frame, Message
from tests.local_ollama import FakeOllama, config_for, only_loopback


def _refused_key() -> Failure:
    """What the adapter builds for the body Groq and every other vendor sends."""
    return Failure(
        provider="openrouter",
        model="google/gemini-3.1-flash-lite",
        kind=AUTH,
        retryable=False,
        detail="401 Unauthorized: Invalid API Key",
        status=401,
    )


class RefusedHosted:
    """A hosted provider whose key is dead: every call is a 401 before any text."""

    supports_images = True
    supports_audio_in = False
    name = "openrouter"

    def __init__(self) -> None:
        self.calls = 0

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[object] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        self.calls += 1
        raise ProviderError("401 Unauthorized: Invalid API Key", failure=_refused_key())
        yield ""  # pragma: no cover - the raise above is the whole provider


@pytest.fixture(autouse=True)
def _clean_refusals():
    clear_refusals()
    yield
    clear_refusals()


def test_a_401_is_read_as_a_refusal_and_a_500_is_not() -> None:
    assert is_refusal(ProviderError("401 Unauthorized: Invalid API Key", failure=_refused_key()))
    assert is_refusal(ProviderError("invalid api key"))
    assert not is_refusal(ProviderError("500 Internal Server Error"))
    assert not is_refusal(ProviderError("the model did not answer within 20s"))


def test_a_refused_key_reads_as_no_key_so_the_machine_model_is_chosen(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default setup: a key in the environment, a model on the machine, the key dead."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-a-key-that-was-revoked")
    only_loopback(monkeypatch)
    with FakeOllama(models=("qwen3-vl:2b",)) as server:
        cfg = config_for(server)
        # Before the refusal is known the hosted provider is what a key buys.
        before = choose(cfg)
        assert not before.local, "a live key must keep the hosted provider"

        mark_refused(cfg.provider)
        after = choose(cfg)
        assert after.local, "a refused key left the machine model unused"
        assert after.spec == "ollama:qwen3-vl:2b"
        assert after.reason == "key_refused"
        assert "refused its key" in after.sentence
        assert "Replace the key" in after.sentence


def test_pair_puts_nothing_behind_the_local_model_once_the_key_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """No hosted provider behind it: the local model plans the whole turn, as with no key."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-a-key-that-was-revoked")
    only_loopback(monkeypatch)
    with FakeOllama(models=("qwen3-vl:2b",)) as server:
        cfg = config_for(server)
        mark_refused(cfg.provider)
        chosen = pair(cfg, RefusedHosted(), tell=None)
        assert chosen.name == "ollama:qwen3-vl:2b", f"paired with a dead provider: {chosen.name}"
        assert local_llm.answers_alone(cfg), "the local model should plan alone, not behind a dead key"


async def _drain(provider, text: str) -> str:
    message = Message(role="user", content=text)
    return "".join([chunk async for chunk in provider.stream([message])])


class SlowThenLocal:
    """A local model that misses the first turn and answers the second.

    This is the handover case with the timing taken out of it: the local attempt fails
    for a reason that is not the key (a server that was starting), so `LocalFirst`
    hands the turn to the hosted provider - and the hosted provider's key is dead.
    """

    supports_images = True
    supports_audio_in = False
    name = "ollama:qwen3-vl:2b"

    def __init__(self) -> None:
        self.calls = 0

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[object] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        self.calls += 1
        if self.calls == 1:
            raise ProviderError("connection refused")
            yield ""  # pragma: no cover - the raise above is the first turn
        yield 'done "answered by the local model"\n'


def test_a_refusal_mid_run_hands_the_turn_back_to_the_local_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """The handover case: the local attempt missed, the turn went to hosted, the key is dead."""
    only_loopback(monkeypatch)
    told: list[str] = []

    async def tell(sentence: str) -> None:
        told.append(sentence)

    local = SlowThenLocal()
    hosted = RefusedHosted()
    paired = LocalFirst(local, hosted, budget=4.0, tell=tell)

    import asyncio

    reply = asyncio.run(_drain(paired, "click 100 100"))

    assert "answered by the local model" in reply, "the turn was not answered by the local model"
    assert hosted.calls == 1, "the hosted provider should be tried once, then demoted"
    assert local.calls == 2, "the local model was not asked again after the refusal"
    assert refused("openrouter"), "the refused provider was not demoted for the run"
    assert told and "refused its key" in told[-1]
    assert paired.answering is local


def test_a_refused_provider_is_not_paired_again_on_the_next_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    """The demotion lasts the run: the next turn goes straight to the local model."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-a-key-that-was-revoked")
    only_loopback(monkeypatch)
    with FakeOllama(models=("qwen3-vl:2b",)) as server:
        cfg = config_for(server)
        hosted = RefusedHosted()
        mark_refused(hosted.name)
        assert local_llm.hosted_usable(cfg, hosted) is False
        second = pair(cfg, hosted, tell=None)
        assert second.name == "ollama:qwen3-vl:2b"


def test_a_live_key_is_untouched_by_the_refusal_machinery(monkeypatch: pytest.MonkeyPatch) -> None:
    """The three cases that must not change: a key that answers keeps the turn."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-live")
    only_loopback(monkeypatch)
    with FakeOllama(models=("qwen3-vl:2b",)) as server:
        cfg = config_for(server)
        choice = choose(cfg)
        assert not choice.local
        assert choice.spec == cfg.provider
        assert local_llm.hosted_usable(cfg, RefusedHosted()) is True


def test_a_whole_run_with_a_dead_key_answers_from_the_machine_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The finding, end to end: a key in the environment, dead, and a model on the machine.

    This is the shape that had no test: `drishti run` with a hosted key present, so
    nothing treats it as "no key", and the hosted provider answering 401 on every call.
    The run has to finish on the local model rather than ending "model failed", and the
    frame has to reach that model.
    """
    from tests.local_ollama import run_session

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-a-key-that-was-revoked")
    blocked = only_loopback(monkeypatch)
    script = 'done "answered by the local model"\n'
    with FakeOllama(models=("qwen3-vl:2b",), replies=(script,)) as server:
        cfg = config_for(
            server,
            data_dir=str(tmp_path / "data"),
            runs_dir=str(tmp_path / "runs"),
            risk_check="off",
        )
        (tmp_path / "data").mkdir()
        (tmp_path / "runs").mkdir()
        real_pair = local_llm.pair

        def pair_with_a_dead_key(config, hosted, **kwargs):
            # The hosted provider the session would have built, with a key that is refused.
            return real_pair(config, RefusedHosted(), **kwargs)

        monkeypatch.setattr(local_llm, "pair", pair_with_a_dead_key)
        code = run_session(cfg, monkeypatch, ["run", "--text", "click the button", "--no-tap"])
        assert server.requests, "the local model was never asked"
        assert server.models_asked() == ["qwen3-vl:2b"]
    assert blocked == [], f"something tried to leave the machine: {blocked}"
    assert code == 0, f"the run ended {code} instead of finishing on the local model"
