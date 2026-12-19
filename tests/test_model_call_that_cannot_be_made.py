"""A model call that could not be made is its own ending.

Not a timeout: nothing was slow, the request never got there. Not an unverified
task: nothing claimed an effect. Not a raw httpx exception either. It is an error
that names the adapter and says whether asking again can help, on both loops the
product can run.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from drishti.clock import SessionClock
from drishti.engine.adapter import OurBrain, Result
from drishti.engine.provider.base import ProviderError
from drishti.engine.provider.errors import own_failure, status_failure
from drishti.engine.safety import SafetyGate
from drishti.engine.tasks import TaskStore
from drishti.killswitch import KillSwitch
from drishti.server.session import failure_message

vendored = pytest.importorskip("drishti.brain.loop")
from tests.test_engine_vendored_parity import Brain, BrainConfig, Ring, Sink  # noqa: E402

NAME = "openrouter:google/gemini-3.1-flash-lite"
REQUEST = httpx.Request("POST", "https://api.example.com/v1/chat/completions")


class Broken:
    """A provider whose model call fails the way a wire can: it raises."""

    name = NAME
    supports_images = True
    supports_audio_in = False

    def __init__(self, exc: BaseException) -> None:
        self.exc = exc
        self.calls = 0

    def stream(self, messages: Any, *, images: Any = (), tools: Any = (), max_tokens: int = 800) -> Any:
        self.calls += 1

        async def gen() -> Any:
            raise self.exc
            yield ""  # pragma: no cover - a generator that raises is still a generator

        return gen()


def ours(exc: BaseException) -> OurBrain:
    return OurBrain(
        provider=Broken(exc),
        decider=None,
        ring=Ring(),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(
            dry_run=False,
            verify_done=False,
            max_turns=2,
            early_done_threshold=None,
            done_needs_change=False,
        ),
        printer=lambda message: None,
    )


def theirs(exc: BaseException) -> Any:
    return Brain(
        provider=Broken(exc),
        decider=None,
        ring=Ring(),
        executor=Sink(),
        gate=SafetyGate(),
        clock=SessionClock(),
        tasks=TaskStore(),
        killswitch=KillSwitch(),
        config=BrainConfig(
            dry_run=False,
            verify_done=False,
            max_turns=2,
            early_done_threshold=None,
            done_needs_change=False,
        ),
        printer=lambda message: None,
    )


CONNECT = httpx.ConnectError("[Errno 111] Connection refused", request=REQUEST)


def test_a_refused_connection_ends_our_run_as_an_error_naming_the_model() -> None:
    result = asyncio.run(ours(CONNECT).run("open the folder"))
    assert isinstance(result, Result)
    assert result.status == "error"
    assert result.failed_model == NAME
    message = failure_message(result)
    assert message.startswith(f"Model call failed ({NAME}): could not reach api.example.com")
    from drishti.failures import row as failure_row

    assert failure_row("model_unreachable").fix in message
    assert "Connection refused" in message


def test_a_refused_connection_is_not_a_timeout_and_not_unverified() -> None:
    result = asyncio.run(ours(CONNECT).run("open the folder"))
    assert result.status not in ("timeout", "unverified", "stuck")
    assert result.error, "a failed model call always has a reason"
    assert "did not answer in time" not in result.error


def test_a_raw_transport_exception_does_not_escape_to_the_caller() -> None:
    """The run returns a result; it does not raise httpx at whoever asked."""
    result = asyncio.run(ours(CONNECT).run("open the folder"))
    assert "ConnectError" not in (result.error or "")
    assert "httpx" not in (result.error or "")


def test_a_busy_server_says_a_retry_may_help() -> None:
    busy = ProviderError(
        "the model server is busy (HTTP 429 after 4 tries, nothing was sent)",
        failure=status_failure(
            429, "the model server is busy (HTTP 429 after 4 tries, nothing was sent)", provider="openrouter", model="google/gemini-3.1-flash-lite"
        ),
    )
    message = failure_message(asyncio.run(ours(busy).run("open the folder")))
    assert message.endswith("Try again in a moment.")


def test_a_wrong_key_says_a_retry_will_not_help() -> None:
    refused = ProviderError(
        "HTTP 401 from api.example.com: Incorrect API key provided (invalid_api_key)",
        failure=status_failure(
            401,
            "HTTP 401 from api.example.com: Incorrect API key provided (invalid_api_key)",
            provider="openrouter",
            model="google/gemini-3.1-flash-lite",
        ),
    )
    message = failure_message(asyncio.run(ours(refused).run("open the folder")))
    from drishti.failures import row as failure_row

    assert failure_row("key_refused").fix in message


def test_an_adapter_failure_with_no_classification_is_still_named() -> None:
    """An adapter that raised without a failure is not left as a bare sentence."""
    plain = ProviderError("something went wrong at the server")
    result = asyncio.run(ours(plain).run("open the folder"))
    assert result.status == "error"
    assert result.failed_model == NAME
    assert "will not help" in (result.error or "")


def test_the_vendored_loop_ends_the_same_way() -> None:
    result = asyncio.run(theirs(CONNECT).run("open the folder"))
    assert result.status == "error"
    assert result.failed_model == NAME
    from drishti.failures import row as failure_row

    assert failure_row("model_unreachable").fix in (result.error or "")
    assert "ConnectError" not in (result.error or "")
    assert failure_message(result).startswith(f"Model call failed ({NAME}): ")


def test_the_vendored_loop_names_a_missing_key_the_same_way() -> None:
    missing = ProviderError(
        "no OpenRouter API key (set OPENROUTER_API_KEY)",
        failure=own_failure(
            "config",
            "no OpenRouter API key (set OPENROUTER_API_KEY)",
            provider="openrouter",
            model="google/gemini-3.1-flash-lite",
        ),
    )
    result = asyncio.run(theirs(missing).run("open the folder"))
    assert result.status == "error"
    assert result.failed_model == NAME
    assert "Trying again will not help" in (result.error or "")
