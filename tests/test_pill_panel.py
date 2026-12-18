"""The panel's rows: the header, the voice row, the mode row, and the step list.

These are tests of the panel as a person reads it: which words are in which row,
that the rows do not overlap, that the active mode is the one that is filled, that
a step says what it took and a step that has not run says nothing, that the panel
is the same drawing at 125% as at 100%, and that nothing moves when nothing is
happening.
"""

from __future__ import annotations

import dataclasses

import threading
import time

import pytest
from PIL import Image

from drishti.pill import draw, palette
from drishti.pill.draw import panel_geometry, render, text_width, voice_lines
from drishti.pill.feed import PillFeed
from drishti.pill.model import (
    HOLD_TEXT,
    KEY_CAPS,
    MODE_NOTES,
    MODES,
    STATE_WORDS,
    VOICE_PROMPT,
    PillModel,
    Step,
    step_time,
)
from drishti.pill.theme import PillTheme

THEME = PillTheme()
# The panel's ground is a picture now, so a test that compares two renders pixel by
# pixel, or counts ink in a band, draws on the flat ink underneath: it is measuring
# the layout, not the sky.
FLAT = dataclasses.replace(PillTheme(), background_image="")


def _states() -> list[PillModel]:
    """The seven states the pill has, each one built the way the product builds it."""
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
    ]


# --- the header ---------------------------------------------------------------


def test_every_state_has_its_own_word_in_the_header() -> None:
    """The header says which state the pill is in, as one word a person can read."""
    words = [model.state_word() for model in _states()]
    assert len(set(words)) == len(words), words
    for model in _states():
        assert model.state_word() in STATE_WORDS.values()
        assert len(model.state_word()) <= 24, model.state_word()


def test_the_copy_is_written_for_this_product_and_this_person() -> None:
    """The screenshot's words are its own. Ours name this product, and they are plain."""
    ours = set(STATE_WORDS.values()) | set(MODE_NOTES.values()) | {VOICE_PROMPT}
    for phrase in ("Waiting for you", "Works inside the target app", "Ask "):
        assert all(phrase not in text for text in ours), phrase
    assert not any(text.endswith("to do something") for text in ours)
    assert VOICE_PROMPT == "Tell Drishti what to do"
    assert "Drishti" in VOICE_PROMPT


def test_the_header_has_the_mark_the_state_and_a_settings_affordance() -> None:
    geo = panel_geometry(PillModel(), THEME)
    image = render(PillModel(), THEME, at=0.0).convert("RGBA")
    header_y = float(geo["header_y"])
    # The mark is at the left of the header row.
    mark_region = image.crop((THEME.padding_x, int(header_y), THEME.padding_x + 30, int(header_y + THEME.header_h)))
    assert any(pixel[3] for pixel in mark_region.getdata()), "no mark in the header"
    # The gear is at the right of the header row, and it is drawn.
    gear = image.crop((THEME.width - THEME.padding_x - 16, int(header_y), THEME.width - THEME.padding_x, int(header_y + THEME.header_h)))
    ink = [pixel for pixel in gear.getdata() if pixel[3] > 40]
    assert len(ink) > 20, f"the settings affordance is not drawn: {len(ink)} pixels"


def test_the_header_mark_is_his_tile_and_it_does_not_move() -> None:
    """The header carries his eye on his white tile, as drawn, at 36px.

    It is a picture of his artwork, not a drawing of ours, so it has no phases to
    run: the same model at two different moments gives the same header, and the
    tile's own white ground is in the header where the tile is.
    """
    model = PillModel().heard("open Notepad")
    first = render(model, THEME, at=0.0)
    later = render(model, THEME, at=4.0)
    header = (0, 0, THEME.width, THEME.padding_y + THEME.header_h)
    assert first.crop(header).tobytes() == later.crop(header).tobytes(), "the header mark moved"

    mark = first.crop((THEME.padding_x, THEME.padding_y, THEME.padding_x + THEME.px_mark(), THEME.padding_y + THEME.px_mark()))
    whites = [pixel for pixel in mark.getdata() if pixel[3] > 200 and min(pixel[:3]) > 235]
    assert len(whites) > 100, "his white tile is not in the header"
    greens = [pixel for pixel in mark.getdata() if pixel[3] > 200 and pixel[1] > pixel[0] + 25]
    assert len(greens) > 100, "his eye is not in the header"


# --- the rows -----------------------------------------------------------------


def test_the_rows_are_in_order_and_never_overlap() -> None:
    for model in _states():
        geo = panel_geometry(model, THEME)
        header_y = float(geo["header_y"])
        voice_y = float(geo["voice_y"])
        mode_y = float(geo["mode_y"])
        note_y = float(geo["note_y"])
        assert header_y + THEME.header_h <= voice_y
        assert voice_y + float(geo["voice_h"]) <= mode_y
        assert mode_y + THEME.mode_h <= note_y
        assert note_y + THEME.note_h <= float(geo["height"])


def test_the_resting_panel_is_the_theme_height_and_a_task_makes_it_taller() -> None:
    resting = render(PillModel(), THEME)
    assert resting.size == (THEME.px_width, THEME.px_height)
    plan = PillModel().plan(["one", "two", "three", "four"])
    assert render(plan, THEME).size[1] > resting.size[1]
    assert THEME.height_for(PillModel()) == THEME.height


def test_every_state_renders_at_the_panels_width() -> None:
    for model in _states():
        image = render(model, THEME, at=100.0)
        assert image.size[0] == THEME.px_width
        assert image.size[1] == int(round(THEME.height_for(model) * THEME.scale))


# --- the mode row -------------------------------------------------------------


def test_the_mode_row_is_the_three_modes_the_client_runs_in() -> None:
    assert MODES == ("dry-run", "background", "drive")
    assert THEME.modes == MODES
    assert PillModel().mode == "dry-run", "the shipped default is a dry run"
    model = PillModel().set_mode("background")
    assert model.mode_name() == "Background"
    assert model.mode_note() == MODE_NOTES["background"]
    # A mode the product does not have is not shown as one: it falls back to the
    # safe one rather than inventing a fourth name.
    assert PillModel().set_mode("warp").mode == "dry-run"


def test_each_mode_says_what_it_does_to_the_machine() -> None:
    notes = {mode: PillModel().set_mode(mode).mode_note() for mode in MODES}
    assert len(set(notes.values())) == len(notes), notes
    for mode, note in notes.items():
        assert note.endswith("."), (mode, note)
        assert len(note) <= 66, f"{mode}'s note is too long for one line: {len(note)}"
        assert text_width(note, THEME.type_scale["note"]) <= (THEME.width - THEME.padding_x * 2), mode
    assert "changes nothing" in notes["dry-run"]
    assert "app in front" in notes["background"]
    assert "pointer" in notes["drive"]


def test_only_the_active_mode_is_filled() -> None:
    """One look at the row has to say whether a run will touch the machine."""
    for active in MODES:
        image = render(PillModel().set_mode(active), THEME, at=0.0).convert("RGB")
        geo = panel_geometry(PillModel(), THEME)
        row_top = float(geo["mode_y"])
        inner = 3
        span = (THEME.width - THEME.padding_x * 2 - inner * 2) / len(MODES)
        cream = palette.rgb(palette.CREAM)
        for index, mode in enumerate(MODES):
            # The left end of each segment, above the words: filled only when active.
            x = int(THEME.padding_x + inner + index * span + 6)
            pixel = image.getpixel((x, int(row_top + 6)))
            filled = all(abs(pixel[channel] - cream[channel]) <= 12 for channel in range(3))
            assert filled is (mode == active), (active, mode, pixel)


# --- the voice row ------------------------------------------------------------


def test_the_voice_row_says_what_it_heard_and_what_it_says() -> None:
    assert PillModel().voice_line() == "Tell Drishti what to do"
    assert PillModel().set_muted(True).voice_line() == "Microphone muted"
    assert PillModel().heard("open chrome").voice_line() == "\u201copen chrome\u201d"
    assert PillModel().say("I can't see a Chrome window.").voice_line() == "I can't see a Chrome window."
    assert PillModel().stopped("you stopped it").voice_line() == "you stopped it"
    assert PillModel().failed("model down").voice_line() == "model down"
    # While listening the waveform takes the row and the header already says so.
    assert PillModel().listening().voice_line() == ""


def test_a_long_transcript_gets_a_second_line_instead_of_being_cut() -> None:
    """The transcript is the one line a wrong word has to be visible in."""
    short = PillModel().heard("open chrome")
    long = PillModel().heard("open chrome and search the railway timetable for tomorrow morning")
    assert len(voice_lines(short, THEME)) == 1
    lines = voice_lines(long, THEME)
    assert len(lines) == 2, lines
    assert THEME.height_for(long) == THEME.height_for(short) + 16
    # Both lines fit the row: nothing is drawn past the panel's edge.
    available = draw.voice_line_width(THEME)
    for line in lines:
        assert text_width(line, THEME.type_scale["prompt"]) <= available, line
    # And the words are all still there, apart from the closing quote mark.
    assert "timetable" in " ".join(lines)


def test_the_key_badge_names_the_keys_the_hotkey_uses() -> None:
    assert KEY_CAPS == ("Ctrl", "Alt", "Space")
    for cap in KEY_CAPS:
        assert cap in HOLD_TEXT, cap


def test_the_row_invites_nothing_it_cannot_deliver() -> None:
    """The key badge is gone until the chord it names exists in the client.

    It used to draw Ctrl Alt Space on the invitation row. The installed client never
    registered that chord - `client/hotkey.py` is wired in `talk.py` and
    `session_build.py` only - so the panel's first line told a person to press keys that
    did nothing, and on v0.1.4 that is the first sentence he read. The badge comes back
    with the hook, and this test then changes with it.
    """
    prompt = render(PillModel(), FLAT, at=0.0).convert("RGB")
    heard = render(PillModel().heard("open chrome"), FLAT, at=0.0).convert("RGB")
    geo = panel_geometry(PillModel(), THEME)
    band = (int(THEME.width - THEME.padding_x - 100), int(geo["voice_y"]), THEME.width - THEME.padding_x, int(geo["voice_y"] + 30))

    def ink(image: Image.Image) -> int:
        return sum(1 for pixel in image.crop(band).getdata() if sum(pixel) > 200)

    assert ink(prompt) < 40, "a key badge is drawn on a chord the client does not have"
    assert ink(heard) <= ink(prompt), "the row says something it cannot deliver when it speaks"


# --- the step list ------------------------------------------------------------


def test_a_finished_step_says_how_long_it_took_and_a_pending_one_says_nothing() -> None:
    model = PillModel().plan(["one", "two", "three"])
    model.steps[0].state, model.steps[0].took = "done", 0.94
    model.steps[1].state, model.steps[1].started = "running", 100.0
    assert step_time(model.steps[0], 100.0) == "0.9 s"
    assert step_time(model.steps[2], 100.0) == "", "a step nobody has reached has no time"
    # The running step shows how long it has been running when the feed has not
    # said when it will act: a measured number, never a spinner.
    assert step_time(model.steps[1], 101.2) == "1.2 s"
    model.steps[1].due_at = 103.4
    assert step_time(model.steps[1], 100.0) == "in 3 s"


def test_the_running_step_shows_the_time_left_in_the_live_colour() -> None:
    model = PillModel().plan(["one", "two"])
    model.steps[0].state, model.steps[0].took = "done", 1.1
    model.steps[1].state, model.steps[1].due_at = "running", 103.0
    image = render(model, THEME, at=100.0).convert("RGB")
    geo = panel_geometry(model, THEME)
    rows = geo["step_rows"]
    assert isinstance(rows, list)
    marigold = palette.rgb(palette.MARIGOLD)
    card = geo["card"]
    assert isinstance(card, tuple)
    right = card[2] - THEME.padding_x

    def time_colours(index: int) -> set[tuple[int, int, int]]:
        cy = float(rows[index]["y"]) + THEME.step_h / 2
        region = image.crop((int(right - 60), int(cy - 7), int(right), int(cy + 7)))
        return {pixel for pixel in region.getdata()}

    running = time_colours(1)
    assert any(all(abs(pixel[i] - marigold[i]) <= 10 for i in range(3)) for pixel in running), running
    done = time_colours(0)
    assert not any(all(abs(pixel[i] - marigold[i]) <= 10 for i in range(3)) for pixel in done), done


def test_the_steps_after_the_running_one_are_greyed_with_an_empty_mark() -> None:
    model = PillModel().plan(["one", "two", "three"])
    model.steps[0].state, model.steps[0].took = "done", 0.9
    model.steps[1].state = "running"
    image = render(model, THEME, at=100.0).convert("RGB")
    geo = panel_geometry(model, THEME)
    rows = geo["step_rows"]
    assert isinstance(rows, list)

    def brightest(index: int) -> int:
        cy = float(rows[index]["y"]) + THEME.step_h / 2
        region = image.crop((int(THEME.padding_x * 2 + 20), int(cy - 7), int(THEME.width - THEME.padding_x * 2), int(cy + 7)))
        return max(sum(pixel) for pixel in region.getdata())

    assert brightest(2) < brightest(0), "a step that has not run is as bright as one that finished"
    assert brightest(1) > brightest(2), "the running step is not distinguished"


def test_steps_past_the_short_list_are_counted_rather_than_dropped() -> None:
    many = PillModel().plan([f"step {index}" for index in range(7)])
    four = PillModel().plan([f"step {index}" for index in range(4)])
    geo = panel_geometry(many, THEME)
    assert geo["more_y"] is not None
    assert panel_geometry(four, THEME)["more_y"] is None
    assert THEME.height_for(many) == THEME.height_for(four) + THEME.step_h
    image = render(many, THEME, at=100.0)
    assert image.size[1] == THEME.height_for(many)


def test_a_task_with_a_queue_has_room_for_the_sentence_that_says_so() -> None:
    plan = PillModel().plan(["one", "two"], queue=["open the calendar"])
    bare = PillModel().plan(["one", "two"])
    assert THEME.height_for(plan) == THEME.height_for(bare) + THEME.queue_h
    assert panel_geometry(plan, THEME)["queue_y"] is not None


# --- the same panel at 125% ---------------------------------------------------


def test_the_panel_is_the_same_drawing_at_125_percent() -> None:
    """A 125% display gets the same rows, scaled, with nothing cut off."""
    theme = PillTheme().scaled(1.25)
    assert (theme.px_width, theme.px_height) == (525, 219)
    model = PillModel().heard("open chrome and search the timetable").set_mode("drive")
    image = render(model, theme, at=100.0)
    assert image.size[0] == 525
    # Every fixed string still fits the row it is drawn in, at 125%.
    assert text_width("Tell Drishti what to do", theme.type_scale["prompt"]) <= draw.voice_line_width(theme)
    assert text_width(MODE_NOTES["drive"], theme.type_scale["note"]) <= theme.width - theme.padding_x * 2
    for word in STATE_WORDS.values():
        assert text_width(word, theme.type_scale["state"]) <= theme.width / 2, word
    # And the rows are in the same order at the same proportions.
    geo = panel_geometry(model, theme)
    assert float(geo["voice_y"]) > float(geo["header_y"])
    assert float(geo["mode_y"]) > float(geo["voice_y"])
    assert image.size[1] == int(round(float(geo["height"]) * 1.25))


# --- nothing moves when nothing is happening ----------------------------------


def test_a_still_state_draws_the_same_frame_however_long_it_has_been_shown() -> None:
    for model in (PillModel(), PillModel().stopped("you stopped it"), PillModel().failed("the browser would not start")):
        first = render(model, THEME, at=0.0)
        later = render(model, THEME, at=9.0)
        assert first.tobytes() == later.tobytes(), f"{model.phase} moved while nothing was happening"
        assert model.mark_animates() is False, model.phase


def test_nothing_in_the_panel_moves_because_every_state_is_a_still_picture() -> None:
    """His seven drawings are still pictures, so no part of the panel animates.

    The header is his tile, the rows are his state marks, and neither has a phase
    to run. A frame drawn now and a frame drawn four seconds later are the same
    pixels, which is what lets the pill stop repainting a still state at all.
    """
    for model in (PillModel(), PillModel().say("I need a window first."), PillModel().heard("open Notepad")):
        first = render(model, THEME, at=0.0)
        later = render(model, THEME, at=4.0)
        assert first.tobytes() == later.tobytes(), f"{model.phase} moved while it is a still picture"


class _Recorder:
    """A window that counts paints instead of painting."""

    def __init__(self) -> None:
        self.paints = 0
        self.lock = threading.Lock()

    def show(self, image: object) -> None:
        with self.lock:
            self.paints += 1

    def count(self) -> int:
        with self.lock:
            return self.paints




def _wait_for_paints(recorder: object, more_than: int, timeout: float = 4.0) -> int:
    """Wait until the clock has painted past `more_than`, without assuming a fast host.

    The clock runs on its own thread, so how many frames a fixed sleep holds
    depends on how busy the machine is: under four parallel workers this assertion
    failed while the clock was working perfectly. Waiting for the paint keeps the
    test honest on a slow host, and a clock that never paints still fails, at the
    deadline rather than at a stopwatch.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        count = recorder.count()  # type: ignore[attr-defined]
        if count > more_than:
            return count
        time.sleep(0.01)
    return recorder.count()  # type: ignore[attr-defined]


def _settled(recorder: object, quiet: float = 0.25, timeout: float = 3.0) -> int:
    """The paint count once nothing has painted for `quiet` seconds."""
    deadline = time.monotonic() + timeout
    last = recorder.count()  # type: ignore[attr-defined]
    since = time.monotonic()
    while time.monotonic() < deadline:
        time.sleep(0.02)
        now = recorder.count()  # type: ignore[attr-defined]
        if now != last:
            last, since = now, time.monotonic()
        elif time.monotonic() - since >= quiet:
            return last
    return last


def test_the_clock_still_stops_on_the_resting_panel() -> None:
    """The panel is bigger, and it still paints nothing while it is waiting.

    His marks are still pictures, so a working state with no task in it is a still
    picture too: the clock has nothing to repaint and does not run. What does
    repaint is a task's own clock, and that is checked here as well so the two
    cannot collapse into each other.
    """
    from drishti.indicator import IndicatorState, PillIndicator

    pill = PillIndicator()
    pill._window = _Recorder()
    pill._theme = THEME
    pill.FRAME_SECONDS = 0.02
    pill.show(IndicatorState(state="idle"))
    resting = _settled(pill._window)
    time.sleep(0.25)
    print(f"a resting panel: {resting} paints, then {pill._window.count()} after a quarter second")
    assert pill._window.count() == resting, "the clock painted on a resting panel"

    pill.show(IndicatorState(state="thinking", detail="open Notepad"))
    working = _settled(pill._window)
    time.sleep(0.25)
    print(f"a working panel with no timer: {working} paints, then {pill._window.count()} after a quarter second")
    assert pill._window.count() == working, "the clock painted a working state that has no timer in it"

    pill.show(IndicatorState(state="acting", detail="open Notepad and type the notes"))
    acting = pill._window.count()
    ticking = _wait_for_paints(pill._window, acting + 2)
    print(f"a task's own timer: {acting} paints, {ticking} once it moved")
    assert ticking > acting + 2, "the clock did not paint a task's own timer"
    pill._stop_clock()


def test_a_stopped_run_offers_no_stop_and_a_frozen_clock() -> None:
    """Three things say the same thing about a refused step.

    A run that stopped was still drawing the red Stop control beside its own
    "Stopped:" title and counting its clock on past the moment it stopped. A
    stopped run cannot offer Stop, and its clock is the time it ran.
    """
    from drishti.pill.draw import panel_geometry as draw_panel_geometry
    from drishti.pill.draw import render
    from drishti.pill.theme import PillTheme

    theme = PillTheme()
    model = PillModel()
    model.plan(["open Notepad", "type the notes", "save the file"])
    model.title = "open Notepad, then type the release notes"
    model.phase = "plan"
    model.task_started = -8.0
    model.step_done(0)
    model.step_done(1, failed=True)
    model.steps[1].reason = "the focused element is unknown, so nothing was typed"
    model.stopped_at = -5.0

    assert model.state_word() == "Stopped"
    assert model.task_line() == "Stopped: open Notepad, then type the release notes"

    early = render(model, theme, at=0.0).convert("RGB")
    late = render(model, theme, at=600.0).convert("RGB")
    print(f"a stopped run: clock at t=0 and at t=600 are {'the same picture' if early.tobytes() == late.tobytes() else 'different pictures'}")
    assert early.tobytes() == late.tobytes(), "a stopped run's clock is still running"

    card = theme.stop_hover[:3]
    geometry = draw_panel_geometry(model, theme)
    box = geometry["card"]
    head = early.crop((int(box[0]), int(box[1]), int(box[2]), int(box[1] + theme.now_head_h + theme.now_card_pad)))
    stop_pixels = sum(1 for pixel in head.getdata() if max(abs(a - b) for a, b in zip(pixel, card)) <= 12)
    print(f"a stopped card draws {stop_pixels} pixels of the Stop control")
    assert stop_pixels == 0, "a stopped run still offers Stop"

    running = PillModel()
    running.plan(["open Notepad", "type the notes"])
    running.phase = "plan"
    live = render(running, theme, at=0.0).convert("RGB")
    live_box = draw_panel_geometry(running, theme)["card"]
    live_head = live.crop((int(live_box[0]), int(live_box[1]), int(live_box[2]), int(live_box[1] + theme.now_head_h + theme.now_card_pad)))
    live_pixels = sum(1 for pixel in live_head.getdata() if max(abs(a - b) for a, b in zip(pixel, card)) <= 12)
    print(f"a running card draws {live_pixels} pixels of the Stop control")
    assert live_pixels > 100, "a running run must still offer Stop"


def test_a_failed_rows_reason_is_drawn_whole() -> None:
    """The reason is the sentence that says why, so it wraps instead of being cut."""
    from drishti.pill.draw import panel_geometry, reason_lines
    from drishti.pill.theme import PillTheme

    theme = PillTheme()
    model = PillModel()
    model.plan(["open Notepad", "type the notes"])
    model.phase = "plan"
    model.step_done(0)
    model.step_done(1, failed=True)
    reason = "the focused element is unknown, so nothing was typed"
    model.steps[1].reason = reason

    lines = reason_lines(reason, theme)
    print(f"the reason wraps to {len(lines)} lines: {lines}")
    assert " ".join(lines) == reason, f"the reason lost words: {lines}"
    assert "…" not in "".join(lines), "the reason is still cut"

    geometry = panel_geometry(model, theme)
    row = geometry["step_rows"][1]
    assert row["h"] >= theme.step_h + theme.reason_line_h * len(lines), row


def test_a_run_with_no_name_says_one_true_thing() -> None:
    """The panel used to read "Stopped: Working": a state word prefixed onto a
    placeholder title, so the card said two things that contradict each other."""
    model = PillModel()
    model.plan(["open Notepad", "type the notes"])
    model.phase = "plan"
    model.steps[0].state = "failed"
    print(f"a nameless run that failed says {model.task_line()!r}")
    assert model.task_line() == "Stopped"

    model.title = "open Notepad, then type the release notes"
    print(f"a named run that failed says {model.task_line()!r}")
    assert model.task_line() == "Stopped: open Notepad, then type the release notes"

    model.steps[0].state = "done"
    assert model.task_line() == "open Notepad, then type the release notes"

    running = PillModel()
    running.plan(["open Notepad"])
    running.phase = "plan"
    assert running.task_line() == "Working"


def test_the_mode_the_panel_shows_is_the_mode_the_run_is_in() -> None:
    from drishti.indicator import PillIndicator

    pill = PillIndicator()
    pill.set_mode("background")
    assert pill._mode == "background"
    pill._window = _Recorder()
    pill._theme = THEME
    from drishti.indicator import IndicatorState

    pill.show(IndicatorState(state="idle"))
    assert pill._model.mode == "background", "the panel lost the run's mode on the next state"
    pill._stop_clock()


def test_the_panel_is_drawn_from_the_brand_palette_only() -> None:
    allowed = palette.palette_rgbs() | {palette.SHADOW}
    for name in (
        "row_fill",
        "row_border",
        "track_fill",
        "track_border",
        "active_fill",
        "active_text",
        "idle_text",
        "state_live",
        "state_quiet",
        "state_stopped",
        "state_error",
        "chip_border",
        "chip_text",
        "divider",
        "connector",
        "gear",
        "mic_ring",
    ):
        value = getattr(THEME, name)
        assert tuple(value[:3]) in allowed, f"{name} is {value[:3]}, which is not in the palette"


@pytest.mark.parametrize("scale", [1.0, 1.25])
def test_a_finished_task_shows_every_step_ticked_and_none_running(scale: float) -> None:
    """A panel that keeps saying it is working after the task ended is a lie."""
    feed = PillFeed()
    feed.plan_shown(["open Chrome", "type the search", "press Enter"])
    feed.command("open Chrome")
    feed.result(True)
    feed.finished(ok=True)
    assert not any(step.state == "running" for step in feed.model.steps)
    theme = PillTheme().scaled(scale)
    image = render(feed.model, theme, at=100.0)
    assert image.size[1] == int(round(theme.height_for(feed.model) * scale))


def test_a_plan_taller_than_the_maximum_folds_its_rows_instead_of_clipping() -> None:
    """The panel has a height it will not pass, and past it rows fold into "+N steps".

    The panel floats over someone's work. A plan with a long queue should cost
    fewer visible steps than cover the screen, and the rows it keeps have to stay
    whole: the card ends where the last row it draws ends, so the frame is the
    layout's height and nothing is cut through its text. Four failed rows with
    their reasons and a queue behind them is the case that crosses the maximum
    with the ordinary row count, so it is the case that has to fold.
    """
    plan = PillModel().heard("a long plan").plan(["a", "b", "c", "d"], queue=["one", "two"])
    for step in plan.steps:
        step.state = "failed"
        step.reason = "the page did not answer"

    geometry = panel_geometry(plan, THEME)
    frame = render(plan, THEME)

    assert frame.height == int(round(geometry["height"]))
    assert frame.height <= THEME.px_max_height, f"the panel grew to {frame.height}px past its {THEME.px_max_height}px maximum"
    assert len(geometry["step_rows"]) < len(plan.steps), "the rows should have folded below the ordinary row count"
    assert geometry["more_y"] is not None, "the folded rows are still counted in the +N steps line"
    assert 0 < geometry["more_y"] < geometry["height"], "the +N steps line is inside the panel"
    card = geometry["card"]
    assert card is not None
    assert card[3] + THEME.padding_y <= frame.height, "the card ends inside the frame"


def test_a_plan_with_a_queue_at_the_maximum_still_shows_its_whole_card() -> None:
    """The frame the window is sized to holds the whole card, top margin included."""
    plan = PillModel().heard("search the timetable").plan(["a", "b", "c", "d"], queue=["e"])
    geometry = panel_geometry(plan, THEME)
    frame = render(plan, THEME)
    assert frame.height == int(round(geometry["height"]))
    assert geometry["card"][3] + THEME.padding_y <= frame.height
    assert frame.height <= THEME.px_max_height


def test_a_failed_rows_reason_never_starts_over_its_own_mark() -> None:
    """The reason sits on its own line, right of the mark, clear of the row's text.

    It used to sit 8px under the row's letters, which put its ascenders over the
    row's text and the mark's lower edge: a real render showed "he page did not
    answer" with the first letter riding the mark. The reason is now a whole line
    below, and nothing of it is drawn left of the text column.
    """
    plan = PillModel().heard("go").plan(["open the page"])
    plan.steps[0].state = "failed"
    plan.steps[0].reason = "the page did not answer"
    geometry = panel_geometry(plan, THEME)
    row = geometry["step_rows"][0]
    assert row["reason_y"] >= row["y"] + THEME.step_h, "the reason is a whole line below the row's own text"

    plan.steps[0].reason = ""
    without = render(plan, FLAT)
    plan.steps[0].reason = "the page did not answer"
    with_reason = render(plan, FLAT)

    card_x0 = geometry["card"][0]
    text_x = card_x0 + THEME.padding_x + THEME.px_row_mark() + 8
    band = (0, int(row["reason_y"]) - 7, int(text_x), int(row["reason_y"]) + 7)
    assert list(with_reason.crop(band).getdata()) == list(without.crop(band).getdata()), (
        "nothing of the reason is drawn left of the text column"
    )


def test_the_more_line_counts_the_folded_rows_and_never_says_zero() -> None:
    """A card that drew every row it has shows no "+N steps" line, and never "+0 steps"."""
    four = PillModel().heard("go").plan(["a", "b", "c", "d"])
    geometry = panel_geometry(four, THEME)
    assert geometry["more_y"] is None
    assert draw.more_line(four, geometry["step_rows"]) is None

    five = PillModel().heard("go").plan(["a", "b", "c", "d", "e"])
    folded = panel_geometry(five, THEME)
    assert folded["more_y"] is not None
    line = draw.more_line(five, folded["step_rows"])
    count = len(five.steps) - len(folded["step_rows"])
    assert line == (f"+{count} step" if count == 1 else f"+{count} steps")
    assert line is not None and not line.startswith("+0 ")


def test_the_tasks_name_wraps_to_two_lines_and_shows_whole() -> None:
    """A name cut at 36 of 41 characters is not a name, so the name wraps.

    Two lines is the ceiling: the head grows to hold them and a third line is cut
    rather than grown, so a long instruction cannot push the panel past its height.
    """
    from drishti.pill.draw import head_height, title_lines, title_width
    from drishti.pill.theme import PillTheme

    instruction = "open Notepad, then type the release notes"
    long_instruction = "open Notepad, then type the release notes and save the file to the desktop before you close it"

    for scale in (1.0, 1.25):
        theme = dataclasses.replace(PillTheme().scaled(scale), background_image="")
        model = PillModel()
        model.plan(["open Notepad", "type the release notes"])
        model.title = instruction

        lines = title_lines(model, theme)
        joined = " ".join(lines)
        print(f"{scale}: column {title_width(model, theme):.1f}, {len(lines)} lines, head {head_height(model, theme)}: {lines}")
        assert len(lines) == 2, f"at {scale} a {len(instruction)}-character name took {len(lines)} lines"
        assert "\u2026" not in joined, f"at {scale} the name is still cut: {joined!r}"
        assert joined == instruction, f"at {scale} the wrap lost words: {joined!r}"

        long_lines = title_lines(dataclasses.replace(model, title=long_instruction), theme)
        print(f"{scale}: a {len(long_instruction)}-character name: {long_lines}")
        assert len(long_lines) == 2, "a long name grew a third line"
        assert long_lines[-1].endswith("\u2026"), "a name that cannot fit must be cut on its second line"

def test_a_step_arriving_mid_run_adds_one_row_and_moves_nothing_else() -> None:
    """A plan that grows grows by exactly one row, and nothing above it reflows.

    The engine can add a step while the run is going. The card's rows are laid out
    from the top, so the new row is the only thing that changes: the head, the
    rows above it and the card's own edges above the new row are pixel-identical
    between the frame before and the frame after. That is the property worth
    holding - the panel's outer edge moves down by one row because the window is
    placed by its top edge, and no amount of reserving changes that without
    leaving an empty band in every plan that never grows.
    """
    from drishti.pill.draw import panel_geometry, render
    from drishti.pill.theme import PillTheme

    theme = dataclasses.replace(PillTheme().scaled(2.0), background_image="")
    before = PillModel()
    before.plan(["open Notepad", "type the release notes"])
    before.title = "open Notepad, paste the release notes, save the file"
    before.steps[0].state = "done"
    before.steps[0].took = 1.4
    before.steps[1].state = "running"
    before.steps[1].started = 0.0

    after = dataclasses.replace(before)
    after.steps = list(before.steps) + [Step(text="save the file", state="pending")]

    geo_before = panel_geometry(before, theme)
    geo_after = panel_geometry(after, theme)
    grew = geo_after["height"] - geo_before["height"]
    print(f"rows {len(before.steps)} -> {len(after.steps)}, panel {geo_before['height']:.0f} -> {geo_after['height']:.0f} theme units, grew {grew:.0f}")
    assert grew == theme.step_h, f"a new row grew the panel by {grew}, not one row of {theme.step_h}"

    # Every row above the new one keeps its y, and the card's head does not move.
    assert geo_after["step_rows"][0]["y"] == geo_before["step_rows"][0]["y"]
    assert geo_after["step_rows"][1]["y"] == geo_before["step_rows"][1]["y"]
    assert geo_after["card"][1] == geo_before["card"][1], "the card's top edge moved"
    assert geo_after["head_h"] == geo_before["head_h"]

    # And the picture says the same thing: identical above the new row.
    before.steps[1].started = None
    after.steps[1].started = None
    frame_before = render(before, theme, at=1000.0)
    frame_after = render(after, theme, at=1000.0)
    cut = frame_before.height - int(theme.step_h * theme.scale)
    same = frame_before.crop((0, 0, frame_before.width, cut)) == frame_after.crop((0, 0, frame_after.width, cut))
    print(f"identical above the new row: {same}")
    assert same, "adding a step changed the picture above it"

    # And the growth is bounded: the fold caps the visible rows, so a plan that
    # arrives with many steps at once cannot grow the card by all of them.
    many = PillModel()
    many.plan([f"step {index}" for index in range(6)])
    many.title = "open Notepad, paste the release notes, save the file"
    geo_many = panel_geometry(many, theme)
    print(
        f"6 steps -> {len(geo_many['step_rows'])} rows drawn (cap {theme.max_steps}), "
        f"more line at {geo_many['more_y']}, panel {geo_many['height']:.0f} (ceiling {theme.max_height})"
    )
    assert len(geo_many["step_rows"]) <= theme.max_steps, "the fold let more rows through than the cap"
    assert geo_many["more_y"] is not None, "a folded plan says nothing about the rows it did not draw"
    assert geo_many["height"] <= theme.max_height, "a long plan pushed the panel past its ceiling"
    ceiling_growth = geo_many["height"] - geo_before["height"]
    print(f"the worst case grows the panel {ceiling_growth:.0f} theme units, {(ceiling_growth / theme.step_h):.0f} rows")
    assert ceiling_growth <= (theme.max_steps - len(before.steps)) * theme.step_h


def test_the_title_column_is_measured_in_the_font_it_is_drawn_in() -> None:
    """The name gets the column the card actually has, at every scale it is drawn at.

    The column is a theme-unit length and the font is a device-pixel size, so a
    scale above 125% measured a 26 px font against a 243 unit column and wrapped
    the name into a third of the card while the rest of the header sat empty. The
    panel is drawn at 2x for the preview and at 2x on a high-DPI display, which is
    exactly where the mistake showed, so the sweep starts at 2x.
    """
    from drishti.pill.draw import head_height, text_width, title_lines, title_width
    from drishti.pill.theme import PillTheme

    instruction = "open Notepad, paste the release notes, save the file"

    for scale in (1.0, 1.25, 2.0, 2.666, 3.466):
        theme = dataclasses.replace(PillTheme().scaled(scale), background_image="")
        model = PillModel()
        model.plan(["open Notepad", "type the release notes", "save the file"])
        model.title = instruction

        lines = title_lines(model, theme)
        column = title_width(model, theme) * theme.scale
        widest = max(text_width(line, theme.size("title"), True) for line in lines)
        print(
            f"{scale}: column {column / theme.scale:.1f} css, {len(lines)} lines, "
            f"widest {widest / theme.scale:.1f} css, head {head_height(model, theme):.0f}: {lines}"
        )
        assert " ".join(lines) == instruction, f"at {scale} the name was cut: {lines!r}"
        assert len(lines) == 2, f"at {scale} a 52-character name took {len(lines)} lines"
        assert widest <= column, f"at {scale} a line is {widest:.1f} wide in a {column:.1f} column"

    # The resting panel draws no title, so it cannot move.
    resting = PillModel()
    print(f"resting {PillTheme().height_for(resting)}, one line {PillTheme().now_head_h}, two lines {PillTheme().now_head_h + PillTheme().title_line_h}")
    assert PillTheme().height_for(resting) == PillTheme().height

    one = PillModel()
    one.plan(["open Notepad"])
    one.title = "open Notepad"
    two = PillModel()
    two.plan(["open Notepad"])
    two.title = instruction
    base = PillTheme()
    one_h = panel_geometry(one, base)["head_h"]
    two_h = panel_geometry(two, base)["head_h"]
    # The head already holds one line, so the second one costs only what it adds:
    # two lines need 36 where the head is 30, which is six pixels and not eighteen.
    growth = two_h - one_h
    print(f"head: one line {one_h}, two lines {two_h}, growth {growth}")
    assert two_h == max(base.now_head_h, base.title_lines_max * base.title_line_h)
    assert growth == base.title_lines_max * base.title_line_h - base.now_head_h
    assert 0 < growth < base.title_line_h, "the head grew by more than the second line needs"


def test_an_unverified_row_keeps_its_mark_and_says_the_word() -> None:
    """A third answer, drawn as itself: the mark for what the line did, the word where the time goes."""
    from drishti.pill.draw import render

    theme = FLAT

    def model(unverified: bool) -> PillModel:
        plan = PillModel()
        plan.plan(["open Notepad", "type the release notes", "save the file"])
        plan.title = "open Notepad, then type the release notes"
        plan.steps[0].state, plan.steps[0].took = "done", 0.4
        plan.steps[1].state, plan.steps[1].took = "done", 1.4
        plan.steps[1].unverified = unverified
        return plan

    plain, marked = model(False), model(True)
    assert step_time(plain.steps[1], 0.0) == "1.4 s"
    assert step_time(marked.steps[1], 0.0) == "unverified", "the word must take the time's place"
    # The mark for what the line did: it ran, so it is the done drawing, and the row
    # is not red - this is not a failure.
    assert marked.steps[1].state == "done"
    assert step_time(marked.steps[1], 0.0) != step_time(marked.steps[0], 0.0)

    done_pixels = render(plain, theme, at=0.0).convert("RGB")
    word_pixels = render(marked, theme, at=0.0).convert("RGB")
    print(f"done and unverified differ in {sum(1 for a, b in zip(done_pixels.tobytes(), word_pixels.tobytes()) if a != b)} bytes")
    assert done_pixels.tobytes() != word_pixels.tobytes(), "unverified draws the same picture as done"

    geometry = draw.panel_geometry(marked, theme)
    row = geometry["step_rows"][1]
    card = geometry["card"]
    cy = int((row["y"] + theme.step_h / 2) * theme.scale)
    def time_column(picture: Image.Image) -> tuple[Image.Image, int, int]:
        """The time column of that row, and how wide its ink actually runs."""
        band = picture.crop((int(card[2]) - 110, cy - 8, int(card[2]) - 2, cy + 8))
        back = theme.background[:3]
        spans = [
            x
            for x in range(band.width)
            for y in range(band.height)
            if max(abs(a - b) for a, b in zip(band.getpixel((x, y)), back)) > 40
        ]
        return band, min(spans) if spans else 0, max(spans) if spans else 0

    word_band, word_left, word_right = time_column(word_pixels)
    done_band, done_left, done_right = time_column(done_pixels)
    word_width = word_right - word_left
    done_width = done_right - done_left
    kumkum = palette.rgb(palette.KUMKUM)
    reds = [pixel for pixel in word_band.getdata() if max(abs(a - b) for a, b in zip(pixel, kumkum)) <= 40]
    print(f"the time column's ink runs {done_width}px for '1.4 s' and {word_width}px for the word; {len(reds)} error-red pixels")
    # The property, not a width: the word is painted in the time column and runs
    # wider than the time it replaced, on whatever font this platform draws with.
    assert word_width > done_width, "the word is not painted across the time column"
    assert done_width < 40, "a measured time no longer fits where it used to"
    assert len(reds) == 0, "unverified is painted in the failure colour, and it is not a failure"
