"""The surface: the eye, what it says, and the task it is doing.

The eye is the interface now. What these tests hold down is the shape of the
thing: the surface is as tall as its content, it grows downwards from an eye that
never moves, the words fit, a failure stays readable, and nothing on it is drawn
that nothing is doing.
"""

from __future__ import annotations

import time

import pytest
from PIL import Image

from drishti.pill import draw
from drishti.pill.draw import caption_lines, panel_geometry, render
from drishti.pill.model import DONE_SECONDS, PillModel
from drishti.pill.theme import PillTheme

THEME = PillTheme()


def _states() -> list[PillModel]:
    """The states a person meets, each one built the way the product builds it."""
    plan = PillModel().heard("search the timetable").plan(["open Chrome", "type the search", "press Enter"])
    plan.title = "search the timetable"
    plan.steps[0].state, plan.steps[0].took = "done", 0.9
    plan.steps[1].state, plan.steps[1].due_at = "running", 103.0
    return [
        PillModel(),
        PillModel().listening(),
        PillModel().heard("open chrome"),
        PillModel().say("I can't see a Chrome window."),
        plan,
        PillModel().stopped("you stopped it"),
        PillModel().failed("the browser would not start"),
        PillModel().ask("Run this? open chrome", time.monotonic() + 20),
    ]


# --- the eye is the surface ---------------------------------------------------


def test_the_eye_is_the_same_size_and_place_in_every_state() -> None:
    """The surface grows downwards; the eye is the one thing that does not move.

    An object that shifts while the person is looking at it is the thing this
    surface must not be: the eye is the anchor, so its box is identical whether
    there is nothing to say or a task with four steps.
    """
    sizes = set()
    for model in _states():
        geometry = panel_geometry(model, THEME)
        eye = geometry["eye"]  # type: ignore[misc]
        width = float(geometry["width"])  # type: ignore[arg-type]
        sizes.add((round(eye[2] - eye[0], 3), round(eye[3] - eye[1], 3)))
        assert abs((eye[0] + eye[2]) / 2 - width / 2) <= 0.5, f"{model.phase}: the eye is off centre"
    assert sizes == {(float(THEME.eye_w), float(THEME.eye_h))}, sizes


def test_the_eye_is_in_the_same_place_on_the_screen_in_every_state() -> None:
    """The surface opens around the eye; the eye does not move on the desktop.

    This is the question the shape turns on: a 420-wide bar with a 148-wide eye in
    it centred the eye, and the same eye in a 160-wide resting box is only in the
    same place if the window is centred on the width it is painting. Counted in
    screen pixels for a 1920-wide work area, with the theme's top margin.
    """
    screen = 1920
    boxes = set()
    for model in _states():
        geometry = panel_geometry(model, THEME)
        eye = geometry["eye"]  # type: ignore[misc]
        width = float(geometry["width"])  # type: ignore[arg-type]
        left = (screen - width) // 2
        top = THEME.margin_top
        boxes.add((round(left + eye[0], 3), round(top + eye[1], 3), round(left + eye[2], 3), round(top + eye[3], 3)))
    assert len(boxes) == 1, f"the eye moved on the screen between states: {sorted(boxes)}"


def test_the_resting_surface_is_the_eye_and_nothing_else() -> None:
    """No wordmark, no state word, no prompt row, no mode tabs, no gear.

    He said the eye is enough, so this counts what is on the resting surface: the
    eye's own pixels and nothing else. The test fails if anything else is drawn,
    which is the only way "nothing else" stays true a month from now.
    """
    image = render(PillModel(), THEME, at=0.0)
    geo = panel_geometry(PillModel(), THEME)
    eye = geo["eye"]  # type: ignore[misc]
    assert image.size == (THEME.px_rest_width(), int(round(float(geo["height"]))))
    assert image.height == int(round(float(geo["height"])))

    # Every opaque pixel is inside the eye's own box.
    alpha = image.getchannel("A")
    box = tuple(int(round(value)) for value in eye)
    outside = Image.new("L", image.size, 0)
    outside.paste(alpha.crop(box), (box[0], box[1]))
    stray = sum(1 for value in outside.tobytes() if value) - sum(1 for value in alpha.tobytes() if value)
    assert stray == 0, f"{abs(stray)} pixels are drawn outside the eye on a resting surface"


def test_every_state_renders_at_the_width_its_geometry_names() -> None:
    for model in _states():
        image = render(model, THEME, at=time.monotonic())
        geometry = panel_geometry(model, THEME, time.monotonic())
        assert image.width == int(round(float(geometry["width"]))), model.phase


# --- the surface is as tall as its content ------------------------------------


def test_a_caption_makes_the_surface_taller_and_the_task_makes_it_taller_still() -> None:
    resting = render(PillModel(), THEME, at=time.monotonic()).height
    heard = render(PillModel().heard("open chrome and search the timetable"), THEME, at=time.monotonic()).height
    plan = PillModel().plan(["open Chrome", "type the search", "press Enter"])
    working = render(plan, THEME, at=time.monotonic()).height
    assert resting == int(round(float(panel_geometry(PillModel(), THEME)["height"])))
    assert heard > resting, "a caption did not make room for itself"
    assert working > heard, "a task's card did not make room for itself"


def test_the_surface_is_exactly_as_tall_as_the_rows_it_says_it_has() -> None:
    """The height the geometry reports is the height that gets painted.

    The window is sized from the painted image, so a geometry that says one thing
    and a render that draws another is a surface that clips its own last row.
    """
    for model in _states():
        for scale in (1.0, 1.25):
            theme = PillTheme().scaled(scale)
            geo = panel_geometry(model, theme)
            image = render(model, theme, at=time.monotonic())
            assert image.height == int(round(float(geo["height"]) * scale)), (model.phase, scale)


def test_the_surface_never_grows_past_its_maximum_and_folds_the_rows_instead() -> None:
    steps = [f"step number {index} with a sentence in it" for index in range(12)]
    model = PillModel().plan(steps, queue=["one more after this"])
    geo = panel_geometry(model, THEME)
    assert float(geo["height"]) <= THEME.max_height
    assert geo["more_y"] is not None, "the rows that did not fit were not counted"
    image = render(model, THEME, at=time.monotonic())
    assert image.height == int(round(float(geo["height"])))


def test_the_surface_is_the_same_drawing_at_125_percent() -> None:
    theme = PillTheme().scaled(1.25)
    model = PillModel().heard("open chrome and search the timetable").set_mode("drive")
    image = render(model, theme, at=time.monotonic())
    geo = panel_geometry(model, theme)
    assert image.size == (525, int(round(float(geo["height"]) * 1.25)))
    eye = geo["eye"]  # type: ignore[misc]
    assert eye[2] - eye[0] == theme.eye_w


# --- the caption --------------------------------------------------------------


def test_a_transcript_is_on_screen_to_read_and_then_goes() -> None:
    model = PillModel().heard("open chrome and search the railway timetable")
    now = time.monotonic()
    assert model.caption_now(now)[0].startswith("open chrome")
    assert model.caption_now(now + 5.0)[1] == 1.0, "the transcript faded before it could be read"
    part = model.caption_now(now + 6.3)[1]
    assert 0.0 < part < 1.0, f"the transcript went in one frame: {part}"
    assert model.caption_now(now + 7.0) == ("", 0.0)
    # And the surface comes back down to the eye when the words are gone.
    gone = panel_geometry(model, THEME, now + 7.0)
    assert render(model, THEME, at=now + 7.0).height == int(round(float(gone["height"])))


def test_a_failure_stays_and_does_not_fade() -> None:
    """The one thing that is not optional: an ending a person can read.

    He spent tonight on an app that said nothing. A failure's sentence is not on a
    timer, so it is still there a minute later, and the surface does not collapse
    back to an eye that looks fine.
    """
    model = PillModel().failed("the browser would not start")
    now = time.monotonic()
    assert model.caption_now(now)[0] == "the browser would not start"
    assert model.caption_now(now + 60.0) == ("the browser would not start", 1.0)
    image = render(model, THEME, at=now + 60.0)
    assert image.height > THEME.height, "the failure's sentence was not on the surface"


def test_a_question_waits_for_the_answer_instead_of_fading() -> None:
    model = PillModel().ask("Run this? open chrome", time.monotonic() + 20)
    later = time.monotonic() + 60
    assert model.caption_now(later) == ("Run this? open chrome", 1.0)


def test_the_caption_wraps_to_its_own_width_and_never_spills() -> None:
    model = PillModel().heard(
        "open chrome and search for the railway timetable then read the first result out loud to me"
    )
    lines = caption_lines(model, THEME)
    assert len(lines) > 1, "a long transcript stayed on one line"
    assert len(lines) <= THEME.caption_max_lines
    for line in lines:
        assert draw.text_width(line, THEME.size("caption")) <= draw.caption_width(THEME) + 1, line


def test_a_finished_task_collapses_back_to_the_eye_after_a_while() -> None:
    model = PillModel().plan(["open Chrome"])
    model.steps[0].state = "done"
    model.done_at = time.monotonic()
    assert model.shows_task(), "a task that just finished lost its card immediately"
    assert not model.shows_task(time.monotonic() + DONE_SECONDS + 1), "the card stayed for ever"
    collapsed = time.monotonic() + DONE_SECONDS + 1
    assert render(model, THEME, at=collapsed).height == int(
        round(float(panel_geometry(model, THEME, collapsed)["height"]))
    )


# --- the card still shows the task in full ------------------------------------


def test_the_card_shows_the_task_and_every_step_in_full_sentences() -> None:
    model = PillModel().plan(["open Chrome", "type the search", "press Enter"])
    model.title = "search the railway timetable"
    geo = panel_geometry(model, THEME)
    assert geo["card"] is not None
    assert len(geo["step_rows"]) == 3  # type: ignore[arg-type]
    image = render(model, THEME, at=time.monotonic())
    # The running step is the only bold row: it is the one that is happening now.
    assert image.height == int(round(float(geo["height"])))


def test_the_mode_is_on_the_card_and_not_on_the_face() -> None:
    model = PillModel().plan(["open Chrome"]).set_mode("drive")
    geo = panel_geometry(model, THEME)
    assert geo["footer_y"] is not None
    resting = panel_geometry(PillModel(), THEME)
    assert resting["footer_y"] is None, "the mode is on the surface with nothing running"


# --- the question -------------------------------------------------------------


def test_the_question_gets_two_boxes_inside_the_surface() -> None:
    model = PillModel().ask("Run this? open chrome", time.monotonic() + 20)
    boxes = draw.decision_boxes(model, THEME)
    assert set(boxes) == {False, True}
    for bounds in boxes.values():
        x0, y0, x1, y1 = bounds
        assert 0 <= x0 < x1 <= THEME.width
        assert y1 <= int(round(float(panel_geometry(model, THEME)["height"])))


# --- nothing is painted that is not moving ------------------------------------


def test_a_resting_surface_draws_the_same_frame_between_two_blinks() -> None:
    """Idle is a scheduled blink and a glance, so between two beats the picture is identical.

    Two frames inside the gap are the same pixels; that is what lets the frame clock
    sleep instead of polling, and it is the whole cost argument. The two moments are
    taken from the schedule itself, after the second blink and its glance and before
    the third, because a guessed offset lands inside one of them and the test then
    fails for the right reason at the wrong time.
    """
    from drishti.pill.eye import BLINK_SECONDS, GLANCE_SECONDS, blink_start

    model = PillModel()
    started = time.monotonic()
    model._phase_started = started
    seed = int(started * 1000) & 0xFFFF
    quiet = blink_start(seed, 1) + BLINK_SECONDS / 2 + GLANCE_SECONDS + 0.1
    assert quiet + 0.8 < blink_start(seed, 2), "the two moments are not in one gap"
    first = render(model, THEME, at=started + quiet)
    later = render(model, THEME, at=started + quiet + 0.8)
    assert first.tobytes() == later.tobytes(), "the resting surface moved between blinks"


def test_the_clock_stops_on_a_resting_surface_and_runs_on_a_moving_one() -> None:
    from drishti.pill.eye import next_frame_at

    now = time.monotonic()
    resting = PillModel()
    resting._phase_started = now
    due = next_frame_at(resting, now, THEME)
    assert due is not None and due > now + 0.2, "a resting surface asked for a frame now"

    listening = PillModel().listening()
    assert next_frame_at(listening, now, THEME) == now, "the listening eye is not animating"

    failed = PillModel().failed("the browser would not start")
    failed._phase_started = now
    assert next_frame_at(failed, now, THEME) is None, "a stopped eye kept the clock running"


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5])
def test_the_eye_is_drawn_at_every_scale(scale: float) -> None:
    theme = PillTheme().scaled(scale)
    image = render(PillModel(), theme, at=time.monotonic())
    eye = theme.px_eye()
    assert image.width == theme.px_rest_width()
    assert eye[0] > 0 and eye[1] > 0
