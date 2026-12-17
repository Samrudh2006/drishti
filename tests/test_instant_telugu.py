"""His commands, in the words he says them.

Drishti is Telugu-first and he speaks Tenglish: the verb lands at the end of the
sentence ("kindha scroll chey"), and half the words in front of it are English. Every
case below is one phrase as it would be spoken, and what the instant lane made of it -
the reported kind, distance, keys or text, and the English phrase it rewrote the
sentence to - so a match is never assumed from the shape of the sentence.

The numbers are the English grammar's numbers: there is no second matcher with its own
notch or page, and a phrase the lane cannot rewrite whole goes to the planner exactly
as an unknown English one does. The last two sections hold the two ways this can go
wrong instead of merely not working: a refusal that acts ("scroll chey vaddu"), and a
task that reads like a command ("anna ki reply type chey").
"""

from __future__ import annotations

import pytest

from drishti import instant

NOTCH = instant.NOTCH_PX


def reported(intent: object) -> tuple[str, str, str]:
    """What the lane says it matched, which is what the run log carries."""
    return (intent.kind, intent.phrase, intent.language)  # type: ignore[attr-defined]


# ------------------------------------------------------------------ what it scrolls


@pytest.mark.parametrize(
    ("said", "dy"),
    [
        ("kindha scroll chey", 3 * NOTCH),
        ("kinda scroll chey", 3 * NOTCH),
        ("scroll kindha chey", 3 * NOTCH),
        ("scroll down chey", 3 * NOTCH),
        ("kindha scroll cheyyandi", 3 * NOTCH),
        ("paina scroll chey", -3 * NOTCH),
        ("scroll up chey", -3 * NOTCH),
        ("konchem kindha scroll chey", NOTCH),
        ("kindha konchem scroll chey", NOTCH),
        ("chala kindha scroll chey", 8 * NOTCH),
        ("aidu scroll chey", 5 * NOTCH),
        ("scroll chey", 3 * NOTCH),
        ("కింద స్క్రోల్ చేయి", 3 * NOTCH),
        ("పైకి స్క్రోల్ చేయండి", -3 * NOTCH),
    ],
)
def test_a_telugu_scroll_goes_where_it_was_told(said: str, dy: int) -> None:
    got = instant.match(said)
    assert got is not None, said
    assert (got.kind, got.dy) == ("scroll", dy), said


@pytest.mark.parametrize(
    ("said", "pages"),
    [
        ("rendu page kindha scroll chey", 2.0),
        ("oka page paina scroll chey", -1.0),
        ("moodu page paina scroll chey", -3.0),
        ("ఒక పేజీ కింద స్క్రోల్ చేయి", 1.0),
    ],
)
def test_a_telugu_page_scroll_is_pages_of_the_frame(said: str, pages: float) -> None:
    got = instant.match(said)
    assert got is not None, said
    assert (got.kind, got.pages) == ("scroll", pages), said


def test_a_telugu_scroll_is_measured_by_the_english_grammars_numbers() -> None:
    got = instant.match("kindha scroll chey")
    assert instant.plan(got, 1000, 800, pointer=(10, 20)) == [f"scroll 10 20 0 {3 * NOTCH}"]


def test_the_match_says_what_it_heard_and_what_it_rewrote_it_to() -> None:
    tenglish = instant.match("kindha scroll chey")
    assert reported(tenglish) == ("scroll", "scroll down", "tenglish")
    script = instant.match("కింద స్క్రోల్ చేయి")
    assert reported(script) == ("scroll", "scroll down", "te")


def test_two_directions_at_once_are_not_a_scroll() -> None:
    assert instant.match("kindha paina scroll chey") is None


# -------------------------------------------------------------------- what it clicks


@pytest.mark.parametrize(
    ("said", "count", "button"),
    [
        ("click chey", 1, "left"),
        ("ikkada click chey", 1, "left"),
        ("double click chey", 2, "left"),
        ("right click chey", 1, "right"),
        ("క్లిక్ చేయి", 1, "left"),
    ],
)
def test_a_telugu_click_is_the_click_english_says(said: str, count: int, button: str) -> None:
    got = instant.match(said)
    assert got is not None, said
    assert (got.kind, got.count, got.button) == ("click", count, button), said


def test_a_telugu_click_needs_a_pointer_like_any_other_click() -> None:
    got = instant.match("click chey")
    with pytest.raises(instant.InstantError, match="Point at what to click"):
        instant.plan(got, 800, 600)
    assert instant.plan(got, 800, 600, (10, 20)) == ["click 10 20"]


# ---------------------------------------------------------------------- what it opens


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("Chrome ni open chey", "Chrome"),
        ("chrome open chey", "chrome"),
        ("notepad open chey", "notepad"),
        ("open notepad chey", "notepad"),
    ],
)
def test_a_telugu_open_opens_the_name_as_it_was_said(said: str, name: str) -> None:
    got = instant.match(said)
    assert got is not None, said
    assert (got.kind, got.text) == ("open", name), said


def test_an_address_said_before_the_verb_is_a_link() -> None:
    got = instant.match("example.com open chey")
    assert got is not None
    assert (got.kind, got.text) == ("open", "https://example.com")


def test_a_script_app_name_is_left_to_the_planner() -> None:
    """App names are Latin on the machine, so a script name is the recogniser's
    transliteration of one: an open on it could only fail, and the planner can ask."""
    assert instant.match("నోట్ప్యాడ్ ఓపెన్ చేయి") is None


@pytest.mark.parametrize("said", ["anna ki open chey", "open chey", "settings lo open chey"])
def test_an_open_that_names_nothing_is_left_to_the_planner(said: str) -> None:
    assert instant.match(said) is None


# ---------------------------------------------------------------------- what it types


def test_the_text_before_the_verb_is_what_is_typed() -> None:
    got = instant.match("hello type chey")
    assert got is not None
    assert (got.kind, got.text) == ("type", "hello")
    assert instant.plan(got, 100, 100) == ['type "hello"']


def test_quoted_text_is_typed_as_written() -> None:
    got = instant.match('"hello there" type chey')
    assert got is not None and got.text == "hello there"


def test_the_telugu_verb_is_never_the_text() -> None:
    """A bare "type chey" has nothing to type: the English lane read "chey" as the text."""
    assert instant.match("type chey") is None


def test_text_that_reads_like_a_task_is_left_to_the_planner() -> None:
    assert instant.match("anna ki reply type chey") is None


# ------------------------------------------------------------- what it switches and presses


@pytest.mark.parametrize(
    ("said", "keys"),
    [
        ("tab marchu", ("control", "tab")),
        ("next tab ki vellu", ("control", "tab")),
        ("venuka tab ki vellu", ("control", "shift", "tab")),
        ("previous tab ki vellu", ("control", "shift", "tab")),
        ("kotha tab chey", ("control", "t")),
        ("kotha tab open chey", ("control", "t")),
    ],
)
def test_a_telugu_tab_command_is_the_tab_key(said: str, keys: tuple[str, ...]) -> None:
    got = instant.match(said, platform="linux", app="Google Chrome")
    assert got is not None, said
    assert (got.kind, got.keys) == ("press", keys), said


@pytest.mark.parametrize(
    ("said", "keys"),
    [
        ("refresh chey", ("control", "r")),
        ("reload chey", ("control", "r")),
        ("venakki vellu", ("alt", "left")),
        ("mundhuki vellu", ("alt", "right")),
        ("zoom in chey", ("control", "=")),
        ("zoom out chey", ("control", "-")),
        ("undo chey", ("control", "z")),
    ],
)
def test_a_telugu_shortcut_is_the_browser_shortcut(said: str, keys: tuple[str, ...]) -> None:
    got = instant.match(said, app="Google Chrome", platform="linux")
    assert got is not None, said
    assert (got.kind, got.keys) == ("press", keys), said


def test_the_same_shortcut_on_a_mac_is_the_macs_chord() -> None:
    got = instant.match("refresh chey", app="Safari", platform="macos")
    assert got is not None and got.keys == ("cmd", "r")


def test_a_telugu_browser_shortcut_still_needs_a_browser() -> None:
    assert instant.match("refresh chey", platform="linux") is None
    assert instant.match("venakki vellu", platform="linux") is None


def test_undo_in_telugu_needs_no_browser() -> None:
    got = instant.match("undo chey", app="Notes", platform="linux")
    assert got is not None and got.keys == ("control", "z")


@pytest.mark.parametrize(
    ("said", "keys"),
    [
        ("enter kottu", ("return",)),
        ("escape chey", ("escape",)),
        ("ctrl c press chey", ("control", "c")),
        ("f5 chey", ("f5",)),
    ],
)
def test_keys_said_before_the_verb_are_pressed(said: str, keys: tuple[str, ...]) -> None:
    got = instant.match(said)
    assert got is not None, said
    assert (got.kind, got.keys) == ("press", keys), said


# -------------------------------------------------------------------- what it repeats


def test_malli_scroll_chey_repeats_the_scroll_that_just_ran() -> None:
    got = instant.match("malli scroll chey", last_scroll=(100.0, 0, 360), now=105.0)
    assert got is not None
    assert (got.kind, got.dy) == ("repeat", 360)
    assert instant.match("malli scroll chey") is None, "nothing scrolled: the planner gets it"


def test_inka_konchem_is_half_the_scroll_that_just_ran() -> None:
    got = instant.match("inka konchem scroll chey", last_scroll=(100.0, 0, 400), now=101.0)
    assert got is not None
    assert (got.kind, got.scale) == ("repeat", 0.5)


# ------------------------------------------------------------------- what it refuses


@pytest.mark.parametrize(
    "said",
    [
        "kindha scroll chey vaddu",
        "scroll chey vaddhu",
        "kindha scroll cheyyaku",
        "chrome open chey vaddu",
        "hello type chey vaddu",
        "కింద స్క్రోల్ చేయకండి",
        "కింద స్క్రోల్ చేయవద్దు",
    ],
)
def test_a_refusal_never_runs(said: str) -> None:
    assert instant.match(said) is None, said


def test_the_refusal_words_are_the_ones_the_voice_gate_uses() -> None:
    """One list, in `intent.py`, so the lane that acts without asking the gate first
    refuses on the same words the gate refuses on."""
    from drishti.intent import refusal_word

    assert refusal_word("scroll chey vaddu") == "vaddu"
    assert refusal_word("కింద స్క్రోల్ చేయకండి") == "చేయకండి"
    assert refusal_word("kindha scroll chey") == ""


# ------------------------------------------------------------------ the honest fallback


@pytest.mark.parametrize(
    "said",
    [
        "aa page lo unna text chudu",
        "rendu windows compare chey",
        "anna ki mail pampu",
        "screen lo em undho cheppu",
        "motham page chusi cheppu",
    ],
)
def test_a_telugu_sentence_that_is_not_a_command_goes_to_the_planner(said: str) -> None:
    assert instant.match(said) is None, said


def test_english_commands_are_unchanged_and_say_they_are_english() -> None:
    got = instant.match("scroll down")
    assert reported(got) == ("scroll", "scroll down", "en")
    assert instant.match("reload", app="Google Chrome") is not None
