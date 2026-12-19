"""A picture is drawn by a service and verified, or it is one sentence saying why not.

The bug this file is built against: "generate an image of a donkey" answered with an
artifact of kind `png` that `write_png` rendered as a text card, reported as made. Every
test here is about the two answers that are allowed instead - a real picture, decoded
and measured before it is saved, or a refusal that names what went wrong - and about the
poster, which must keep answering for the requests it is actually right for.

The service is never reached: each test hands `generate` an `httpx.MockTransport`, so
what is proved is this module's own behaviour on bytes a real service returns.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from drishti.providers import image as picture

ROUTE = "https://images.example.test/draw/{prompt}?w={width}&h={height}"


def a_picture(size: tuple[int, int] = (320, 240), fmt: str = "PNG") -> bytes:
    """A real image file of that size, made here rather than checked in as bytes."""
    buffer = io.BytesIO()
    picture_image = Image.new("RGB", size)
    pixels = picture_image.load()
    for x in range(size[0]):  # a gradient, so the bytes are not a blank rectangle
        for y in range(0, size[1], 4):
            pixels[x, y] = (x % 256, y % 256, (x + y) % 256)
    picture_image.save(buffer, fmt)
    return buffer.getvalue()


def served(body: bytes, status: int = 200, content_type: str = "image/png") -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=body, headers={"content-type": content_type})

    return httpx.MockTransport(handler)


def test_a_real_png_is_accepted_and_measured() -> None:
    fmt, width, height = picture.verify(a_picture((320, 240)))
    assert (fmt, width, height) == ("PNG", 320, 240)


def test_a_real_jpeg_is_accepted_too() -> None:
    fmt, width, height = picture.verify(a_picture((200, 400), "JPEG"))
    assert (fmt, width, height) == ("JPEG", 200, 400)


@pytest.mark.parametrize(
    "body,reason",
    [
        (b"", "empty"),
        (b"<html><body>rate limited</body></html>", "not an image file"),
        (b'{"error": "no such model"}', "not an image file"),
        (a_picture((32, 32)), "too small"),
    ],
)
def test_what_is_not_a_picture_is_refused_with_the_reason(body: bytes, reason: str) -> None:
    with pytest.raises(picture.NotAPicture) as refused:
        picture.verify(body)
    assert reason in str(refused.value)


def test_a_truncated_picture_is_refused_rather_than_half_saved() -> None:
    whole = a_picture((400, 300), "PNG")
    with pytest.raises(picture.NotAPicture):
        picture.verify(whole[: len(whole) // 2])


def test_a_picture_from_the_service_is_saved_as_a_png_that_decodes(tmp_path: Path) -> None:
    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "donkey.png",
        route=ROUTE,
        transport=served(a_picture((320, 240), "JPEG"), content_type="image/jpeg"),
    )
    assert answer.ok, answer.said
    written = tmp_path / "donkey.png"
    assert written.is_file()
    with Image.open(written) as saved:
        # The file is named .png and it is a PNG, whatever the service sent.
        assert saved.format == "PNG"
        assert saved.size == (320, 240)
    assert answer.data["width"] == 320
    assert answer.data["drawn_by"] == "images.example.test"


def test_the_sentence_names_where_the_words_went(tmp_path: Path) -> None:
    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "donkey.png",
        route=ROUTE,
        transport=served(a_picture()),
    )
    assert answer.ok
    assert "images.example.test" in answer.said
    assert "donkey" in answer.said


def test_a_rate_limited_service_is_one_sentence_and_no_file(tmp_path: Path) -> None:
    out = tmp_path / "donkey.png"
    answer = picture.generate(
        "generate an image of a donkey", out, route=ROUTE, transport=served(b"slow down", status=429)
    )
    assert not answer.ok
    assert "rate limited" in answer.said
    assert not out.exists()


def test_a_paid_plan_is_refused_by_name(tmp_path: Path) -> None:
    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "donkey.png",
        route=ROUTE,
        transport=served(b"pay", status=402),
    )
    assert not answer.ok
    assert "paid plan" in answer.said


def test_an_error_page_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    out = tmp_path / "donkey.png"
    answer = picture.generate(
        "generate an image of a donkey",
        out,
        route=ROUTE,
        transport=served(b"<html>oops</html>", content_type="text/html"),
    )
    assert not answer.ok
    assert "not a picture" in answer.said
    assert not out.exists()


def test_a_service_that_cannot_be_reached_is_a_sentence(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to host")

    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "donkey.png",
        route=ROUTE,
        transport=httpx.MockTransport(handler),
    )
    assert not answer.ok
    assert "could not be reached" in answer.said


def test_with_no_address_set_the_answer_says_so_and_never_connects(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("a build with no image service must not reach one")

    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "donkey.png",
        route="",
        transport=httpx.MockTransport(handler),
    )
    assert not answer.ok
    assert "no image service" in answer.said
    assert not (tmp_path / "donkey.png").exists()


def test_a_cleartext_address_is_refused(tmp_path: Path) -> None:
    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "donkey.png",
        route="http://images.example.test/{prompt}",
    )
    assert not answer.ok
    assert "cleartext" in answer.said


def test_a_request_with_no_subject_is_refused(tmp_path: Path) -> None:
    answer = picture.generate("generate an image", tmp_path / "x.png", route=ROUTE)
    assert not answer.ok
    assert "nothing in that request" in answer.said


@pytest.mark.parametrize(
    "instruction,prompt",
    [
        ("generate an image of a donkey", "a donkey"),
        ("make me a picture of a cat in a hat", "a cat in a hat"),
        ("create a graphic showing a bar chart", "a bar chart"),
        ("draw a donkey", "donkey"),
        ("generate an image of a red apple as a png", "a red apple"),
    ],
)
def test_the_request_s_own_words_are_taken_off_the_prompt(instruction: str, prompt: str) -> None:
    assert picture.prompt_from(instruction) == prompt


def test_the_shape_a_request_named_is_the_shape_asked_for() -> None:
    assert picture.size_for("generate a wide image of a valley") == (1280, 720)
    assert picture.size_for("generate a tall portrait image of a tree") == (720, 1280)
    assert picture.size_for("generate an image of a donkey") == (1024, 1024)


def test_the_provider_shape_serves_the_same_way(tmp_path: Path) -> None:
    provider = picture.ImageGen(route=ROUTE)
    answer = provider.serve(
        {
            "instruction": "generate an image of a donkey",
            "out": tmp_path / "donkey.png",
            "transport": served(a_picture()),
        }
    )
    assert answer.ok, answer.said
    assert (tmp_path / "donkey.png").is_file()


def test_a_save_that_fails_leaves_no_partial_file_behind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A rename that fails must not leave a `.part` file beside the picture."""

    def broken(source: Any, target: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(picture.os, "replace", broken)
    with pytest.raises(OSError):
        picture.generate(
            "generate an image of a donkey",
            tmp_path / "donkey.png",
            route=ROUTE,
            transport=served(a_picture()),
        )
    assert list(tmp_path.iterdir()) == []
