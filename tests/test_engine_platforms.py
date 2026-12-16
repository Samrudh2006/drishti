"""What the platform resolver and the link rules decide, pinned before they move.

`platforms` is how the brain knows which keyboard it is writing for; `open_links`
is the whole policy for what may be opened, and it is the last thing between a
model's sentence and a URL. Both are small and pure, which is exactly why they
are worth pinning: nothing else in the tree can tell when they change.

The modules are named once, so the same tests run after they move.
"""

from __future__ import annotations

import importlib
import os
import sys
from typing import Any

import pytest

PLATFORMS = os.environ.get("DRISHTI_PLATFORMS_MODULE", "drishti.platforms")
LINKS = os.environ.get("DRISHTI_LINKS_MODULE", "drishti.open_links")


def plats() -> Any:
    return importlib.import_module(PLATFORMS)


def links() -> Any:
    return importlib.import_module(LINKS)


# --------------------------------------------------------------- the platform


def test_the_three_platforms_are_named_and_labelled() -> None:
    p = plats()
    assert p.PLATFORMS == ("macos", "windows", "linux")
    assert p.PLATFORM_NAMES == {"macos": "macOS", "windows": "Windows", "linux": "Linux"}


def test_a_named_platform_is_taken_as_given() -> None:
    p = plats()
    for name in p.PLATFORMS:
        assert p.resolve_platform(name) == name


def test_no_platform_means_the_brains_own() -> None:
    p = plats()
    assert p.resolve_platform(None) == p.local_platform()


def test_the_brains_own_platform_is_named_as_itself_on_each_of_the_three(monkeypatch: pytest.MonkeyPatch) -> None:
    p = plats()
    for sys_name, expected in (("win32", "windows"), ("darwin", "macos"), ("linux", "linux")):
        monkeypatch.setattr(sys, "platform", sys_name)
        assert p.local_platform() == expected


def test_a_machine_we_do_not_name_gets_the_posix_keyboard(monkeypatch: pytest.MonkeyPatch) -> None:
    """A POSIX box that is not Linux needs ctrl shortcuts and alt+left, which is
    what "linux" means to the planner. Answering "macos" would send cmd."""
    p = plats()
    monkeypatch.setattr(sys, "platform", "freebsd14")
    assert p.local_platform() == "linux"


def test_an_unknown_platform_is_refused() -> None:
    p = plats()
    with pytest.raises(ValueError, match="unknown platform 'beos'"):
        p.resolve_platform("beos")


def test_an_empty_platform_is_not_no_platform() -> None:
    p = plats()
    with pytest.raises(ValueError):
        p.resolve_platform("")


# ------------------------------------------------------------------ the links


def test_a_bare_domain_becomes_an_https_link() -> None:
    assert links().instant_link("example.com") == "https://example.com"
    assert links().instant_link("www.example.co.uk/path?q=1") == "https://www.example.co.uk/path?q=1"


def test_a_domain_with_a_numeric_port_is_a_link() -> None:
    assert links().instant_link("localhost.example.com:8080") == "https://localhost.example.com:8080"


def test_a_domain_followed_by_a_word_is_not_a_scheme() -> None:
    """'example.com:http' matches the scheme pattern, because a dot is legal in a
    scheme name. It is a host and something that is not a port, so it is not a
    link at all - it used to be passed through for the client to refuse."""
    assert links().instant_link("example.com:http") is None
    assert links().instant_link("example.com:not a port") is None


def test_a_real_scheme_still_passes_through() -> None:
    assert links().instant_link("notion://page/123") == "notion://page/123"
    assert links().instant_link("mailto:sam@example.com") == "mailto:sam@example.com"
    assert links().instant_link("vscode://file/tmp/x.py") == "vscode://file/tmp/x.py"


def test_a_bundle_id_or_an_app_name_is_never_made_into_a_web_address() -> None:
    assert links().instant_link("com.apple.Notes") is None
    assert links().instant_link("Notes.app") is None
    assert links().instant_link("readme.md") is None


def test_an_explicit_scheme_is_kept_even_when_the_rest_is_not_a_domain() -> None:
    assert links().instant_link("mailto:sam@example.com") == "mailto:sam@example.com"
    assert links().instant_link("notion://page/123") == "notion://page/123"


def test_a_plain_name_is_not_a_link_at_all() -> None:
    assert links().instant_link("Notes") is None
    assert links().instant_link("my folder") is None


def test_a_plain_name_has_no_error_either() -> None:
    """Plain app and folder names are the client's business, not a refusal."""
    assert links().link_error("Notes") is None
    assert links().link_error("  Documents  ") is None


def test_http_https_and_mailto_are_the_only_schemes_allowed() -> None:
    l = links()
    assert l.link_error("https://example.com") is None
    assert l.link_error("http://example.com") is None
    assert l.link_error("mailto:sam@example.com") is None
    assert l.link_error("file:///etc/passwd") == l.REFUSED
    assert l.link_error("javascript:alert(1)") == l.REFUSED


def test_a_space_or_a_stray_percent_sign_is_refused() -> None:
    l = links()
    assert l.link_error("https://example.com/a b") == l.INVALID
    assert l.link_error("https://example.com/100%") == l.INVALID
    assert l.link_error("https://example.com/a%20b") is None


def test_a_link_with_no_host_or_with_credentials_in_it_is_refused() -> None:
    l = links()
    assert l.link_error("https://") == l.INVALID
    assert l.link_error("https://user:pw@example.com") == l.INVALID
    assert l.link_error("https://example.com:") == l.INVALID


def test_a_mailto_must_be_one_plain_address() -> None:
    l = links()
    assert l.link_error("mailto:sam@example.com?subject=Hi&body=There") is None
    assert l.link_error("mailto:sam@example.com?cc=other@example.com") == l.INVALID
    assert l.link_error("mailto:not-an-address") == l.INVALID
    assert l.link_error("mailto://sam@example.com") == l.INVALID


def test_a_mailto_body_may_not_smuggle_another_field() -> None:
    l = links()
    assert l.link_error("mailto:sam@example.com?subject=Hi&bcc=other@example.com") == l.INVALID
    assert l.link_error("mailto:sam@example.com?subject") == l.INVALID


def test_the_refusals_say_what_to_do_instead() -> None:
    l = links()
    assert l.REFUSED.startswith("open_scheme_refused:")
    assert l.INVALID.startswith("open_invalid_url:")
    assert "%20" in l.INVALID


def test_the_scheme_pattern_is_anchored_and_allows_the_usual_characters() -> None:
    l = links()
    assert l.SCHEME.match("https:") is not None
    assert l.SCHEME.match("web+app:") is not None
    assert l.SCHEME.match("1http:") is None
    assert l.SCHEME.match("a-b.c:") is not None
