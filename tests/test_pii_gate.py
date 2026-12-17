"""The PII gate: what must not leave the machine when speech becomes a prompt.

Each kind gets a test of its own, and so does the case the gate must not fire on: text
that merely looks like a secret. The rule the tests hold is that the secret never
travels - redacted, or the whole text refused - and that the person is told which kinds
were withheld rather than left to wonder why their sentence changed.
"""

from __future__ import annotations

import pytest

from drishti.engine import pii


def test_a_password_said_out_loud_is_withheld() -> None:
    gate = pii.inspect("my password is Hunter2x and then open the settings")
    assert gate.ok and pii.PASSWORD in gate.kinds
    assert "Hunter2x" not in gate.text
    assert pii.MARKS[pii.PASSWORD] in gate.text
    assert "a password" in gate.sentence


def test_an_email_address_is_withheld() -> None:
    gate = pii.inspect("send the report to samrudh.dwivedula12@gmail.com tonight")
    assert gate.ok and gate.kinds == (pii.EMAIL,)
    assert "gmail.com" not in gate.text
    assert pii.MARKS[pii.EMAIL] in gate.text


def test_a_six_digit_code_is_withheld() -> None:
    gate = pii.inspect("the code is 482913, log in and download it")
    assert gate.ok and pii.CODE in gate.kinds
    assert "482913" not in gate.text


def test_an_api_key_is_withheld() -> None:
    gate = pii.inspect("use sk-or-v1-abcdef0123456789abcdef for the request")
    assert gate.ok and gate.kinds == (pii.KEY,)
    assert "sk-or-v1" not in gate.text


def test_several_kinds_are_all_withheld_and_all_named() -> None:
    gate = pii.inspect("mail it to a@b.co with code 111222 using ghp_abcdefghijklmnopqrst")
    assert gate.ok
    assert set(gate.kinds) == {pii.EMAIL, pii.CODE, pii.KEY}
    assert "an email address" in gate.sentence and "an API key" in gate.sentence


def test_a_text_that_is_only_a_secret_is_refused_rather_than_sent_empty() -> None:
    gate = pii.inspect("482913")
    assert not gate.ok
    assert gate.text == ""
    assert "six-digit code" in gate.sentence


def test_the_secret_never_appears_in_the_sentence_either() -> None:
    gate = pii.inspect("my password is Hunter2x")
    assert "Hunter2x" not in gate.sentence


@pytest.mark.parametrize(
    "said",
    [
        "call me at 12:30",
        "order 1234567 units",
        "the meeting is on 2026-12-17",
        "the password field is empty",
        "email me later",
        "open the settings and turn on dark mode",
        "version 1.2.34 is out",
    ],
)
def test_text_that_merely_looks_like_a_secret_is_left_alone(said: str) -> None:
    gate = pii.inspect(said)
    assert gate.ok and gate.kinds == ()
    assert gate.text == said
    assert gate.sentence == ""


def test_an_empty_text_is_not_a_leak() -> None:
    gate = pii.inspect("   ")
    assert gate.ok and not gate.withheld
