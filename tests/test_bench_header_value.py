"""A header the upstream hands us cannot split the reply we write.

CodeQL py/http-response-splitting, alert #177, at evals/voice_repeat/bench.py:248: the
benchmark's proxy copied the upstream's Content-Type straight into its own reply. A
value carrying a line break ends the header block early, and whatever follows is read
as headers of the reply - so the upstream, not the proxy, would decide what our reply
says.

The value is cut at the first line break now, and anything unprintable goes with it.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals" / "voice_repeat"))
from bench import safe_header_value  # noqa: E402

PLAIN = "application/json"


def test_a_value_cannot_carry_a_header_of_its_own() -> None:
    hostile = "text/plain\r\nX-Injected: yes"
    assert safe_header_value(hostile, PLAIN) == "text/plain"
    assert "\r" not in safe_header_value(hostile, PLAIN)
    assert "\n" not in safe_header_value(hostile, PLAIN)


def test_a_bare_newline_is_cut_too() -> None:
    assert safe_header_value("text/event-stream\nX-Injected: yes", PLAIN) == "text/event-stream"


def test_a_value_that_is_only_a_break_falls_back() -> None:
    assert safe_header_value("\r\n", PLAIN) == PLAIN
    assert safe_header_value("", PLAIN) == PLAIN
    assert safe_header_value(None, PLAIN) == PLAIN


def test_an_ordinary_value_is_untouched() -> None:
    assert safe_header_value("application/json; charset=utf-8", PLAIN) == "application/json; charset=utf-8"
    assert safe_header_value("  text/plain  ", PLAIN) == "text/plain"
