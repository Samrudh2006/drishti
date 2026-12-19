"""The instant lane in the languages it did not speak: one phrase list per language.

Each table in `drishti.instant_phrases` is a list of whole phrases a native speaker of
that language wrote down, and each phrase means one English phrase the grammar already
answers. This test is the corpus: every shipped phrase has a row in
`tests/corpus/instant_phrases.json` naming who said it, what it means and what kind of
command it is, so a phrase cannot be added from memory and called tested.

The rules the corpus is held to are the ones the English lane is held to: a whole phrase
or nothing (a sentence with a second job in it goes to the planner), a browser shortcut
only in a browser, quoted text is text and never a command, and the distance or the key
comes from the English grammar rather than from the language's own numbers.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from drishti import instant
from drishti.instant_phrases import TABLES

CORPUS = json.loads((Path(__file__).parent / "corpus" / "instant_phrases.json").read_text(encoding="utf-8"))
LANGUAGES: dict[str, dict[str, Any]] = {entry["code"]: entry for entry in CORPUS["languages"]}

# The shortcuts that are the browser's own key and mean something else elsewhere. The
# same rule as `instant.BROWSER_ONLY`, said here as what a corpus row can name.
BROWSER_ONLY = frozenset({"find", "back", "go forward", "reload", "new tab"})

# A scroll that just ran, for the two phrases that repeat one.
JUST_SCROLLED = {"last_scroll": (100.0, 0, 360), "now": 101.0}


def match(said: str, app: str | None = "Google Chrome", **kw: Any) -> Any:
    """The lane as the product calls it: on a Linux desktop, in a known browser."""
    return instant.match(said, app=app, platform="linux", **kw)


def commands() -> list[tuple[str, dict[str, Any]]]:
    return [(code, row) for code, entry in LANGUAGES.items() for row in entry["commands"]]


def rows_named(key: str) -> list[tuple[str, dict[str, Any]]]:
    return [(code, row) for code, entry in LANGUAGES.items() for row in entry[key]]


# -- the corpus and the tables are the same list ---------------------------------


@pytest.mark.parametrize("table", TABLES, ids=[table.code for table in TABLES])
def test_every_phrase_a_language_ships_has_a_corpus_row(table: Any) -> None:
    """A phrase with no row is a phrase nobody wrote down and nobody tested."""
    shipped = set(table.phrases)
    written = {row["said"] for row in LANGUAGES[table.code]["commands"]}
    assert shipped <= written, f"shipped but not in the corpus: {sorted(shipped - written)}"
    assert written <= shipped, f"in the corpus but not shipped: {sorted(written - shipped)}"


@pytest.mark.parametrize("table", TABLES, ids=[table.code for table in TABLES])
def test_the_table_means_what_the_corpus_says_it_means(table: Any) -> None:
    for row in LANGUAGES[table.code]["commands"]:
        assert table.phrases[row["said"]] == row["canonical"], row["said"]


def test_every_corpus_row_names_who_said_it() -> None:
    for code, row in commands() + rows_named("variants") + rows_named("tasks"):
        assert row.get("source"), f"{code}: {row} has no source"


# -- what each phrase does -------------------------------------------------------


@pytest.mark.parametrize(("code", "row"), commands(), ids=[f"{c}:{r['said']}" for c, r in commands()])
def test_a_phrase_means_what_its_speaker_said(code: str, row: dict[str, Any]) -> None:
    got = match(row["said"], **JUST_SCROLLED)
    assert got is not None, row["said"]
    assert got.kind == row["kind"], row["said"]
    assert got.phrase == row["canonical"], row["said"]
    assert got.language == code, row["said"]


@pytest.mark.parametrize(
    ("code", "row"), rows_named("variants"), ids=[f"{c}:{r['said']}" for c, r in rows_named("variants")]
)
def test_politeness_and_a_full_stop_do_not_stop_a_phrase(code: str, row: dict[str, Any]) -> None:
    got = match(row["said"])
    assert got is not None, row["said"]
    assert (got.phrase, got.language) == (row["canonical"], code), row["said"]


def test_every_phrase_a_table_names_is_one_the_english_grammar_answers() -> None:
    """The table may not point at a phrase the lane does not know: that would be a
    language whose commands quietly stopped working."""
    for code, row in commands():
        assert instant.match(row["canonical"], app="Google Chrome", platform="linux", **JUST_SCROLLED) is not None, (
            code,
            row["canonical"],
        )


@pytest.mark.parametrize(("code", "row"), rows_named("tasks"), ids=[f"{c}:{r['said']}" for c, r in rows_named("tasks")])
def test_a_sentence_that_is_not_one_whole_command_goes_to_the_planner(code: str, row: dict[str, Any]) -> None:
    assert match(row["said"], **JUST_SCROLLED) is None, row["said"]


@pytest.mark.parametrize(
    "said",
    ["“刷新”", "«voltar»", '"向下滚动"', "'rolar para baixo'"],
)
def test_quoted_text_is_text_and_never_a_command(said: str) -> None:
    assert match(said) is None, said


@pytest.mark.parametrize(("code", "row"), commands(), ids=[f"{c}:{r['said']}" for c, r in commands()])
def test_a_browser_shortcut_still_needs_a_browser(code: str, row: dict[str, Any]) -> None:
    if row["canonical"] not in BROWSER_ONLY:
        assert match(row["said"], app="Notes", **JUST_SCROLLED) is not None, row["said"]
        return
    assert match(row["said"], app="Google Chrome") is not None, row["said"]
    assert match(row["said"], app="Notes") is None, row["said"]


def test_a_shortcut_that_means_the_same_everywhere_runs_everywhere() -> None:
    """Undo, zoom and a click at the pointer are not a browser's own key."""
    assert match("撤销", app="Notes") is not None
    assert match("放大", app="Notes") is not None
    assert match("clica", app="Notes") is not None


# -- the numbers are the English grammar's, not a second set ---------------------


def test_a_page_in_every_language_is_the_same_page() -> None:
    """One page is 85% of the frame in Chinese, Portuguese and English alike."""
    page = int(800 * instant.PAGE_FRACTION)
    for said in ("下一页", "desce a página", "scroll down a page"):
        got = match(said)
        assert got is not None, said
        assert instant.plan(got, 1000, 800, pointer=(10, 20)) == [f"scroll 10 20 0 {page}"], said


def test_a_page_count_in_portuguese_is_that_many_pages() -> None:
    got = match("rolar 3 páginas para baixo")
    assert got is not None
    assert instant.plan(got, 1000, 800, pointer=(10, 20)) == [f"scroll 10 20 0 {int(3 * 800 * instant.PAGE_FRACTION)}"]


def test_a_notch_in_every_language_is_the_same_notch() -> None:
    notch = instant.DEFAULT_NOTCHES * instant.NOTCH_PX
    for said in ("向下滚动", "rolar para baixo", "niche scroll koro", "scroll down"):
        got = match(said)
        assert got is not None, said
        assert instant.plan(got, 1000, 800, pointer=(10, 20)) == [f"scroll 10 20 0 {notch}"], said


# -- the languages it already spoke are unchanged --------------------------------


@pytest.mark.parametrize(
    ("said", "kind", "phrase", "language"),
    [
        ("scroll down", "scroll", "scroll down", "en"),
        ("neeche scroll karo", "scroll", "scroll down", "hi"),
        ("नीचे स्क्रॉल करो", "scroll", "scroll down", "hi"),
        ("kindha scroll chey", "scroll", "scroll down", "tenglish"),
        ("కిందకి స్క్రోల్ చేయండి", "scroll", "scroll down", "te"),
    ],
)
def test_the_languages_it_already_spoke_are_still_reported_the_same(
    said: str, kind: str, phrase: str, language: str
) -> None:
    """The phrase tables are consulted first, so this is the guard that they did not
    take a sentence that Telugu, Hindi or English already answered."""
    got = match(said)
    assert got is not None, said
    assert (got.kind, got.phrase, got.language) == (kind, phrase, language), said


def test_a_language_nobody_has_written_phrases_for_is_still_never_guessed_at() -> None:
    """The tables are a list, not a detector: a language outside every table keeps
    going to the planner, exactly as it did before."""
    for said in ("défiler vers le bas", "nach oben scrollen", "下にスクロール", "recargar la página"):
        assert match(said) is None, said
