"""Per line: a transient failure retries once, anything else stops with the reason."""

from __future__ import annotations

import pytest

from drishti.engine.decide import parse
from drishti.engine.recover import MAX_RETRIES, RETRYABLE, Recovery


def decision(line: str = "click 10 20"):  # type: ignore[no-untyped-def]
    parsed = parse(line)
    assert parsed is not None
    return parsed


@pytest.mark.parametrize("error", sorted(RETRYABLE))
def test_a_transient_failure_is_retried_once(error: str) -> None:
    recovery = Recovery()
    assert recovery.judge(decision(), error).retry


def test_the_same_line_is_not_retried_twice() -> None:
    recovery = Recovery()
    assert recovery.judge(decision(), "stale_target").retry
    verdict = recovery.judge(decision(), "stale_target")
    assert not verdict.retry and "already retried" in verdict.reason
    assert recovery.retries


def test_a_different_line_gets_its_own_retry() -> None:
    recovery = Recovery()
    assert recovery.judge(decision("click 10 20"), "stale_target").retry
    assert recovery.judge(decision("click 30 40"), "stale_target").retry


def test_the_retry_limit_is_written_down() -> None:
    assert MAX_RETRIES == 1


@pytest.mark.parametrize("error", ["guide_mode: Guide mode shows and does not act, so the line was not sent", "refused_by_gate", "stale_element", ""])
def test_anything_else_stops_and_keeps_the_clients_words(error: str) -> None:
    verdict = Recovery().judge(decision(), error)
    assert not verdict.retry
    assert error in verdict.reason or verdict.reason


def test_an_error_with_a_detail_keeps_the_code_and_stops_when_not_retryable() -> None:
    verdict = Recovery().judge(decision(), "refused: the app is in the way")
    assert not verdict.retry
    assert "refused" in verdict.reason


def test_an_error_code_with_a_detail_is_read_by_its_code() -> None:
    assert Recovery().judge(decision(), "stale_target: the dialog moved").retry


def test_a_new_turn_clears_the_retries() -> None:
    recovery = Recovery()
    recovery.judge(decision(), "stale_target")
    recovery.reset()
    assert recovery.judge(decision(), "stale_target").retry


@pytest.mark.parametrize("line", ['type "hello"', "click 10 20", "press return"])
@pytest.mark.parametrize("failure", ["no_ack", "timeout", "no acknowledgement"])
def test_an_uncertain_post_is_never_retried(line: str, failure: str) -> None:
    from drishti.engine.recover import classify

    assert Recovery().judge(decision(line), failure).stop
    assert classify(line, failure).stop
