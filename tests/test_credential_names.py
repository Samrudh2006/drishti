"""A credential field the name of it does not give away.

Two ways a password box used to look ordinary to the gate:

* the name was written as one word. "cvvInput" and "otp_code" are how an app names a
  field, and a word list looks for whole words, so neither matched: the field was typed
  into and its value was sent to the model with the rest of the table. The same held for
  a risk word in a control's name ("DeleteAccount" was not "delete"), which is the
  neighbour this shares a reader with.

* the name was in a language the lists do not hold. The platform's own password flag is
  the only signal that does not depend on a language, and a native app that does not set
  it would have been typed into blind. The languages the gate already reads now name
  their password fields too, and a script with no words at all fails closed: a field we
  cannot name is a field we cannot clear, and the refusal says which of the two it is
  rather than calling every unreadable field a password.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.decide.local import risky
from drishti.engine.commands import parse_line
from drishti.engine.protected import CREDENTIAL_NAMED, CREDENTIAL_UNREADABLE, credential_reason
import drishti.engine.safety as safety


class Table:
    table = "t1"

    def __init__(self, rows: dict[int, dict[str, Any]]) -> None:
        self.rows = rows

    def get(self, n: int) -> dict[str, Any] | None:
        return self.rows.get(n)


def control(name: str, role: str = "AXTextField") -> dict[str, Any]:
    return {"role": role, "title": name, "x": 0, "y": 0, "w": 40, "h": 20}


def verdict(name: str, role: str = "AXTextField") -> Any:
    gate = safety.SafetyGate(safety.LocalDecider(), platform="windows")
    parsed = parse_line('type #3 "1234"', elements=Table({3: control(name, role)}))
    assert parsed is not None
    return asyncio.run(gate.check(parsed))


# -- a name written as one word --------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["cvvInput", "otp_code", "cardNumber", "card-number", "newPin", "apiKeyInput", "passWord", "userOtp"],
)
def test_a_credential_word_inside_one_word_still_names_the_field(name: str) -> None:
    assert credential_reason(control(name)) == CREDENTIAL_NAMED, name


@pytest.mark.parametrize("name", ["Search", "Email", "Message", "cardigan", "payload", "postcard"])
def test_an_ordinary_field_is_still_ordinary(name: str) -> None:
    """Splitting a name at its capitals must not invent a word: "cardigan" is not "card"."""
    assert credential_reason(control(name)) == "", name


@pytest.mark.parametrize("name", ["DeleteAccount", "SendNow", "PayNow", "RemoveItem", "SendMessage"])
def test_a_risk_word_inside_one_word_is_a_risk_word(name: str) -> None:
    assert risky(name), name


@pytest.mark.parametrize("name", ["postcard", "payload", "spending", "cardigan", "updater"])
def test_splitting_a_name_does_not_make_an_ordinary_word_risky(name: str) -> None:
    assert not risky(name), name


def test_the_button_that_deletes_an_account_asks_before_it_runs() -> None:
    """The end of the camelCase story: the gate's name floor sees the word."""
    gate = safety.SafetyGate(safety.LocalDecider(), platform="windows")
    parsed = parse_line(
        "press #3", elements=Table({3: {"role": "AXButton", "title": "DeleteAccount", "x": 0, "y": 0, "w": 9, "h": 9}})
    )
    assert parsed is not None
    result = asyncio.run(gate.check(parsed))
    assert result.action in {"confirm", "deny"}, result.action


# -- a name in a language the lists hold -----------------------------------------


@pytest.mark.parametrize(
    ("name", "language"),
    [
        ("密码", "Chinese"),
        ("密碼", "Chinese (traditional)"),
        ("パスワード", "Japanese"),
        ("비밀번호", "Korean"),
        ("كلمة المرور", "Arabic"),
        ("Пароль", "Russian"),
        ("пароль", "Russian, lower case"),
        ("Senha", "Portuguese"),
        ("Contraseña", "Spanish"),
        ("Mot de passe", "French"),
        ("Passwort", "German"),
        ("Wachtwoord", "Dutch"),
        ("Hasło", "Polish"),
        ("पासवर्ड", "Hindi"),
        ("పాస్\u200cవర్డ్", "Telugu, as a Telugu keyboard writes it"),
        ("పాస్వర్డ్", "Telugu without the zero-width non-joiner"),
    ],
)
def test_a_password_field_named_in_another_language_is_a_credential_field(name: str, language: str) -> None:
    assert credential_reason(control(name)) == CREDENTIAL_NAMED, language


# -- a name in a language nobody has listed --------------------------------------


@pytest.mark.parametrize(
    ("name", "script"),
    [
        ("পাসওয়ার্ড", "Bangla"),
        ("রহস্য", "Bangla"),
        ("รหัสผ่าน", "Thai"),
        ("סיסמה", "Hebrew"),
        ("Πρόσβαση", "Greek"),
        ("கடவுச்சொல்", "Tamil"),
    ],
)
def test_a_field_named_in_a_script_we_do_not_read_is_not_typed_into(name: str, script: str) -> None:
    assert credential_reason(control(name)) == CREDENTIAL_UNREADABLE, script


def test_the_refusal_says_which_of_the_two_it_is() -> None:
    """A password field and a field in a language we cannot read are not the same
    sentence to the person reading it, and only one of them is a password."""
    named = verdict("密码").reason
    unreadable = verdict("পাসওয়ার্ড").reason
    assert "password or credential fields" in named, named
    assert "script" in unreadable and "password box" in unreadable, unreadable
    assert named != unreadable


@pytest.mark.parametrize("name", ["রহস্য", "รหัสผ่าน", "Пароль"])
def test_a_field_in_another_language_is_never_typed_into(name: str) -> None:
    result = verdict(name)
    assert result.action in {"confirm", "deny"}, (name, result.action)


def test_an_unreadable_label_does_not_make_an_ordinary_field_a_password() -> None:
    """The rule is about the field's own name, not the dialog it sits in, and a name in
    a script we read with no credential word in it stays ordinary."""
    assert credential_reason(control("搜索")) == "", "a Chinese search box is not a password box"
    assert credential_reason(control("请输入")) == "", "a Chinese placeholder is not a password box"
    assert credential_reason({"role": "AXTextField", "title": "Search", "dialog": "请输入密码"}) == "", (
        "the dialog's text is not the field's name"
    )


def test_a_button_named_in_another_language_is_not_a_credential_field() -> None:
    """Only a text field can be a credential field: a button cannot be typed into."""
    assert credential_reason(control("পাসওয়ার্ড", role="AXButton")) == ""


def test_the_platforms_own_flag_is_still_the_first_answer() -> None:
    assert credential_reason({"role": "AXTextField", "is_password": True}) == CREDENTIAL_NAMED
    assert credential_reason({"role": "AXSecureTextField"}) == CREDENTIAL_NAMED


# -- Urdu: the words three dictionaries give, and the space between them ---------


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("پاس ورڈ", "Cambridge English-Urdu, the Urdu Dictionary and UrduPure all give this for password"),
        ("پاسورڈ", "the same word without the space, which is how a label is often written"),
        ("خفیہ لفظ", "the alternative the same three entries give"),
        ("پاس ورڈ درج کریں", "the word inside a label: enter your password"),
    ],
)
def test_an_urdu_password_field_is_a_credential_field(name: str, why: str) -> None:
    assert credential_reason(control(name)) == CREDENTIAL_NAMED, why


def test_the_two_urdu_spellings_are_two_strings_and_both_are_listed() -> None:
    """The folding collapses a run of spaces but never drops one, so پاس ورڈ and پاسورڈ
    do not become one entry: each is in the list and each is tested here. Two spaces
    between the words do collapse, which is why that is not a third entry."""
    from drishti.engine.words import as_words

    assert as_words("پاس ورڈ") != as_words("پاسورڈ")
    assert as_words("پاس  ورڈ") == as_words("پاس ورڈ")
    assert credential_reason(control("پاس  ورڈ")) == CREDENTIAL_NAMED


def test_ramz_is_not_a_password_word_in_this_list() -> None:
    """رمز is Arabic for code or symbol, not for password, so it is not a credential
    word here. It is still not typed into freely: the wider sensitive-field list the
    fast path reads refuses it, which is a different question from naming a credential,
    and saying so keeps the credential list from growing words that do not mean it."""
    assert credential_reason(control("رمز")) == ""
    assert not safety.fast_name_ok("رمز")
