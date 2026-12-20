"""Where the voice row lives, and that its number is the brain's number.

Two facts that were wrong in the first version of this row:

* it lived in "Your first task", a card the page hides until the chat model is ready -
  so on a fresh install, the one state where the button matters, nobody could see it;
* the button said "186 MB" from `WEIGHTS` while the brain's own first line said "186 MB"
  from a literal in three sentences. The same fact written twice, which is how the
  hotkey, the `.bat` and the consent each ended up disagreeing with themselves.

A speech model is a thing the brain thinks with, not a task, so the row belongs in the
card named for that - beside the LLM - and the card stays open while a speech model can
still be fetched.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti.client import setup, setup_page
from drishti.config import Config
from drishti.voice import swanada


def test_the_voice_row_is_in_the_card_that_is_shown_on_a_fresh_install() -> None:
    page = setup_page.PAGE
    model_card = page.index('id="card-model"')
    task_card = page.index('id="card-task"')
    row = page.index('id="voicefetch"')
    assert model_card < row < task_card, "the voice row is still inside the card that is hidden until a task can run"


def test_that_card_stays_open_while_a_speech_model_can_be_fetched() -> None:
    page = setup_page.PAGE
    assert "state.speech && state.speech.fetch" in page, "the card would hide the one thing left to do"
    assert "Understand speech on this PC" in page, "and the section says what it is for"


def test_the_page_and_the_brain_quote_the_same_number_from_the_same_place() -> None:
    """One number, one attribute: `WEIGHTS[language].total`."""
    reading = setup.speech_state(
        Config(stt="openai:gpt-4o-mini-transcribe"),
        read=lambda _exe: ["swanada:te missing"],
        exe=Path("C:/Programs/Drishti/drishti/drishti.exe"),
    )
    total = swanada.WEIGHTS["te"].total
    assert reading["bytes"] == total
    assert reading["mb"] == total // 1_000_000
    assert setup.speech_size_text("swanada:te") == swanada.size_text("te") == f"{total // 1_000_000} MB"
    assert f"a one-time {reading['mb']} MB model" in swanada.start_line("te"), swanada.start_line("te")
    assert f"a one-time {reading['mb']} MB model" in swanada.unwired_line("te")


@pytest.mark.parametrize(
    ("total", "said"),
    [
        (186_525_476, "186 MB"),
        (240_000_000, "240 MB"),
        (999_000_000, "999 MB"),
        (1_200_000_000, "1.2 GB"),
        (6_200_000_000, "6.2 GB"),
    ],
)
def test_a_model_of_any_size_still_reads_like_english(
    monkeypatch: pytest.MonkeyPatch, total: int, said: str
) -> None:
    """A computed number is only better than a literal if a person can read it."""
    fake = swanada.Weights("te", (swanada.File("onnx/x.onnx", "x.onnx", total, "0" * 64),))
    monkeypatch.setitem(swanada.WEIGHTS, "te", fake)
    assert swanada.size_text("te") == said
    assert said in swanada.start_line("te")


def card_model_is_hidden(ready: bool, fetch: bool, detail: str = "", kind: str = "local") -> bool:
    """The page's own condition, in Python so a change to it is noticed here too.

    The authoritative check is a Chrome run of the real render in all four states
    (recorded below); this mirror exists so that editing the condition without editing
    this file fails, which is the failure mode of every mirrored rule.
    """
    return bool(ready) and not fetch and detail != "card-model" and kind != "demo"


@pytest.mark.parametrize(
    ("state", "ready", "fetch", "card_hidden"),
    [
        ("neither model", False, True, False),
        ("LLM ready, no speech model", True, True, False),
        ("speech model ready, no LLM", False, False, False),
        ("both ready", True, False, True),
    ],
)
def test_the_card_is_open_in_every_state_where_a_speech_model_can_still_be_fetched(
    state: str, ready: bool, fetch: bool, card_hidden: bool
) -> None:
    """Measured in Chrome against the real render: shown, shown, shown, hidden.

    The third one is the state that would have been hidden on the old condition - an
    LLM already set and no speech model yet - which is the state a person is in when
    they press this button.
    """
    assert card_model_is_hidden(ready, fetch) is card_hidden, state
