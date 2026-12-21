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


def test_a_microphone_that_will_not_open_says_which_one_and_offers_typing() -> None:
    setup = SetupServer.__new__(SetupServer)
    answer = setup.hear(seconds=0.5, device=None)
    assert answer["heard"] is False
    assert answer["peak"] == 0.0
    assert "did not open" in answer["why"] or "no microphone" in answer["why"].lower(), answer["why"]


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
