"""What the vendored drawing module does today, before we own it.

The second slice of the preparation for porting `src/vendored/draw.py`: the
words and refusals a drawing line gets, before any line reaches the client.
This file covers the validators - the caps, the secret refusal, the link
strip, the option table - because those are the parts a caller can see. The
parser that turns a line into a command gets its own file, since it needs a
command class, a bounds function and an element table to run.

MODULE names the module once, so the same file runs against the vendored one
today and against ours after the move.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass

import pytest

MODULE = "drishti.draw"

draw = importlib.import_module(MODULE)


def test_the_vocabulary_is_what_callers_switch_on() -> None:
    assert draw.ALL_DRAW_VERBS == draw.DRAW_VERBS | draw.ELEMENT_DRAW_VERBS
    assert draw.DRAW_VERBS == set(draw.SHAPES) | {"clear"}
    assert draw.ELEMENT_DRAW_VERBS == {f"el_{s}" for s in draw.ELEMENT_SHAPES}
    assert "line" in draw.DRAW_VERBS and "el_box" in draw.ELEMENT_DRAW_VERBS
    assert "clear" not in draw.ELEMENT_DRAW_VERBS


def test_the_aliases_point_at_real_verbs() -> None:
    assert draw.DRAW_ALIASES
    for alias, target in draw.DRAW_ALIASES.items():
        assert target in draw.ALL_DRAW_VERBS, (alias, target)


def test_event_kinds_are_the_five_the_client_reports() -> None:
    assert draw.EVENT_KINDS == ("cleared", "dismissed", "moved", "paused", "resumed")


def test_an_id_is_one_to_twenty_four_of_letters_digits_dash_underscore() -> None:
    assert draw.draw_id.fullmatch("a" * 24) is not None
    assert draw.draw_id.fullmatch("a" * 25) is None
    assert draw.draw_id.fullmatch("my-box_2") is not None
    assert draw.draw_id.fullmatch("has space") is None


@pytest.mark.parametrize(
    "text",
    [
        "type your password here",
        "paste your passcode",
        "enter your PIN",
        "what is your password",
        "enter the verification code",
        "confirm your one-time code",
        "enter the 6-digit code",
        "enter the 6-digit code from your authenticator",
        "type your OTP",
        "send the 2FA code",
        "paste the recovery code",
        "type the security code",
        "provide the authentication code",
        "give me the CVV",
        "enter your card number",
        "read out the verification code",
    ],
)
def test_a_drawing_never_asks_for_a_secret(text: str) -> None:
    assert draw.asks_for_secret(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "enter your name",
        "type the tracking number",
        "click Save",
        "open Settings",
    ],
)
def test_an_ordinary_ask_is_not_a_secret_ask(text: str) -> None:
    assert draw.asks_for_secret(text) is False


@pytest.mark.parametrize("text", ["type the code from the email", "type the code you see", "your password is set"])
def test_a_bare_code_is_still_a_gap(text: str) -> None:
    """A bare "the code" is not refused: too many ordinary sentences say "code".

    The matcher refuses the codes that name themselves - digit, one-time,
    verification, security, recovery, 2FA - and a password or card by name. A
    model that says "type the code from the email" still gets a label. Pinned
    as a known gap, with the reason it is not simply widened.
    """
    assert draw.asks_for_secret(text) is False


@pytest.mark.parametrize("text", ["click Save", "type your name", "open Settings"])
def test_ordinary_words_are_not_a_secret_ask(text: str) -> None:
    assert draw.asks_for_secret(text) is False


def test_a_link_is_stripped_to_its_words() -> None:
    assert draw.strip_links("see [the docs](https://example.com/x) first") == "see the docs first"
    assert draw.strip_links("go to <https://example.com>") == "go to https://example.com"


def test_text_is_collapsed_to_one_line_and_capped() -> None:
    assert draw._text("  hello   there  ", "label") == "hello there"
    assert draw._text("x" * draw.MAX_LABEL, "label") == "x" * draw.MAX_LABEL
    assert draw._text("x" * (draw.MAX_LABEL + 1), "label") == draw.Bad(
        f"label text must be 1-{draw.MAX_LABEL} printable chars on one line"
    )


def test_a_label_that_needs_text_and_has_none_is_refused() -> None:
    assert draw._text("   ", "label") == draw.Bad("label needs text")


def test_a_card_keeps_its_lines_and_its_own_cap() -> None:
    assert draw._text("line one\nline two", "card") == "line one\nline two"
    assert draw._text("x" * (draw.MAX_CARD + 1), "card") == draw.Bad(
        f"card text longer than {draw.MAX_CARD} chars"
    )
    assert draw._text("   ", "card") == draw.Bad("card needs text")


def test_a_secret_ask_in_a_label_is_refused_by_name() -> None:
    refused = draw._text("enter your password", "label")
    assert isinstance(refused, draw.Bad)
    assert "asks for a password or code" in refused.reason


def test_an_option_table_refuses_what_it_does_not_know() -> None:
    assert draw._options("line", ["@a1"]) == {"id": "a1"}
    assert draw._options("line", ["color=red"]) == {"color": "red"}
    assert draw._options("line", ["red"]) == {"color": "red"}
    assert draw._options("line", ["color=#ff0000ff"]) == {"color": "#ff0000ff"}
    assert draw._options("line", ["keep"]) == {"keep": True}
    assert draw._options("line", ["width=3"]) == {"width": 3}
    assert draw._options("line", ["nope=1"]) == draw.Bad("unknown line option 'nope=1'")


def test_a_nearly_invisible_colour_is_refused() -> None:
    refused = draw._options("line", ["color=#ff000001"])
    assert isinstance(refused, draw.Bad)
    assert "nearly invisible" in refused.reason


def test_the_system_icons_are_refused() -> None:
    refused = draw._options("label", ["icon=apple.logo"])
    assert refused == draw.Bad(
        "icon 'apple.logo' is not allowed: a drawing never wears the system's marks"
    )


def test_a_width_and_a_speed_have_ranges() -> None:
    assert draw._options("line", [f"width={draw.MAX_WIDTH}"]) == {"width": draw.MAX_WIDTH}
    assert draw._options("line", [f"width={draw.MAX_WIDTH + 1}"]) == draw.Bad(
        f"width must be 1-{draw.MAX_WIDTH}"
    )
    assert draw._options("stroke", ["speed=fast"]) == {"speed": draw.SPEED_PRESETS["fast"]}


def test_tokens_split_on_commas_and_spaces_outside_quotes() -> None:
    assert draw.tokens('a, b "c d"') == ["a", "b", '"c d"']
    assert draw.tokens('a "unclosed') == draw.Bad("unterminated quoted string")


def test_numbers_round_and_refuse_what_is_not_one() -> None:
    assert draw._number("3") == 3
    assert draw._number("3.6") == 4
    assert draw._number("three") is None
    assert draw._number(str(2**31)) is None


def test_legacy_means_the_old_ink_lines_and_nothing_more() -> None:
    @dataclass
    class Cmd:
        verb: str
        args: dict[str, object]

    for verb, keys in draw.LEGACY_KEYS.items():
        assert draw.is_legacy(Cmd(verb, dict.fromkeys(keys, 1))) is True, verb
    first = next(iter(draw.LEGACY_KEYS))
    assert draw.is_legacy(Cmd(first, {**dict.fromkeys(draw.LEGACY_KEYS[first], 1), "speed": 300})) is False
    assert draw.is_legacy(Cmd("text", {})) is False


def test_the_budget_defaults_are_the_ones_the_brain_plans_around() -> None:
    budget = draw.DrawBudget()
    assert (budget.per_turn, budget.per_window, budget.window_s, budget.max_kept) == (12, 24, 10.0, 8)
    assert budget.answers_per_turn == 2


def test_the_feedback_lines_are_the_words_the_planner_reads() -> None:
    assert draw.feedback_line("cleared") == (
        "The user cleared your drawings. Do not draw them again unless asked."
    )
    assert draw.feedback_line("cleared", ["a1"], by="client") == "Your drawings were cleared."
    assert draw.feedback_line("dismissed", ["a1", "b2"]) == (
        "The user dismissed @a1, @b2. Do not draw it again unless asked."
    )
    assert draw.feedback_line("moved", ["a1"]) == (
        "@a1 moved with its window or element: the screen changed, look again before clicking."
    )
    assert draw.feedback_line("paused") == (
        "The user paused drawing: draw lines are not shown until they turn it back on. Answer with say."
    )
    assert draw.feedback_line("resumed") == "Drawing is back on."
    assert draw.feedback_line("teleported") == "drawing event teleported"


def test_the_caps_are_the_numbers_a_person_feels() -> None:
    assert draw.MAX_LABEL == 120
    assert draw.MAX_TEXT == 120
    assert draw.MAX_CARD == 600
    assert draw.MAX_ANSWER == 4000
    assert draw.MAX_STROKE_POINTS == 48
    assert draw.MAX_INK_MOVES == 64
    assert draw.MAX_STEP == 99
    assert draw.MAX_WIDTH == 24
    assert draw.MIN_ALPHA == 0x40
    assert draw.SPEED_PRESETS == {"slow": 300, "normal": 700, "fast": 1600}
