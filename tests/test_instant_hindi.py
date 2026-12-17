"""Hindi commands, in the words a person says them.

Hindi is verb-final like Telugu and carries the command on the verb - kholo, dabao,
badlo, jao, dhoondo - so it goes through the same rewrite step as the Telugu table and
lands on the same English phrases. One test per phrase, in Devanagari and in the Latin
letters a recogniser hands back, asserting what the lane reports it matched: the kind,
the distance or the keys, the English phrase it rewrote the sentence to and the language
it was said in.

The last two sections hold the two ways this can go wrong rather than merely not work: a
refusal that acts ("neeche scroll mat karo"), and a sentence in a language that is not one
of his four, which must go to the planner instead of being guessed at.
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
        ("neeche scroll karo", 3 * NOTCH),
        ("niche scroll karo", 3 * NOTCH),
        ("scroll neeche karo", 3 * NOTCH),
        ("neeche scroll kijiye", 3 * NOTCH),
        ("upar scroll karo", -3 * NOTCH),
        ("thoda neeche scroll karo", NOTCH),
        ("neeche thoda scroll karo", NOTCH),
        ("bahut neeche scroll karo", 8 * NOTCH),
        ("teen scroll karo", 3 * NOTCH),
        ("scroll karo", 3 * NOTCH),
        ("नीचे स्क्रॉल करो", 3 * NOTCH),
        ("ऊपर स्क्रॉल करो", -3 * NOTCH),
        ("नीचे स्क्रॉल कीजिए", 3 * NOTCH),
    ],
)
def test_a_hindi_scroll_goes_where_it_was_told(said: str, dy: int) -> None:
    got = instant.match(said)
    assert got is not None, said
    assert (got.kind, got.dy) == ("scroll", dy), said


@pytest.mark.parametrize(
    ("said", "pages"),
    [
        ("do page neeche scroll karo", 2.0),
        ("ek page upar scroll karo", -1.0),
        ("तीन पेज नीचे स्क्रॉल करो", 3.0),
    ],
)
def test_a_hindi_page_scroll_is_pages_of_the_frame(said: str, pages: float) -> None:
    got = instant.match(said)
    assert got is not None, said
    assert (got.kind, got.pages) == ("scroll", pages), said


def test_a_hindi_scroll_is_measured_by_the_english_grammars_numbers() -> None:
    got = instant.match("neeche scroll karo")
    assert instant.plan(got, 1000, 800, pointer=(10, 20)) == [f"scroll 10 20 0 {3 * NOTCH}"]


def test_the_match_says_what_it_heard_and_what_it_rewrote_it_to() -> None:
    latin = instant.match("neeche scroll karo")
    assert reported(latin) == ("scroll", "scroll down", "hi")
    script = instant.match("नीचे स्क्रॉल करो")
    assert reported(script) == ("scroll", "scroll down", "hi")


def test_two_directions_at_once_are_not_a_scroll() -> None:
    assert instant.match("neeche upar scroll karo") is None


# -------------------------------------------------------------------- what it clicks


@pytest.mark.parametrize(
    ("said", "count", "button"),
    [
        ("click karo", 1, "left"),
        ("yahan click karo", 1, "left"),
        ("double click karo", 2, "left"),
        ("right click karo", 1, "right"),
        ("क्लिक करो", 1, "left"),
    ],
)
def test_a_hindi_click_is_the_click_english_says(said: str, count: int, button: str) -> None:
    got = instant.match(said)
    assert got is not None, said
    assert (got.kind, got.count, got.button) == ("click", count, button), said


def test_a_hindi_click_needs_a_pointer_like_any_other_click() -> None:
    got = instant.match("click karo")
    with pytest.raises(instant.InstantError, match="Point at what to click"):
        instant.plan(got, 800, 600)
    assert instant.plan(got, 800, 600, (10, 20)) == ["click 10 20"]


# ---------------------------------------------------------------------- what it opens


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("chrome kholo", "chrome"),
        ("chrome ko kholo", "chrome"),
        ("notepad kholiye", "notepad"),
        ("Chrome khol", "Chrome"),
    ],
)
def test_a_hindi_open_opens_the_name_as_it_was_said(said: str, name: str) -> None:
    got = instant.match(said)
    assert got is not None, said
    assert (got.kind, got.text) == ("open", name), said


def test_an_address_said_before_the_verb_is_a_link() -> None:
    got = instant.match("example.com kholo")
    assert got is not None
    assert (got.kind, got.text) == ("open", "https://example.com")


def test_a_script_app_name_is_left_to_the_planner() -> None:
    """App names are Latin on the machine, so a script name is the recogniser's
    transliteration of one: an open on it could only fail, and the planner can ask."""
    assert instant.match("क्रोम खोलो") is None


@pytest.mark.parametrize("said", ["anna ke liye kholo", "kholo", "settings mein kholo"])
def test_an_open_that_names_nothing_is_left_to_the_planner(said: str) -> None:
    assert instant.match(said) is None


# ---------------------------------------------------------------------- what it types


def test_the_text_before_the_verb_is_what_is_typed() -> None:
    got = instant.match("hello type karo")
    assert got is not None
    assert (got.kind, got.text) == ("type", "hello")
    assert instant.plan(got, 100, 100) == ['type "hello"']


def test_quoted_text_is_typed_as_written() -> None:
    got = instant.match('"hello there" type karo')
    assert got is not None and got.text == "hello there"


def test_the_hindi_verb_is_never_the_text() -> None:
    """A bare "type karo" has nothing to type; the verb must not become the text."""
    assert instant.match("type karo") is None


def test_text_that_reads_like_a_task_is_left_to_the_planner() -> None:
    assert instant.match("anna ko reply type karo") is None


# ------------------------------------------------------------- what it switches and presses


@pytest.mark.parametrize(
    ("said", "keys"),
    [
        ("agla tab", ("control", "tab")),
        ("agla tab karo", ("control", "tab")),
        ("pichla tab", ("control", "shift", "tab")),
        ("tab badlo", ("control", "tab")),
        ("naya tab", ("control", "t")),
        ("naya tab kholo", ("control", "t")),
    ],
)
def test_a_hindi_tab_command_is_the_tab_key(said: str, keys: tuple[str, ...]) -> None:
    got = instant.match(said, platform="linux", app="Google Chrome")
    assert got is not None, said
    assert (got.kind, got.keys) == ("press", keys), said


@pytest.mark.parametrize(
    ("said", "keys"),
    [
        ("refresh karo", ("control", "r")),
        ("reload karo", ("control", "r")),
        ("peeche jao", ("alt", "left")),
        ("aage jao", ("alt", "right")),
        ("zoom in karo", ("control", "=")),
        ("zoom out karo", ("control", "-")),
        ("undo karo", ("control", "z")),
        ("dhoondo", ("control", "f")),
        ("find karo", ("control", "f")),
    ],
)
def test_a_hindi_shortcut_is_the_browser_shortcut(said: str, keys: tuple[str, ...]) -> None:
    got = instant.match(said, app="Google Chrome", platform="linux")
    assert got is not None, said
    assert (got.kind, got.keys) == ("press", keys), said


def test_the_same_shortcut_on_a_mac_is_the_macs_chord() -> None:
    got = instant.match("refresh karo", app="Safari", platform="macos")
    assert got is not None and got.keys == ("cmd", "r")


def test_a_hindi_browser_shortcut_still_needs_a_browser() -> None:
    assert instant.match("refresh karo", platform="linux") is None
    assert instant.match("peeche jao", platform="linux") is None
    assert instant.match("dhoondo", platform="linux") is None


def test_undo_in_hindi_needs_no_browser() -> None:
    got = instant.match("undo karo", app="Notes", platform="linux")
    assert got is not None and got.keys == ("control", "z")


@pytest.mark.parametrize(
    ("said", "keys"),
    [
        ("enter dabao", ("return",)),
        ("escape dabao", ("escape",)),
        ("ctrl c dabao", ("control", "c")),
        ("f5 dabao", ("f5",)),
    ],
)
def test_keys_said_before_the_verb_are_pressed(said: str, keys: tuple[str, ...]) -> None:
    got = instant.match(said)
    assert got is not None, said
    assert (got.kind, got.keys) == ("press", keys), said


# -------------------------------------------------------------------- what it repeats


def test_phir_se_scroll_karo_repeats_the_scroll_that_just_ran() -> None:
    got = instant.match("phir se scroll karo", last_scroll=(100.0, 0, 360), now=105.0)
    assert got is not None
    assert (got.kind, got.dy) == ("repeat", 360)
    assert instant.match("phir se scroll karo") is None, "nothing scrolled: the planner gets it"


def test_thoda_aur_is_half_the_scroll_that_just_ran() -> None:
    got = instant.match("thoda aur scroll karo", last_scroll=(100.0, 0, 400), now=101.0)
    assert got is not None
    assert (got.kind, got.scale) == ("repeat", 0.5)


# ------------------------------------------------------------------- what it refuses


@pytest.mark.parametrize(
    "said",
    [
        "neeche scroll mat karo",
        "scroll nahi karo",
        "scroll na karo",
        "chrome kholo mat",
        "hello type karo mat",
        "नीचे स्क्रॉल मत करो",
        "नीचे स्क्रॉल नहीं करो",
    ],
)
def test_a_refusal_never_runs(said: str) -> None:
    assert instant.match(said) is None, said


# ------------------------------------------------------------------ the honest fallback


@pytest.mark.parametrize(
    "said",
    [
        "yeh page padho",
        "anna ko mail bhejo",
        "screenshot lo",
        "do windows compare karo",
        "poora page dekh ke batao",
    ],
)
def test_a_hindi_sentence_that_is_not_a_command_goes_to_the_planner(said: str) -> None:
    assert instant.match(said) is None, said


@pytest.mark.parametrize(
    "said",
    [
        "défiler vers le bas",  # French
        "nach oben scrollen",  # German
        "下にスクロール",  # Japanese
        "recargar la página",  # Spanish: the shortcut table used to carry this
        "ir atrás",
        "nueva pestaña",
    ],
)
def test_a_language_that_is_not_one_of_his_four_is_never_guessed_at(said: str) -> None:
    """He speaks Telugu, Hindi, Tenglish and English. A sentence in anything else is not
    rewritten and not matched: the planner reads it, and it can say it did not follow."""
    assert instant.match(said, app="Google Chrome", platform="linux") is None, said


def test_english_commands_are_unchanged_and_say_they_are_english() -> None:
    got = instant.match("scroll down")
    assert reported(got) == ("scroll", "scroll down", "en")
    assert instant.match("reload", app="Google Chrome") is not None
