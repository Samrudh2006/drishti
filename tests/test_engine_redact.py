"""Scrubbing: what must never survive in a message that is shown or logged.

Every rule here exists because a provider gateway echoed something back. The
tests are written the way an attacker would read the output: is any part of the
key still there.

The module is named once, so pointing REDACT at our module runs the same tests.
"""

from __future__ import annotations

import importlib
import os
from typing import Any
from urllib.parse import SplitResult, urlsplit

import pytest

REDACT = os.environ.get("DRISHTI_REDACT_MODULE", "drishti.redact")


def mod() -> Any:
    return importlib.import_module(REDACT)


def the_url_in(text: str) -> SplitResult:
    """The one URL in `text`, parsed. A host is compared as a host: a substring
    test also passes for `proxy.example.com.attacker.test`, which is exactly the
    mistake this file exists to catch."""
    for word in text.split():
        if "://" in word:
            return urlsplit(word)
    raise AssertionError(f"no URL in {text!r}")


def fresh(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The module with no remembered env names and no proxy set."""
    m = mod()
    m._extra_envs.clear()
    for name in list(os.environ):
        if name.upper().endswith(("_PROXY", "_API_KEY", "_KEY", "_TOKEN", "_SECRET")):
            monkeypatch.delenv(name, raising=False)
    return m


# ------------------------------------------------------------------- the mark


def test_the_mark_is_the_one_every_log_line_uses() -> None:
    assert mod().MARK == "[redacted]"


# ------------------------------------------------------------- token shapes


@pytest.mark.parametrize(
    "token",
    [
        "sk-proj-abcdefghijklmnop",
        "sk-ant-api03-abcdefghijkl",
        "vck_0123456789abcdefghij",
        "AIza" + "B" * 35,
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    ],
)
def test_a_key_shape_is_scrubbed_wherever_it_appears(token: str, monkeypatch: pytest.MonkeyPatch) -> None:
    text = f"the gateway said: your key {token} is not valid"
    out = fresh(monkeypatch).redact(text)
    assert token not in out
    assert "[redacted]" in out
    assert "the gateway said" in out, "the useful part of the message survives"


def test_a_bearer_header_keeps_the_scheme_and_loses_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    out = fresh(monkeypatch).redact("Authorization: Bearer abcdef1234567890")
    assert out == "Authorization: Bearer [redacted]"


def test_an_unknown_auth_scheme_loses_everything_after_it(monkeypatch: pytest.MonkeyPatch) -> None:
    out = fresh(monkeypatch).redact("authorization: Weird-Scheme abcdef123456")
    assert "abcdef123456" not in out


def test_a_key_in_a_query_string_is_scrubbed_and_the_query_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    out = fresh(monkeypatch).redact("GET https://example.com/v1?key=abcdef123456&model=x failed")
    assert "abcdef123456" not in out
    assert "model=x" in out


def test_an_api_key_header_is_scrubbed(monkeypatch: pytest.MonkeyPatch) -> None:
    for header in ("x-api-key: abcdef123456", '"api_key": "abcdef123456"', "api-key=abcdef123456"):
        out = fresh(monkeypatch).redact(header)
        assert "abcdef123456" not in out, header


def test_credentials_in_a_url_lose_the_password_and_keep_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    out = fresh(monkeypatch).redact("cannot connect to http://user:hunter2pass@proxy.example.com:8080/v1")
    assert "hunter2pass" not in out
    kept = the_url_in(out)
    assert kept.hostname == "proxy.example.com"
    assert kept.port == 8080


# ------------------------------------------------------- values from the machine


def test_a_configured_key_value_is_scrubbed_wherever_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    m = fresh(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "value-that-is-long-enough")
    out = m.redact("error with value-that-is-long-enough inside")
    assert "value-that-is-long-enough" not in out


def test_a_value_too_short_to_be_a_key_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """Short values are ordinary words; scrubbing them would eat the message."""
    m = fresh(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "abc123")
    assert "abc123" in m.redact("the model abc123 answered")


def test_the_longest_value_is_replaced_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """A short value that is a prefix of a longer one must not leave the tail."""
    m = fresh(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "prefixvalue")
    out = m.redact("key prefixvalue-extended", extra=("prefixvalue-extended",))
    assert "extended" not in out


def test_a_name_remembered_later_counts_from_then_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """A name with no secret-looking suffix is only a secret once it is
    remembered - which is what a config file's [keys] table does."""
    m = fresh(monkeypatch)
    monkeypatch.setenv("MY_CUSTOM_CRED", "a-secret-value-here")
    assert "a-secret-value-here" in m.redact("a-secret-value-here")
    m.remember_env("MY_CUSTOM_CRED")
    assert "a-secret-value-here" not in m.redact("a-secret-value-here")
    m._extra_envs.clear()


def test_a_name_ending_in_key_is_a_secret_without_being_remembered(monkeypatch: pytest.MonkeyPatch) -> None:
    m = fresh(monkeypatch)
    monkeypatch.setenv("MY_OWN_KEY", "another-secret-value")
    assert "another-secret-value" not in m.redact("another-secret-value")


def test_a_proxy_password_is_scrubbed_too(monkeypatch: pytest.MonkeyPatch) -> None:
    m = fresh(monkeypatch)
    monkeypatch.setenv("HTTPS_PROXY", "http://user:proxypassword@proxy.example.com:3128")
    assert "proxypassword" not in m.redact("proxy said proxypassword was wrong")


def test_a_value_the_caller_passes_is_scrubbed(monkeypatch: pytest.MonkeyPatch) -> None:
    out = fresh(monkeypatch).redact("it echoed one-off-secret-value", extra=("one-off-secret-value",))
    assert "one-off-secret-value" not in out


def test_only_the_first_sixty_four_kilobytes_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """A provider's whole page must not cost the brain seconds."""
    m = fresh(monkeypatch)
    assert m.MAX_SCAN == 64 * 1024
    out = m.redact("x" * (m.MAX_SCAN + 1000) + "sk-abcdefghijklmnop")
    assert len(out) == m.MAX_SCAN


def test_nothing_in_nothing_out(monkeypatch: pytest.MonkeyPatch) -> None:
    assert fresh(monkeypatch).redact("") == ""


# ------------------------------------------------------------- the error line


def test_an_error_line_names_the_type_and_what_happened(monkeypatch: pytest.MonkeyPatch) -> None:
    out = fresh(monkeypatch).error_text(ValueError("the model is unknown"))
    assert out == "ValueError: the model is unknown"


def test_an_error_with_nothing_to_say_is_its_type(monkeypatch: pytest.MonkeyPatch) -> None:
    assert fresh(monkeypatch).error_text(ValueError()) == "ValueError"


def test_a_json_failure_says_what_it_was(monkeypatch: pytest.MonkeyPatch) -> None:
    class JSONDecodeError(Exception):
        pass

    error = JSONDecodeError("Expecting value: line 1 column 1 (char 0)")
    out = fresh(monkeypatch).error_text(error)
    assert out.startswith("JSONDecodeError: the reply was not valid JSON (")


def test_a_provider_error_is_shown_as_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its message is written to be shown; adding the type twice is noise."""

    class ProviderError(RuntimeError):
        pass

    out = fresh(monkeypatch).error_text(ProviderError("the gateway refused the request"))
    assert out == "the gateway refused the request"


def test_a_url_in_an_error_is_cut_to_its_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    out = fresh(monkeypatch).error_text(RuntimeError("failed at https://api.example.com/v1/chat?key=abcdef123456"))
    assert the_url_in(out).hostname == "api.example.com"
    assert "/v1/chat" not in out
    assert "abcdef123456" not in out


def test_the_host_an_error_was_talking_to_is_added_when_it_does_not_say(monkeypatch: pytest.MonkeyPatch) -> None:
    class URL:
        host = "api.example.com"

    class Request:
        url = URL()

    class Error(RuntimeError):
        request = Request()

    out = fresh(monkeypatch).error_text(Error("connection reset"))
    assert out == "Error: connection reset (api.example.com)"


def test_an_error_line_is_one_line_and_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    out = fresh(monkeypatch).error_text(RuntimeError("first\nsecond\nthird"), limit=20)
    assert "\n" not in out
    assert len(out) <= 20


def test_a_key_is_never_left_half_visible_at_the_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    """The scrub happens before the cut, so a limit cannot slice a key in half."""
    m = fresh(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "abcdefghijklmnopqrstuvwxyz")
    out = m.error_text(RuntimeError("key abcdefghijklmnopqrstuvwxyz rejected"), limit=30)
    assert "abcdefghij" not in out
