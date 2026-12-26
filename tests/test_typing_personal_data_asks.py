"""Typing personal data into a page asks like a send does.

The gate already withholds a password or an email address before the words reach the
model (`engine/pii.py`, called on the task title). The other direction was open: the
agent typing those same characters into whatever field a page put under the cursor sent
them out with nobody asked. Typing is sending in that one respect - the characters leave
the machine, and nothing on the screen shows where they went.

Each test fails if the branch is taken back out of `SafetyGate.rule_check`.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.decide.local import LocalDecider
from drishti.engine.commands import parse_line
import drishti.engine.safety as safety


def verdict(line: str, targets: tuple[dict[str, Any], ...] = ()) -> Any:
    gate = safety.SafetyGate(LocalDecider(), platform="windows")
    parsed = parse_line(line)
    assert parsed is not None, line
    return asyncio.run(gate.check(parsed, targets=list(targets)))


def field(name: str = "Search or ask a question") -> dict[str, Any]:
    return {"role": "AXComboBox", "title": name, "x": 0, "y": 0, "w": 200, "h": 24}


@pytest.mark.parametrize(
    "text, kind",
    [
        ("sam@example.com", "an email address"),
        ("my password is hunter2", "a password"),
        ("the code is 123456", "a six-digit code"),
        ("123456", "a six-digit code"),  # the line is only the code
    ],
)
def test_typing_personal_data_asks_and_names_what_it_is(text: str, kind: str) -> None:
    result = verdict(f'type "{text}"', targets=(field(),))
    assert result.action == "confirm", result
    assert result.code == safety.PII_CONFIRM, result.code
    assert kind in result.reason, result.reason


def test_the_sentence_never_repeats_the_secret() -> None:
    result = verdict('type "my password is hunter2"', targets=(field(),))
    assert "hunter2" not in result.reason, result.reason


@pytest.mark.parametrize(
    "text",
    [
        "telugu melody songs",
        "order 12345",  # five digits is a quantity, not a code
        "how do I fix error 123456 in python",  # a code-shaped number in a question
    ],
)
def test_an_ordinary_line_is_not_asked_about(text: str) -> None:
    """The gate must not turn every line into a question."""
    result = verdict(f'type "{text}"', targets=(field(),))
    assert result.code != safety.PII_CONFIRM, result.reason


def test_an_element_line_into_a_named_field_asks_too() -> None:
    class Table:
        table = "t1"

        def get(self, n: int) -> dict[str, Any] | None:
            return field("Email") if n == 1 else None

    gate = safety.SafetyGate(LocalDecider(), platform="windows")
    parsed = parse_line('type #1 "sam@example.com"', elements=Table())
    assert parsed is not None
    result = asyncio.run(gate.check(parsed))
    assert result.code == safety.PII_CONFIRM, (result.action, result.code, result.reason)
