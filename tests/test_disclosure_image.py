"""The image service: a picture's words leaving this machine, and where they go.

The disclosure exists because a service that receives something a person typed is a
destination, and a destination nobody named is the drift this whole mechanism is built
against. A picture is drawn by a service - nothing in this build can draw one - so the
address in `config.image_route` is on the list, and turning it off takes it off the list
rather than leaving a line about a service that is no longer used.
"""

from __future__ import annotations

from drishti.config import Config
from drishti.disclosure import ADDRESS_FIELDS, ROLES, services, text, unclaimed


def test_every_image_field_has_a_role() -> None:
    assert unclaimed("image service") == []


def test_an_image_field_that_loses_its_role_fails_here(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import drishti.disclosure as disclosure

    monkeypatch.delitem(disclosure.ROLES, "image_route")
    assert disclosure.unclaimed("image service") == ["image_route"]


def test_the_image_service_receives_the_words_that_were_asked_for() -> None:
    assert ROLES["image_route"] == ("image generator", "the words you asked to be turned into a picture")


def test_the_default_config_names_no_image_service() -> None:
    """Pictures are off until somebody names an address, so there is no line to read."""
    assert "image_route" in ADDRESS_FIELDS
    assert Config().image_route == ""
    assert "image generator ->" not in text(Config())


def test_a_named_image_service_is_on_the_list_with_what_it_receives() -> None:
    config = Config()
    config.image_route = "https://stablehorde.net"
    body = text(config)
    assert "image generator -> stablehorde.net" in body, body
    assert "the words you asked to be turned into a picture" in body


def test_turning_pictures_off_takes_the_line_off_the_list() -> None:
    config = Config()
    config.image_route = ""
    assert all(service.role != "image generator" for service in services(config))
    assert "image generator ->" not in text(config)


def test_a_route_on_this_machine_is_named_as_this_machine() -> None:
    config = Config()
    config.image_route = "http://127.0.0.1:8080/draw/{prompt}"
    assert "image generator -> this machine" in text(config)


def test_a_cloudflare_route_is_named_by_its_host() -> None:
    config = Config()
    config.image_route = (
        "https://api.cloudflare.com/client/v4/accounts/acc-1/ai/run/@cf/black-forest-labs/flux-1-schnell"
    )
    assert "image generator -> api.cloudflare.com" in text(config)
