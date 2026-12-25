"""Two alerts about a slow pattern, and what is there instead of the pattern.

CodeQL's py/polynomial-redos flagged two places on 24 December: `builtin_plan.py:101`
(#221) and `client/setup.py:2113` (#203). Both are patterns over a value that comes from
outside - a spoken message, a URL path - so both were worth removing even though the
timings below say neither could be made slow on this machine's CPython: a pattern that
cannot be slow is one that is not there, and the cap that was meant to bound the first
one was on a different string from the one the pattern read.

The timings are the guard. They are generous by two orders of magnitude against what is
measured today, so they catch a return of the blowup rather than the noise of a loaded
machine.
"""

from __future__ import annotations

import time

import pytest

from drishti.builtin_plan import MAX_RAW_CHARS, parse_builtin
from drishti.client.setup import asset_name_ok

SLOW = 100.0  # 100 ms: what a person would notice, and 200x today's figure


def timed(call):
    started = time.perf_counter()
    result = call()
    return result, (time.perf_counter() - started) * 1000


@pytest.mark.parametrize(
    "message",
    [
        "note" + " " * 1_000_000 + "saying",
        "note:" + " " * 1_000_000,
        "type in notepad" + " " * 1_000_000,
        "note" + " " * 200_000 + ":",
    ],
)
def test_a_message_of_padding_is_refused_before_a_pattern_reads_it(message: str) -> None:
    """The collapsed cap did not bound the raw text; this one does, and it comes first."""
    assert len(message) > MAX_RAW_CHARS
    result, took = timed(lambda: parse_builtin(message))
    assert result is None
    assert took < SLOW, f"a padded message cost {took:.1f} ms"


@pytest.mark.parametrize(
    "said, body",
    [
        ("make a note: buy milk", "buy milk"),
        ("note: buy milk", "buy milk"),
        ("note saying buy milk", "buy milk"),
        ("note that reads buy milk", "buy milk"),
        ("note in notepad: buy milk", "buy milk"),
        ("write in notepad: buy milk", "buy milk"),
        ("type into notepad buy milk", "buy milk"),
        ("type in notepad - buy milk", "buy milk"),
    ],
)
def test_every_note_phrasing_still_reads_the_same_body(said: str, body: str) -> None:
    """Narrowing the pattern must not narrow what a person can say."""
    plan = parse_builtin(said)
    assert plan is not None, said
    assert plan.kind == "note"
    assert plan.note_text == body


@pytest.mark.parametrize(
    "name, served",
    [
        ("idle.png", True),
        ("state-1.jpg", True),
        ("a.png", True),
        ("IDLE.png", False),
        ("idle.PNG", False),
        ("idle.gif", False),
        ("idle", False),
        (".png", False),
        ("idle..png", False),
        ("../idle.png", False),
        ("idle png", False),
        ("idle.png.png", False),
        ("idle\u0131.png", False),
    ],
)
def test_an_asset_name_is_a_plain_name(name: str, served: bool) -> None:
    assert asset_name_ok(name) is served, name


def test_a_hundred_thousand_dashes_is_answered_without_a_pattern() -> None:
    result, took = timed(lambda: asset_name_ok("-" * 200_000))
    assert result is False
    assert took < 50.0, f"a padded asset name cost {took:.1f} ms"
