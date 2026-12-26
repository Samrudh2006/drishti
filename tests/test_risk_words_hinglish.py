"""The risk words in the other language this person types: Latin-script Hindi.

Drishti's gate read English, Spanish, French, German, Portuguese, Russian, Arabic,
Devanagari, Chinese, Japanese, Korean and Telugu, and no Hinglish - so a control named
"Bhejo" (send), "Hatao" (delete) or "Kharido" (buy) scored as an ordinary press while the
English "Send" beside it asked.

The don't-forms are the other half of the same list: "mat bhejo" and "bhejo mat" both mean
"don't send", and a question that fires on them teaches the person to click through it.
Each of those tests fails if the exclusion is dropped.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.decide.local import LocalDecider, risky
import drishti.engine.safety as safety
from drishti.engine.commands import parse_line


def control(name: str, role: str = "AXButton") -> dict[str, Any]:
    return {"role": role, "title": name, "x": 0, "y": 0, "w": 40, "h": 20}


class Table:
    """The element table a `#N` resolves against, with one control in it."""

    table = "t1"

    def __init__(self, rows: dict[int, dict[str, Any]]) -> None:
        self.rows = rows

    def get(self, n: int) -> dict[str, Any] | None:
        return self.rows.get(n)


def verdict(name: str) -> Any:
    gate = safety.SafetyGate(LocalDecider(), platform="windows")
    parsed = parse_line("press #2", elements=Table({2: control(name)}))
    assert parsed is not None, name
    return asyncio.run(gate.check(parsed))


@pytest.mark.parametrize(
    "word",
    [
        "bhejo",  # send
        "bhejdo",  # send it
        "pathao",  # send (to someone)
        "hatao",  # remove
        "mitao",  # erase
        "kharido",  # buy
        "bharo",  # pay / fill
        "mangao",  # order it
        "jama karo",  # submit
        "Jama Karo",  # the capitals an app puts on a button
    ],
)
def test_a_hinglish_risk_word_reads_as_risky(word: str) -> None:
    assert risky(word), word


@pytest.mark.parametrize(
    "words",
    [
        "mat bhejo",  # don't send
        "bhejo mat",
        "nahi bhejna",  # not to send
        "bhejna nahi",
        "mat kharido",  # don't buy
        "kharido mat",
        "mat hatao",  # don't delete
        "hatao mat",
        "mat jama karo",  # don't submit
    ],
)
def test_a_hinglish_dont_form_does_not_ask(words: str) -> None:
    assert not risky(words), words


@pytest.mark.parametrize("word", ["manga", "cheyyi", "malli cheyyi", "konchem", "ventane"])
def test_an_ordinary_word_is_not_risky(word: str) -> None:
    """A book genre, the Telugu "do", and "a little": none of them is a risk word."""
    assert not risky(word), word


def test_a_button_named_bhejo_asks_before_it_is_pressed() -> None:
    result = verdict("Bhejo")
    assert result.action != "allow", result


def test_the_english_button_beside_it_still_asks() -> None:
    result = verdict("Send")
    assert result.action != "allow", result


def test_an_ordinary_hinglish_button_is_still_an_ordinary_press() -> None:
    result = verdict("Band karo")
    assert result.action == "allow", result
