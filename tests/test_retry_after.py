"""How long to wait before asking again: the server's answer in either form it comes in.

Retry-After is a number of seconds or an HTTP-date (RFC 9110), and a provider that
answers with a date means "not before then". Ignoring the date form asked again before
the server was willing to answer, which is how a short throttle turns into a long one.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx

from drishti.engine.provider._http import FIRST_WAIT, MAX_WAIT, retry_after_date, wait_seconds


def response(retry_after: str | None = None) -> httpx.Response:
    headers = {} if retry_after is None else {"retry-after": retry_after}
    return httpx.Response(429, headers=headers)


def http_date(seconds_ahead: float) -> str:
    return format_datetime(datetime.now(timezone.utc) + timedelta(seconds=seconds_ahead), usegmt=True)


def test_a_number_of_seconds_is_what_it_says() -> None:
    assert wait_seconds(response("3"), 0) == 3.0


def test_a_number_over_the_cap_is_capped() -> None:
    assert wait_seconds(response("9999"), 0) == MAX_WAIT


def test_a_date_in_the_future_is_the_wait_until_it() -> None:
    waited = wait_seconds(response(http_date(5)), 0)
    assert 3.5 <= waited <= 5.5, waited


def test_a_date_already_past_means_now() -> None:
    assert wait_seconds(response(http_date(-60)), 0) == 0.0


def test_a_date_over_the_cap_is_capped() -> None:
    assert wait_seconds(response(http_date(3600)), 0) == MAX_WAIT


def test_something_that_is_neither_falls_back_to_our_own_backoff() -> None:
    assert wait_seconds(response("soon"), 0) == FIRST_WAIT
    assert wait_seconds(response("soon"), 2) == FIRST_WAIT * 4
    assert wait_seconds(response(None), 1) == FIRST_WAIT * 2


def test_a_date_that_is_not_a_date_is_not_a_wait() -> None:
    assert retry_after_date("not a date") is None
    assert retry_after_date("") is None
