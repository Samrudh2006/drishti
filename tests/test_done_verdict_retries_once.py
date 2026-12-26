"""A verifier's busy reply is asked again once before the run is called unverified.

The model tier of the done check is one call, bounded by VERDICT_TIMEOUT_S. When that
call comes back busy, 5xx or timed out, the old code swallowed it and returned None,
so a task that had done its work ended "done with no verdict" because the provider had
a bad minute. It is asked once more inside VERDICT_RETRY_S of the first attempt, and if
that fails too the answer is still None - unverified, never a guess that the work was
done.
"""

from __future__ import annotations

from typing import Any

import pytest

from drishti.engine import adapter


class Config:
    done_model_verdict = True


class Answer:
    def __init__(self, probability: float) -> None:
        self.probability = probability


class Decider:
    """A model that fails a chosen number of times before it answers."""

    def __init__(self, failures: int, probability: float = 0.9) -> None:
        self.failures = failures
        self.probability = probability
        self.calls = 0

    async def decide(self, questions: Any, text: str = "", images: Any = None) -> list[Any]:
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError("the provider is busy: 503")
        return [Answer(self.probability)]


def brain(decider: Any) -> Any:
    """Only what the done verdict reads: no table, a config, and a decider."""
    built = adapter.OurBrain.__new__(adapter.OurBrain)
    built.elements = None
    built.decider = decider
    built.config = Config()
    built._ask_for_a_fresh_table = lambda: None  # type: ignore[method-assign]
    return built


def test_a_busy_reply_is_asked_again_once() -> None:
    model = Decider(failures=1)
    verdict = brain(model)._done_verdict("send the message")("sent")
    assert verdict == pytest.approx(0.9), verdict
    assert model.calls == 2, model.calls


def test_a_provider_that_stays_busy_ends_unverified_not_done() -> None:
    model = Decider(failures=9)
    verdict = brain(model)._done_verdict("send the message")("sent")
    assert verdict is None, verdict
    assert model.calls == 2, "one retry, not a loop"
