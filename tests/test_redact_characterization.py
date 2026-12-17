"""The scrubber's edges, pinned before it is rewritten.

`tests/test_engine_redact.py` pins what the scrubber must never let through: the
mark, five token shapes, the header and query positions, configured values,
longest-value-first, the proxy password, the 64 KB cut, and an error line that is
one bounded line with every URL cut to its origin. What it does not pin is the
three numbers and lists the rules are built from, so a rewrite could keep every
one of those tests green and still stop scrubbing one auth scheme.

The last two tests are the important pair, and they are deliberately opposite:

* `test_a_value_is_scrubbed_whatever_shape_it_has` is the principle that holds
  today: a secret the product knows about is scrubbed by its value, so its shape
  does not matter. That is the strong half of the design and a rewrite must keep
  it.
* `test_a_key_shape_the_product_does_not_know_survives` pins the gap that holds
  today: the scrubber knows five shapes and no more, so a GitHub, Slack, AWS,
  Stripe, Twilio, Google, SendGrid or Hugging Face key in a log line is left
  alone unless its value is one of the configured keys. That is what the module
  does now; it is pinned here so that changing it is a decision someone makes,
  not something a rewrite does by accident.
"""

from __future__ import annotations

import os

import pytest

from drishti import redact


@pytest.fixture(autouse=True)
def bare(monkeypatch: pytest.MonkeyPatch) -> None:
    """No remembered names and no proxy, so each test sees only what it sets."""
    redact._extra_envs.clear()
    for name in list(os.environ):
        if name.upper().endswith(("_PROXY", "_API_KEY", "_KEY", "_TOKEN", "_SECRET")):
            monkeypatch.delenv(name, raising=False)


# ------------------------------------------------------------ the three numbers


def test_a_value_under_eight_characters_is_not_treated_as_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Short enough to be an ordinary word: scrubbing it would eat the message."""
    assert redact._MIN_SECRET_LEN == 8
    monkeypatch.setenv("SHORT_API_KEY", "1234567")
    assert redact.redact("the code was 1234567") == "the code was 1234567"
    monkeypatch.setenv("LONG_API_KEY", "12345678")
    assert redact.redact("the code was 12345678") == "the code was [redacted]"


def test_the_suffixes_that_make_a_name_a_secret() -> None:
    assert redact._SECRET_SUFFIXES == ("_API_KEY", "_KEY", "_TOKEN", "_SECRET")


@pytest.mark.parametrize(
    "scheme",
    ["Token", "ApiKey", "API-Key", "OAuth", "Digest", "Negotiate", "Hawk", "Mutual", "HOBA", "MAC", "HMAC",
     "AWS4-HMAC-SHA256", "SCRAM-SHA-256"],
)
def test_every_scheme_the_scrubber_knows_keeps_its_word_and_loses_its_token(scheme: str) -> None:
    token = "abcdef123456"
    out = redact.redact(f"Authorization: {scheme} {token}")
    assert token not in out
    assert scheme in out, "the scheme is what tells a reader which auth was refused"


# ------------------------------------------------------------- the two principles


def test_a_value_is_scrubbed_whatever_shape_it_has(monkeypatch: pytest.MonkeyPatch) -> None:
    """The strong half of the design: a configured key is scrubbed by its value.

    This one is deliberately not a token shape - no prefix, no punctuation, the
    kind of secret a private gateway hands out - and it is still scrubbed,
    because the module knows the value rather than the look of it.
    """
    secret = "Zq7notashapejustavalue"
    monkeypatch.setenv("PRIVATE_GATEWAY_API_KEY", secret)
    out = redact.redact(f"the gateway echoed {secret} back")
    assert secret not in out
    assert out == "the gateway echoed [redacted] back"


@pytest.mark.parametrize(
    "shape",
    [
        "ghp_" + "A" * 36,  # GitHub, classic
        "github_pat_" + "B" * 22 + "_" + "C" * 59,  # GitHub, fine-grained
        "xoxb-" + "1234567890-" * 2 + "abcdefghij",  # Slack bot
        "AKIA" + "Q" * 16,  # AWS access key id
        "sk_live_" + "d" * 24,  # Stripe
        "SK" + "0" * 32,  # Twilio
        "ya29." + "e" * 40,  # Google OAuth
        "SG." + "f" * 22 + "." + "g" * 43,  # SendGrid
        "hf_" + "h" * 34,  # Hugging Face
        "0123456789abcdef0123456789abcdef",  # a bare 32 hex key
    ],
)
def test_every_key_shape_a_gateway_echoes_is_scrubbed(shape: str) -> None:
    """The gap this file used to pin, closed.

    Until now the scrubber knew five shapes, and every test fed it one of those
    five, so nothing showed that a key from anywhere else went through untouched:
    a gateway echoing a GitHub or an AWS key into an error body left it in the log
    line. These ten are now scrubbed, each on the prefix its issuer uses and the
    length it issues.
    """
    out = redact.redact(f"gateway error: key {shape} rejected")
    assert shape not in out
    assert "[redacted]" in out
    assert "gateway error" in out, "the useful part of the message survives"


@pytest.mark.parametrize(
    "ordinary",
    [
        "deadbeef",  # eight hex characters is an id, not a key
        "0123456789abcdef0123456789abcdef0",  # thirty-three, between two key lengths
        "123e4567-e89b-12d3-a456-426614174000",  # a uuid, hyphenated
        "SKIP the retry",  # a word that starts like a Twilio sid
        "the quick brown fox",
    ],
)
def test_ordinary_text_is_left_alone(ordinary: str) -> None:
    """The length bound is what keeps this from eating a log line."""
    assert redact.redact(ordinary) == ordinary


def test_a_git_sha_is_redacted_too_and_that_is_the_trade() -> None:
    """A bare hex run of forty characters is a sha and it is also a key shape.

    Nothing in the text says which it is, so it goes. The cost is a commit id in a
    log line; the alternative is a key that survives because it happened to sit
    beside one.
    """
    sha = "1f16cb4f08806773152d15e908c0ec68c5432a4d"
    assert redact.redact(f"built from {sha}") == "built from [redacted]"
