"""What the capture gate does with a frame, pinned before it is rewritten.

`tests/test_engine_capture.py` says what the gate is for: the long edge is capped,
the same image is not copied, an unchanged frame is dropped, and a changed one is
kept and marked. It does not say where the edges are. This file does, because the
edges are what a person feels: a frame dropped that should have been kept is a
model working from a stale screen, and a frame kept that should have been dropped
is the loop paying for the same picture twice.

Measured from the module as it stands: the thumbnail is 96 by 60, the default
threshold is 1.5 of a 0..255 scale, the heartbeat is two seconds, a score equal to
the threshold counts as a change, and a frame exactly one heartbeat old is kept.
"""

from __future__ import annotations

import io

from PIL import Image

from drishti.capture import gate


def image(size: tuple[int, int] = (400, 300), colour: str = "white", mode: str = "RGB") -> Image.Image:
    return Image.new(mode, size, colour)


# ---------------------------------------------------------------- the geometry


def test_the_thumbnail_is_ninety_six_by_sixty() -> None:
    assert gate.THUMB == (96, 60)


def test_a_long_edge_under_the_cap_is_left_alone() -> None:
    assert gate.fit_size(1280, 720, 1280) == (1280, 720)
    assert gate.fit_size(800, 600, 1280) == (800, 600)
    assert gate.fit_size(3, 4000, 1280) == (1, 1280), "the short edge rounds, it is not kept"


def test_a_scaled_size_never_rounds_to_nothing() -> None:
    assert gate.fit_size(4000, 3, 1280) == (1280, 1)
    assert gate.fit_size(1, 40000, 100) == (1, 100)


def test_the_scale_keeps_the_aspect_it_was_given() -> None:
    width, height = gate.fit_size(1920, 1080, 640)
    assert (width, height) == (640, 360)
    width, height = gate.fit_size(1366, 768, 800)
    assert abs(width / height - 1366 / 768) < 0.01


def test_an_image_that_fits_comes_back_as_the_same_object() -> None:
    img = image((100, 100))
    assert gate.downscale(img, 640) is img


def test_a_downscale_is_a_new_image_of_the_capped_size() -> None:
    img = image((1920, 1080))
    out = gate.downscale(img, 640)
    assert out is not img
    assert out.size == (640, 360)
    assert img.size == (1920, 1080), "the frame it was given is not modified"


# ------------------------------------------------------------------ the encoder


def test_a_jpeg_is_a_jpeg_whatever_the_frame_was() -> None:
    for mode, colour in (("RGB", "white"), ("L", 128), ("RGBA", "white"), ("P", "white")):
        data = gate.encode_jpeg(image((40, 30), colour, mode))
        assert data.startswith(b"\xff\xd8\xff"), mode
        assert Image.open(io.BytesIO(data)).mode == "RGB", mode


def test_the_quality_is_the_one_asked_for() -> None:
    img = image((64, 64), "gray")
    assert gate.encode_jpeg(img) == gate.encode_jpeg(img, quality=70), "the default is seventy"
    assert gate.encode_jpeg(img, quality=10) != gate.encode_jpeg(img, quality=95), "quality reaches the encoder"


def test_a_thumbnail_is_gray_and_fixed_size() -> None:
    thumb = gate.thumbnail(image((1920, 1080)))
    assert (thumb.size, thumb.mode) == (gate.THUMB, "L")


# -------------------------------------------------------------- the score itself


def test_nothing_to_compare_against_is_everything_changed() -> None:
    assert gate.diff_score(None, gate.thumbnail(image())) == 255.0


def test_two_identical_frames_score_nothing_and_opposites_score_high() -> None:
    white = gate.thumbnail(image())
    black = gate.thumbnail(image(colour="black"))
    assert gate.diff_score(white, white) == 0.0
    assert gate.diff_score(white, black) > 200
    assert isinstance(gate.diff_score(white, black), float)


# --------------------------------------------------------------- the change gate


def test_the_defaults_are_a_one_and_a_half_point_threshold_and_a_two_second_heartbeat() -> None:
    g = gate.ChangeGate()
    assert (g.threshold, g.heartbeat_s) == (1.5, 2.0)
    assert g.last_thumb is None
    assert g.last_kept_t is None


def test_the_first_frame_has_nothing_to_differ_from_so_it_counts_as_changed() -> None:
    keep, changed, score = gate.ChangeGate().check(image(), 10.0)
    assert (keep, changed, score) == (True, True, 255.0)


def test_a_score_equal_to_the_threshold_is_a_change() -> None:
    white = image()
    other = image((400, 300), (200, 200, 200))
    score = gate.diff_score(gate.thumbnail(white), gate.thumbnail(other))
    at = gate.ChangeGate(threshold=score, heartbeat_s=100.0)
    at.check(white, 10.0)
    assert at.check(other, 10.1)[1] is True
    just_over = gate.ChangeGate(threshold=score + 1e-6, heartbeat_s=100.0)
    just_over.check(white, 10.0)
    assert just_over.check(other, 10.1)[1] is False


def test_a_frame_exactly_one_heartbeat_old_is_kept() -> None:
    g = gate.ChangeGate(threshold=1.5, heartbeat_s=2.0)
    g.check(image(), 10.0)
    keep, changed, score = g.check(image(), 12.0)
    assert (keep, changed, score) == (True, False, 0.0)


def test_a_dropped_frame_leaves_the_comparison_and_the_clock_where_they_were() -> None:
    g = gate.ChangeGate(threshold=1.5, heartbeat_s=100.0)
    white = image()
    g.check(white, 10.0)
    kept_thumb = g.last_thumb
    g.check(white, 10.5)
    assert g.last_kept_t == 10.0
    assert g.last_thumb is kept_thumb
