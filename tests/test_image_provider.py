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


def horde(after: int = 2, picture_bytes: bytes | None = None) -> httpx.MockTransport:
    """The three endpoints of a queue service: post a job, poll it, collect it."""
    import base64

    state = {"polls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/generate/async"):
            return httpx.Response(202, json={"id": "job-1", "kudos": 6.0})
        if "/generate/check/" in path:
            state["polls"] += 1
            if state["polls"] < after:
                return httpx.Response(200, json={"done": False, "queue_position": 900, "wait_time": 1800})
            return httpx.Response(200, json={"done": True, "queue_position": 0, "wait_time": 0})
        if "/generate/status/" in path:
            return httpx.Response(
                200, json={"generations": [{"img": base64.b64encode(picture_bytes or a_picture((256, 256))).decode()}]}
            )
        return httpx.Response(404, json={"message": "no such endpoint"})

    return httpx.MockTransport(handler)


def test_a_queued_service_is_posted_to_and_collected(tmp_path: Path) -> None:
    """Stable Horde is a job, not a GET: post, poll, collect, and verify the picture."""
    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "donkey.png",
        route="https://stablehorde.test",
        transport=horde(),
        poll_s=0,
    )
    assert answer.ok, answer.said
    assert answer.data["drawn_by"] == "stablehorde.test"
    assert answer.data["width"] == 256
    with Image.open(tmp_path / "donkey.png") as saved:
        assert saved.format == "PNG"


def test_the_sentence_says_how_long_the_queue_took(tmp_path: Path) -> None:
    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "donkey.png",
        route="https://stablehorde.test",
        transport=horde(after=3),
        poll_s=0,
    )
    assert answer.ok, answer.said
    assert "after waiting" in answer.said
    assert "waited_s" in answer.data


def test_a_job_still_queued_after_the_wait_is_refused_with_the_position(tmp_path: Path) -> None:
    out = tmp_path / "donkey.png"
    answer = picture.generate(
        "generate an image of a donkey",
        out,
        route="https://stablehorde.test",
        transport=horde(after=10_000),
        timeout_s=0.0,
        poll_s=0,
    )
    assert not answer.ok
    assert "still queued" in answer.said
    assert "900" in answer.said
    assert not out.exists()


def test_a_job_that_finishes_empty_is_refused(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/generate/async"):
            return httpx.Response(202, json={"id": "job-1"})
        if "/check/" in request.url.path:
            return httpx.Response(200, json={"done": True})
        return httpx.Response(200, json={"generations": []})

    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "donkey.png",
        route="https://stablehorde.test",
        transport=httpx.MockTransport(handler),
        poll_s=0,
    )
    assert not answer.ok
    assert "no picture in it" in answer.said


def test_the_service_s_own_free_limit_is_not_called_a_paid_plan(tmp_path: Path) -> None:
    """A 402 that says FREE_LIMIT is a wait, and saying "pay" would be a lie."""
    body = {
        "status": 402,
        "success": False,
        "error": {
            "code": "FREE_LIMIT",
            "message": "Free limit reached: 1 image every 45 seconds per network. Retry after 43s, or get "
            "unlimited images with a Pollinations API key",
        },
    }
    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "donkey.png",
        route=ROUTE,
        transport=served(httpx.Response(402, json=body).content, status=402, content_type="application/json"),
    )
    assert not answer.ok
    assert "one picture every 43 seconds" in answer.said
    assert "paid plan" not in answer.said


CF = "https://api.cloudflare.com/client/v4/accounts/acc-1/ai/run/@cf/black-forest-labs/flux-1-schnell"


def cloudflare(payload: Any, status: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload)

    return httpx.MockTransport(handler)


def test_cloudflare_returns_a_base64_picture_that_is_verified_and_saved(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import base64

    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")
    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "donkey.png",
        route=CF,
        transport=cloudflare({"success": True, "result": {"image": base64.b64encode(a_picture((512, 512))).decode()}}),
    )
    assert answer.ok, answer.said
    assert answer.data["drawn_by"] == "api.cloudflare.com"
    assert answer.data["width"] == 512
    with Image.open(tmp_path / "donkey.png") as saved:
        assert saved.format == "PNG"


def test_cloudflare_with_no_token_never_sends_a_request(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    monkeypatch.delenv("CF_API_TOKEN", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("no token means no request")

    answer = picture.generate(
        "generate an image of a donkey", tmp_path / "d.png", route=CF, transport=httpx.MockTransport(handler)
    )
    assert not answer.ok
    assert "no Cloudflare token" in answer.said
    assert not (tmp_path / "d.png").exists()


def test_cloudflare_with_a_wrong_token_says_the_token_was_refused(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "wrong")
    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "d.png",
        route=CF,
        transport=cloudflare({"success": False, "errors": [{"message": "Authentication error"}]}, status=401),
    )
    assert not answer.ok
    assert "refused the token" in answer.said


def test_cloudflare_error_body_is_named(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")
    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "d.png",
        route=CF,
        transport=cloudflare({"success": False, "errors": [{"message": "out of Neurons for today"}]}),
    )
    assert not answer.ok
    assert "out of Neurons for today" in answer.said


def test_cloudflare_with_no_image_field_is_refused(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")
    answer = picture.generate(
        "generate an image of a donkey", tmp_path / "d.png", route=CF, transport=cloudflare({"result": {}})
    )
    assert not answer.ok
    assert "without a picture in it" in answer.said


def test_cloudflare_with_a_base64_that_is_not_a_picture_is_refused(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import base64

    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")
    answer = picture.generate(
        "generate an image of a donkey",
        tmp_path / "d.png",
        route=CF,
        transport=cloudflare({"result": {"image": base64.b64encode(b"<html>no</html>").decode()}}),
    )
    assert not answer.ok
    assert "not a picture" in answer.said
    assert not (tmp_path / "d.png").exists()


def test_cloudflare_sends_a_jpeg_and_the_format_is_named_from_the_bytes(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The real service answered with base64 JPEG at 1024x1024, not PNG.

    So the mock serves a JPEG too: the format has to be read from the bytes that arrived
    and the saved file has to be a real PNG, because the name says .png.
    """
    import base64

    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")
    jpeg = a_picture((1024, 1024), "JPEG")
    answer = picture.generate(
        "generate an image of a red apple",
        tmp_path / "red-apple.png",
        route=CF,
        transport=cloudflare({"success": True, "result": {"image": base64.b64encode(jpeg).decode()}}),
    )
    assert answer.ok, answer.said
    assert answer.data["width"] == 1024 and answer.data["height"] == 1024
    assert answer.data["format"] == "PNG"
    with Image.open(tmp_path / "red-apple.png") as saved:
        assert saved.format == "PNG"
        assert saved.size == (1024, 1024)


def test_the_refusal_is_one_constant_the_registry_can_quote(tmp_path: Path) -> None:
    """A sentence a person reads is defined once, so a second copy cannot drift."""
    assert picture.REFUSAL.startswith("I cannot make a picture: no image service is set")
    answer = picture.generate("generate an image of a donkey", tmp_path / "d.png", route="")
    assert answer.said == picture.REFUSAL
    assert picture.generate("generate an image", tmp_path / "d.png", route=ROUTE).said == picture.NOTHING_TO_DRAW
