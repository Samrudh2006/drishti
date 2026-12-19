"""What a provider failure is, and whether asking again can help.

One table decides the question for every adapter. The statuses are the ones a
server answers with, and the transport errors are the ones httpx raises when the
request never got there or the reply broke: the first is the server's trouble,
the second is not a timeout and must not be reported as one.
"""

from __future__ import annotations

import httpx
import pytest

from drishti.engine.provider import errors


RETRYABLE = [408, 409, 425, 429, 500, 501, 502, 503, 504, 507, 599]
PERMANENT = [400, 401, 403, 404, 405, 422, 451]


@pytest.mark.parametrize("status", RETRYABLE)
def test_a_server_side_status_is_worth_another_try(status: int) -> None:
    failure = errors.status_failure(status, "whatever came back", host="api.example.com")
    assert failure.retryable is True
    assert failure.made is True
    assert failure.advice() == "Try again in a moment."


@pytest.mark.parametrize("status", PERMANENT)
def test_a_request_side_status_is_not(status: int) -> None:
    failure = errors.status_failure(status, "whatever came back", host="api.example.com")
    assert failure.retryable is False
    # The property is that the advice does not send them round again. What it says
    # instead is the row's own way back (`key_refused` for a 401), not a restatement.
    assert "try again" not in failure.advice().lower(), failure.advice()


def test_each_status_is_named_for_what_it_means() -> None:
    kinds = {status: errors.status_failure(status, "x").kind for status in (408, 409, 425, 429, 401, 403, 404, 400, 500)}
    assert kinds == {
        408: errors.STALLED,
        409: errors.CONFLICT,
        425: errors.NOT_READY,
        429: errors.RATE_LIMITED,
        401: errors.AUTH,
        403: errors.AUTH,
        404: errors.NOT_FOUND,
        400: errors.REQUEST,
        500: errors.SERVER,
    }


def test_a_wrong_key_says_the_key_is_the_problem() -> None:
    failure = errors.status_failure(401, "HTTP 401 from api.example.com: bad key", provider="openai", model="gpt-6")
    # The way back comes from the `key_refused` row: an action, not a restatement.
    from drishti.failures import row as failure_row

    assert failure.advice() == failure_row("key_refused").fix
    assert failure.name() == "openai:gpt-6"


def test_a_missing_model_name_says_the_name_is_the_problem() -> None:
    failure = errors.status_failure(404, "HTTP 404 from api.example.com: no such model", provider="gemini", model="x")
    assert failure.advice() == "Trying again will not help until the model name is fixed."


def test_a_refused_connection_never_reached_the_model() -> None:
    failure = errors.transport_failure(
        httpx.ConnectError("[Errno 111] Connection refused"), host="127.0.0.1", provider="ollama", model="qwen3-vl:8b"
    )
    assert (failure.kind, failure.retryable, failure.made) == (errors.UNREACHABLE, False, False)
    # `made is False` is the fact; the advice is the `model_unreachable` row's way back.
    from drishti.failures import row as failure_row

    assert failure.advice() == failure_row("model_unreachable").fix
    assert "127.0.0.1" in failure.detail and "Connection refused" in failure.detail


def test_a_connection_that_timed_out_may_connect_next_time_but_still_never_reached_the_model() -> None:
    failure = errors.transport_failure(httpx.ConnectTimeout("timed out"), host="api.example.com", provider="anthropic", model="c")
    assert (failure.kind, failure.retryable, failure.made) == (errors.UNREACHABLE, True, False)
    assert "never reached the model" in failure.advice()


def test_a_reply_that_stopped_coming_reached_the_model_and_may_work_again() -> None:
    read = errors.transport_failure(httpx.ReadTimeout("timed out"), host="api.example.com", provider="gemini", model="g")
    assert (read.kind, read.retryable, read.made) == (errors.TIMEOUT, True, True)
    assert read.advice() == "Try again in a moment."

    broken = errors.transport_failure(
        httpx.RemoteProtocolError("peer closed connection"), host="api.example.com", provider="gemini", model="g"
    )
    assert (broken.kind, broken.retryable, broken.made) == (errors.BROKEN, True, True)


def test_an_address_that_cannot_be_called_is_our_own_configuration() -> None:
    failure = errors.transport_failure(
        httpx.UnsupportedProtocol("Request URL is missing an 'http://' or 'https://' protocol."),
        provider="vllm",
        model="m",
    )
    assert (failure.kind, failure.retryable, failure.made) == (errors.CONFIG, False, False)
    assert "will not help" in failure.advice()


def test_a_failure_names_the_adapter_and_says_both_halves() -> None:
    failure = errors.status_failure(429, "the model server is busy (HTTP 429 after 4 tries, nothing was sent)", provider="openrouter", model="google/x")
    assert failure.sentence() == (
        "Model call failed (openrouter:google/x): the model server is busy "
        "(HTTP 429 after 4 tries, nothing was sent) Try again in a moment."
    )


def test_a_failure_with_no_name_still_has_a_sentence() -> None:
    failure = errors.status_failure(400, "HTTP 400 from api.example.com: bad request")
    assert failure.sentence() == failure.sentence_body()
    assert failure.name() == ""


def test_a_missing_key_is_a_failure_that_no_retry_can_fix() -> None:
    failure = errors.own_failure(
        errors.CONFIG, "no OpenAI API key (set OPENAI_API_KEY)", provider="openai", model="gpt-6"
    )
    assert (failure.retryable, failure.made) == (False, False)
    assert "will not help" in failure.advice()


def test_a_reply_that_was_not_a_reply_is_worth_another_try() -> None:
    failure = errors.own_failure(errors.NO_REPLY, "Anthropic stream ended before message_stop", provider="anthropic", model="c")
    assert failure.retryable is True
    assert failure.made is True
