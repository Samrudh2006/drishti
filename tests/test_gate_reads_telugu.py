"""The gate reads the language the product is for.

Drishti is a Telugu-first agent: the person who runs it names buttons in Telugu and
types Tenglish. The gate's word lists did not carry a single Telugu word. A control
named "తొలగించు" (delete), "పంపు" (send) or "చెల్లించు" (pay) scored as an ordinary
press and ran without a question, while the English "Delete" beside it asked - and a
field named "పిన్" or "पिन" (PIN) was typed into without a question, because the
credential floor read risk words and the name lists it was supposed to read.

Each test here fails if the Telugu entries are taken back out of the lists, and the
last group pins the languages that already worked so the fix cannot buy Telugu by
losing Hindi or English.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.decide.local import BACKS_OUT, LocalDecider, risky
import drishti.engine.safety as safety
from drishti.engine.commands import parse_line
from drishti.engine.protected import credential_control
from drishti.structure import ladder


class Table:
    """The element table a `#N` resolves against, with one control in it."""

    table = "t1"

    def __init__(self, rows: dict[int, dict[str, Any]]) -> None:
        self.rows = rows

    def get(self, n: int) -> dict[str, Any] | None:
        return self.rows.get(n)


def control(name: str, role: str = "AXButton") -> dict[str, Any]:
    return {"role": role, "title": name, "x": 0, "y": 0, "w": 40, "h": 20}


def verdict(line: str, elements: Table | None = None, targets: tuple[dict[str, Any], ...] = ()) -> Any:
    gate = safety.SafetyGate(LocalDecider(), platform="windows")
    parsed = parse_line(line, elements=elements)
    assert parsed is not None, line
    return asyncio.run(gate.check(parsed, targets=list(targets)))


# --------------------------------------------------------------- the risk words
@pytest.mark.parametrize(
    "word",
    [
        "పంపు",  # send
        "పంపించండి",  # send (polite)
        "తొలగించు",  # delete
        "తీసేయు",  # remove
        "కొనండి",  # buy
        "చెల్లించు",  # pay
        "సమర్పించు",  # submit
    ],
)
def test_a_telugu_risk_word_reads_as_risky(word: str) -> None:
    assert risky(word), word


@pytest.mark.parametrize("word", ["pampu", "theeseyu", "tholaginchu", "konandi", "chellinchu", "samarpinchu"])
def test_a_tenglish_risk_word_reads_as_risky(word: str) -> None:
    assert risky(word), word


@pytest.mark.parametrize("word", ["వెతుకు", "తెరువు", "సేవ్", "కొనసాగించు", "konchem", "ventane"])
def test_a_telugu_word_that_is_not_a_risk_is_not_risky(word: str) -> None:
    """Words that only look like a risk word: "కొనసాగించు" (continue) holds "కొను"."""
    assert not risky(word), word


@pytest.mark.parametrize("word", ["రద్దు", "వద్దు", "మూసివేయి", "raddu", "vaddu"])
def test_a_telugu_cancel_backs_out_of_a_risky_dialog(word: str) -> None:
    assert BACKS_OUT.match(word), word


# ------------------------------------------------------------- the name floor
@pytest.mark.parametrize("name", ["తొలగించు", "పంపు", "చెల్లించు", "Pampu", "Theeseyu"])
def test_a_control_named_in_telugu_asks_before_it_is_pressed(name: str) -> None:
    result = verdict("press #2", elements=Table({2: control(name)}))
    assert result.action == "confirm", (name, result.action, result.reason)


def test_the_english_control_beside_it_still_asks() -> None:
    """The parity the fix is measured against: English asked before, and still does."""
    result = verdict("press #2", elements=Table({2: control("Delete")}))
    assert result.action == "confirm", result.reason


def test_an_ordinary_telugu_control_is_still_an_ordinary_press() -> None:
    """Reading Telugu must not turn every Telugu button into a question."""
    result = verdict("press #2", elements=Table({2: control("తెరువు")}))
    assert result.action in {"allow", "confirm"}, result.action
    assert "target is" not in result.reason, result.reason


# --------------------------------------------------------- the credential field
@pytest.mark.parametrize("name", ["పిన్", "ఓటీపీ", "पिन", "ओटीपी", "PIN", "OTP"])
def test_a_credential_field_named_in_any_language_is_never_typed_into(name: str) -> None:
    """Refused outright where the hard list knows it, asked about where it does not."""
    result = verdict('type #3 "1234"', elements=Table({3: control(name, "AXTextField")}))
    assert result.action in {"confirm", "deny"}, (name, result.action, result.reason)


@pytest.mark.parametrize("name", ["పిన్", "ఓటీపీ", "पिन", "ओटीपी"])
def test_a_credential_control_is_read_as_a_credential_in_telugu_and_hindi(name: str) -> None:
    assert credential_control(control(name, "AXTextField")), name


def test_a_search_field_is_still_cheap() -> None:
    """The credential floor reads names that say credential, not every field."""
    result = verdict('type #3 "hello"', elements=Table({3: control("Search", "AXTextField")}))
    assert result.action == "allow" and "fast path" in result.reason, result.reason


# ------------------------------------------------------------- the label itself
def row(n: int, name: str, x: int = 0) -> ladder.Row:
    return ladder.Row(number=n, role="AXButton", name=name, rect=(x, 0, 80, 24))


def test_a_telugu_name_is_found_exactly() -> None:
    """No ASCII bail-out: the name the person said is the name on the control."""
    answer = ladder.resolve([row(1, "సేవ్ చేయి"), row(2, "రద్దు")], "రద్దు")
    assert answer.state == ladder.FOUND and answer.row is not None
    assert answer.row.number == 2


def test_a_telugu_name_with_the_punctuation_an_app_adds_is_the_same_name() -> None:
    answer = ladder.resolve([row(1, "రద్దు:")], "రద్దు")
    assert answer.state == ladder.FOUND and answer.row is not None and answer.row.number == 1


def test_two_telugu_controls_with_one_name_are_a_question_not_a_pick() -> None:
    answer = ladder.resolve([row(1, "తెరువు", x=0), row(2, "తెరువు", x=200)], "తెరువు")
    assert answer.state == ladder.ASK and len(answer.candidates) == 2
