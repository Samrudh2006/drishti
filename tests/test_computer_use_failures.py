"""The computer-use adapter names itself, and says whether a failure is worth a retry.

It had two failures that carried nothing: a missing key raised a bare
`ProviderError`, and an error event raised another, so both reached a person named by
the runner's fallback rather than by the adapter, and neither said whether asking
again could help. The stream also went to the wire without naming itself, so a
transport failure came back unnamed too.

Every test here fails when the change is removed: the failure is then either absent
(`failure is None`) or carries no name.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.engine.provider import errors, gemini_computer_use
from drishti.engine.provider.base import ProviderError
from drishti.engine.types import Message

MESSAGES = [Message("user", "click Save")]
MODEL = "gemini-2.5-computer-use-preview"


def refusal(provider: Any) -> ProviderError:
    async def run() -> None:
        async for _ in provider.stream(MESSAGES, max_tokens=600):
            pass

    with pytest.raises(ProviderError) as caught:
        asyncio.run(run())
    return caught.value


def test_the_computer_use_adapter_with_no_key_names_itself() -> None:
    provider = gemini_computer_use.GeminiComputerUseProvider(model=MODEL, api_key=None, thinking_level=None)
    err = refusal(provider)
    assert err.failure is not None
    assert err.failure.name() == f"gemini-computer-use:{MODEL}"
    assert (err.failure.retryable, err.failure.made) == (False, False)
    assert "GEMINI_API_KEY" in err.failure.detail


def computer_use_error(status: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[ProviderError, dict[str, Any]]:
    seen: dict[str, Any] = {}

    def fake_sse(*args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)

        async def events() -> Any:
            yield {"error": {"status": status}}

        return events()

    monkeypatch.setattr(gemini_computer_use, "sse_json", fake_sse)
    provider = gemini_computer_use.GeminiComputerUseProvider(model=MODEL, api_key="k", thinking_level=None)
    return refusal(provider), seen


def test_a_busy_computer_use_model_names_itself_and_says_to_ask_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    err, seen = computer_use_error("UNAVAILABLE", monkeypatch)
    # The stream names this adapter on the wire too, so a transport failure is its own.
    assert seen.get("provider") == "gemini-computer-use"
    assert seen.get("model") == MODEL
    assert err.failure is not None
    assert err.failure.name() == f"gemini-computer-use:{MODEL}"
    assert err.failure.retryable is True
    assert err.failure.advice() == "Try again in a moment."


def test_a_refused_computer_use_request_names_itself_and_says_not_to_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    err, _seen = computer_use_error("PERMISSION_DENIED", monkeypatch)
    assert err.failure is not None
    assert err.failure.name() == f"gemini-computer-use:{MODEL}"
    assert err.failure.retryable is False
    # The row's way back, not one spelling of "will not help": the advice a person reads
    # is the `key_refused` row's fix, so the table stays the only place those words live.
    from drishti import failures

    assert err.failure.advice() == failures.row("key_refused").fix, err.failure.advice()


def test_a_status_nobody_classified_does_not_claim_a_retry_will_help(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    err, _seen = computer_use_error("SOMETHING_NEW", monkeypatch)
    assert err.failure is not None
    assert err.failure.kind == errors.ERROR
    assert err.failure.retryable is False
