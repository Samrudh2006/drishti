"""The assertion these replaced was weaker than the sentence it stood for.

Eleven tests asked `"api.openai.com" in said`, which is true of
"api.openai.com.evil.test". Each of those alerts is answered here by making the check
real: the host has to be a whole name. These tests are the proof that it is stricter
than what was there, not a rename of it.
"""

from __future__ import annotations

from tests.hosts import host_of, mentions

HOST = "api.openai.com"


def test_a_host_inside_a_longer_name_does_not_count() -> None:
    longer = "cannot reach api.openai.com.evil.test from here"
    assert HOST in longer, "the assertion this replaces would have passed"
    assert not mentions(longer, HOST)


def test_a_host_prefixed_by_a_longer_name_does_not_count() -> None:
    assert not mentions("notapi.openai.com answered", HOST)


def test_a_host_that_is_named_counts_even_at_the_end_of_a_sentence() -> None:
    assert mentions("the request goes to api.openai.com.", HOST)
    assert mentions("the request goes to api.openai.com:443.", HOST)
    assert mentions("api.openai.com", HOST)
    assert mentions("sent to (api.openai.com)", HOST)


def test_a_host_with_a_port_is_still_one_name() -> None:
    assert mentions("proxy at proxy.example.com:8080 refused", "proxy.example.com:8080")
    assert not mentions("proxy at proxy.example.com:80801 refused", "proxy.example.com:8080")


def test_a_url_is_read_by_its_host_not_its_prefix() -> None:
    assert host_of("https://open.spotify.com/playlist/1") == "open.spotify.com"
    assert host_of("wss://generativelanguage.googleapis.com/v1") == "generativelanguage.googleapis.com"
    assert host_of("https://open.spotify.com.evil.test/") == "open.spotify.com.evil.test"
    assert host_of("not a url") == ""
