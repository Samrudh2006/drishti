"""What a frame may show: the shared app, and nothing else.

These tests look at pixels, because the mask is the part that is easy to delete
without a single test going red: a test of the decision would stay green with the
masking call removed, and the frame would leave with the whole desktop on it.
"""

from __future__ import annotations

import io

from PIL import Image

from drishti.capture.mask import BLACK, frame_for_model, prepare, secret_focus


def picture(width: int = 200, height: int = 120) -> Image.Image:
    """A frame where every pixel is lit, so any black pixel is one we masked."""
    image = Image.new("RGB", (width, height), (250, 240, 230))
    for x in range(0, width, 4):
        for y in range(0, height, 4):
            image.putpixel((x, y), (10, 20, 30))
    return image


def at(image: Image.Image, x: int, y: int) -> tuple[int, int, int]:
    return image.getpixel((x, y))  # type: ignore[return-value]


# -- the mask ------------------------------------------------------------------


def test_everything_outside_the_mask_is_black() -> None:
    image = picture()
    masked = prepare(image, None, [(40, 20, 60, 40)])
    assert at(masked, 10, 10) == BLACK, "outside the window is black"
    assert at(masked, 190, 110) == BLACK, "the corner of the frame is black"
    assert at(masked, 70, 40) != BLACK, "inside the window is the picture"


def test_the_pixels_inside_the_window_are_the_original_pixels() -> None:
    """Masking must not soften or shift what it keeps."""
    image = picture()
    masked = prepare(image, None, [(40, 20, 60, 40)])
    for x in range(45, 95, 7):
        for y in range(25, 55, 7):
            assert at(masked, x, y) == at(image, x, y), (x, y)


def test_a_region_keeps_only_what_is_inside_it() -> None:
    image = picture()
    masked = prepare(image, (0, 0, 100, 60), None)
    assert at(masked, 10, 10) != BLACK
    assert at(masked, 150, 100) == BLACK


def test_a_mask_that_names_no_window_keeps_nothing() -> None:
    """Fail closed: no windows to show is a frame of nothing, not a frame of all."""
    masked = prepare(picture(), None, [])
    assert at(masked, 10, 10) == BLACK
    assert at(masked, 100, 60) == BLACK


def test_the_original_picture_is_not_changed() -> None:
    image = picture()
    before = image.copy()
    prepare(image, None, [(40, 20, 60, 40)])
    assert image.tobytes() == before.tobytes()


# -- the frame that goes to the model ------------------------------------------


def test_a_frame_is_masked_before_it_is_sent() -> None:
    sent = frame_for_model(picture(), mask=[(40, 20, 60, 40)])
    assert sent is not None
    assert at(sent, 5, 5) == BLACK
    assert at(sent, 70, 40) != BLACK


def test_a_password_field_means_no_frame_at_all() -> None:
    sent = frame_for_model(picture(), mask=[(40, 20, 60, 40)], focus={"role": "Edit", "secure": True})
    assert sent is None


def test_a_field_whose_secrecy_cannot_be_read_means_no_frame() -> None:
    sent = frame_for_model(picture(), focus={"role": "Edit", "secure": None})
    assert sent is None


def test_an_ordinary_field_is_fine() -> None:
    sent = frame_for_model(picture(), focus={"role": "Edit", "secure": False})
    assert sent is not None


def test_a_button_in_focus_is_not_a_password_question() -> None:
    sent = frame_for_model(picture(), focus={"role": "Button", "secure": None})
    assert sent is not None


def test_focus_in_another_app_does_not_blind_the_agent() -> None:
    """An elevated window with focus used to stop every frame in the run."""
    sent = frame_for_model(
        picture(),
        mask=[(0, 0, 200, 120)],
        focus={"role": "Edit", "secure": None, "app": "Administrator: Command Prompt"},
        shared_app="Notepad",
    )
    assert sent is not None


def test_focus_in_the_shared_app_withholds_the_frame() -> None:
    sent = frame_for_model(
        picture(),
        focus={"role": "Edit", "secure": None, "app": "Notepad"},
        shared_app="Notepad",
    )
    assert sent is None


def test_the_reasons_are_sentences() -> None:
    for report in (
        None,
        {},
        {"role": "Edit", "secure": True},
        {"role": "Edit", "secure": None},
        {"role": "Edit", "secure": False},
        {"role": "Button"},
        {"role": "Edit", "secure": None, "app": "x"},
    ):
        withhold, why = secret_focus(report, shared_app="y" if report and report.get("app") else "")
        assert isinstance(withhold, bool)
        assert why and why[0].isalpha() and " " in why, why


def test_a_masked_frame_still_encodes() -> None:
    """The masked picture is still a picture: the encoder gets a usable image."""
    from drishti.capture.gate import encode_jpeg

    jpeg = encode_jpeg(prepare(picture(), None, [(40, 20, 60, 40)]), 70)
    assert jpeg.startswith(b"\xff\xd8")
    with Image.open(io.BytesIO(jpeg)) as back:
        assert back.size == (200, 120)
