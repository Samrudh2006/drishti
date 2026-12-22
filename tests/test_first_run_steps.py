"""The first run is a walk with five steps, and each step is a reading.

Measured on 20 December 2026: a person who installed Drishti got one page with eleven
cards on it and no order. The first task, the model, the hotkey and the phone were all
present and none of them said "start here". A competitor's first install is five screens
in a fixed order, and that is the whole difference - not the features.

So the page gains a rail of five steps and three screens it did not have: welcome, a
microphone check, and a closing screen that says what stays on this machine. The two
steps that already existed - the first task and the model - are steps now rather than
cards competing for the same glance.
"""

from __future__ import annotations

import re

import pytest

from drishti.client.setup import SetupServer
from drishti.client.setup_page import PAGE


def test_the_page_has_six_named_steps_and_the_gate_follows_the_first_task() -> None:
    steps = re.findall(r'<button class="step[^"]*" data-step="(\d)"><span class="n">\d</span><span>([^<]+)</span>', PAGE)
    assert [n for n, _ in steps] == ["0", "1", "2", "3", "4", "5"]
    assert [name for _, name in steps] == ["Welcome", "Microphone", "Try it", "The gate", "Its brain", "Ready"]


def test_the_walk_uses_the_cards_that_already_exist() -> None:
    """A step points at a card; it does not grow a second copy of one."""
    body = re.search(r"const STEP_CARDS = \[(.*?)\];", PAGE, re.S)
    assert body is not None
    assert body.group(1).count("[") == 6, "one list per step"
    for card in ("card-welcome", "card-mic", "firstaction", "card-task", "card-gate", "card-model", "card-ready"):
        assert PAGE.count('id="%s"' % card) == 1, card
        assert card in body.group(1)


def test_the_welcome_screen_says_what_it_does_and_what_it_never_does() -> None:
    start = PAGE.index('id="card-welcome"')
    card = PAGE[start : PAGE.index("</div>", PAGE.index("</ul>", start))]
    assert "looks at your screen, then does it" in card
    assert "asks you first" in card, "the confirmation gate is the trust signal and it belongs here"
    assert "Ctrl + Alt + Space" in card


def test_a_machine_with_no_microphone_is_told_so_and_typing_stays_open(monkeypatch) -> None:
    setup = SetupServer.__new__(SetupServer)
    monkeypatch.setitem(__import__("sys").modules, "sounddevice", None)
    answer = setup.mic_devices()
    assert answer["available"] is False
    assert answer["devices"] == []
    assert "typed" in answer["why"], answer["why"]


def test_a_microphone_that_will_not_open_says_which_one_and_offers_typing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sentence is about the device, not about the silence.

    This used to call `hear()` and expect the microphone not to open. That was true on a
    Linux box with no audio device and false on a macOS runner, where PortAudio opens
    something and hears nothing - so the same code passed on one host and failed on the
    other for a reason that had nothing to do with it. The device that will not open is
    the case the sentence exists for, and it is now the case the test drives.
    """
    import drishti.voice.mic as mic

    class Refuses:
        def __init__(self, *_a: object, **_k: object) -> None:
            raise OSError("PortAudio: no default input device")

    monkeypatch.setattr(mic, "SoundDeviceSource", Refuses)
    setup = SetupServer.__new__(SetupServer)
    answer = setup.hear(seconds=0.5, device=None)
    assert answer["heard"] is False
    assert answer["peak"] == 0.0
    assert "did not open" in answer["why"], answer["why"]
    assert "type instead" in answer["why"], answer["why"]


def test_the_microphone_screen_offers_a_skip_that_names_the_cost() -> None:
    start = PAGE.index('id="card-mic"')
    card = PAGE[start : PAGE.index('<div class="card hidden" id="card-ready">', start)]
    assert "typing does not" in card, "a skip that does not say what it costs is not a skip"
    assert 'id="micdev"' in card, "the person picks the device, not us"


def test_the_ready_screen_shows_the_numbers_the_download_decides_on() -> None:
    """Memory, free disk and the model size, or a sentence saying they could not be read.

    A "ready" row without a size is decoration: the person is deciding whether to spend
    the disk and the afternoon, and these three numbers are that decision.
    """
    start = PAGE.index('id="card-ready"')
    card = PAGE[start : PAGE.index('<div class="wizard">', start)]
    assert 'id="readynumbers"' in card
    assert "Free disk" in PAGE and "The model" in PAGE and "Memory" in PAGE


def test_the_gate_screen_says_what_it_covers_and_that_no_answer_is_not_a_yes() -> None:
    start = PAGE.index('id="card-gate"')
    card = PAGE[start : PAGE.index('id="card-ready"', start)]
    assert "cannot be undone" in card
    assert "No answer is not a yes" in card


def test_the_page_wears_the_palette_the_pill_already_draws() -> None:
    """One palette, one source: the setup page had a mint accent that existed nowhere else.

    A second theme starts with one hand-picked colour. Every colour here comes from
    `drishti.brand`, and the washes are that palette's own cream and marigold at an alpha.
    """
    from drishti import brand

    assert brand.MARIGOLD in PAGE and brand.CREAM in PAGE and brand.INK in PAGE
    assert "#5ee0c8" not in PAGE.lower(), "the mint accent is back"
    assert "--accent:%s" % brand.MARIGOLD in PAGE


def test_the_mark_is_his_eye_and_one_state_is_shown_not_seven() -> None:
    assert 'data-asset="drishti-tile.png"' in PAGE, "the header mark is not his eye"
    assert 'img.src = BASE + "/assets/"' in PAGE, "a relative asset path drops the page's token"
    assert '<div class="eye"></div>' not in PAGE, "a drawn dot is not his mark"
    # One mark, the one that applies now, not a legend of seven: Ready and Heard you are
    # the same mark at a usable size, and a legend is the only place they sit side by side.
    assert 'data-asset="state-hold.png"' in PAGE
    for other in ("state-listen.png", "state-plan.png", "state-confirm.png", "state-say.png",
                  "state-stopped.png", "state-error.png"):
        assert other not in PAGE, other
    # The words are the pill's own, and the rest are named in the line under the mark.
    assert '<div class="word">READY</div>' in PAGE
    assert 'alt="Ready"' in PAGE
    for word in ("Listening", "Working", "Heard you", "Your turn", "Stopped", "Error"):
        assert word in PAGE, word


def test_the_first_sentence_is_said_once() -> None:
    """Step 1 and step 3 both opened with the same line, so neither was the first one."""
    assert PAGE.count("Say what you want done") == 1, "the opening line is said on more than one screen"
    assert "It looks at the screen, then does it." in PAGE


def test_the_welcome_screen_shows_the_pill_at_rest_from_the_pills_own_drawing() -> None:
    """The preview is the widget's own renderer, not a picture of one.

    The pill's window cannot be started from the page, so the body is the page's - but
    the eye comes from `/pill/idle`, which calls `eye.draw` with the resting pose.
    """
    assert 'id="pillidle"' in PAGE
    assert 'pill.src = BASE + "/pill/idle"' in PAGE, "the preview is not wired to the renderer"


def test_a_download_never_blocks_the_walk_and_never_claims_to_be_done() -> None:
    assert 'id="pullicontinue"' in PAGE, "nothing tells the person the download runs on"
    assert "still downloading" in PAGE
    assert 'id="downloadline"' in PAGE


def test_the_wallpaper_is_his_ink_his_glow_and_his_own_mark() -> None:
    """Nothing generated: no photograph, no gradient blob, no new colour.

    The ground stays his ink, the glow is his marigold at an alpha, and the mark is the
    pill's own rendering of his eye. The mark has to be legible as an eye, so it is not
    clipped and it is not a blend that dissolves the dark half of the drawing.
    """
    from drishti import brand

    assert 'body.wall::before' in PAGE
    assert "radial-gradient" in PAGE and "233,161,59" in PAGE, "the glow is not his marigold"
    assert brand.rgb(brand.MARIGOLD) == (233, 161, 59)
    assert 'id="wallmark"' in PAGE
    assert 'wall.src = BASE + "/pill/idle"' in PAGE, "the mark is not the pill's own drawing"
    assert "url(" not in PAGE, "an image file slipped into the CSS - the wallpaper is his art only"
    # The wallpaper belongs to the first and the last card, and it is off while the brain
    # will not start: a panel that stays up to say nothing is running must not put his
    # marigold glow behind a card that reports a failure. The steps are still the whole
    # condition for the wallpaper, and `brainDown` only withholds it.
    assert (
        'document.body.classList.toggle("wall", !brainDown && (step === 0 || step === STEP_CARDS.length - 1))' in PAGE
    ), "the wallpaper is not held to the first and last card, or is not withheld while the brain is down"
