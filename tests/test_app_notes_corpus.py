"""App notes: the four pure rules, replayed against what they answered before.

`src/drishti/app_notes.py` decides how an app name is compared, which shown name a note
should hang under, and what a name and a line may contain. Those rules are small and
easy to "tidy" into something that looks the same and is not: `app_key` strips a `.app`
or `.exe` suffix and nothing else, so notes for "Mail" never reach "Mailspring", and
`shown_name_hint` only answers when the shown name differs from the key.

`tests/corpus/app_notes_corpus.json` holds the answers the module gave before the
rewrite: 21 names through `app_key` (case, spaces, suffixes, a doubled suffix, an empty
name, the 256 character limit and past it, accented names), 8 running pairs through
`shown_name_hint`, and 22 refusals through the two checkers, with each error's own words.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from drishti import app_notes

CORPUS = Path(__file__).with_name("corpus") / "app_notes_corpus.json"


def load() -> dict:
    return json.loads(CORPUS.read_text(encoding="utf-8"))


def outcome(fn, *args) -> dict:
    try:
        return {"ok": fn(*args)}
    except app_notes.AppNotesError as exc:
        return {"error": str(exc)}


def test_the_corpus_is_the_size_it_says_it_is() -> None:
    data = load()
    assert (len(data["keys"]), len(data["hints"]), len(data["apps"]), len(data["lines"])) == (21, 8, 11, 11)


def test_every_app_key_comes_back_the_same() -> None:
    wrong = [(c["name"], c["key"], app_notes.app_key(c["name"])) for c in load()["keys"]]
    wrong = [row for row in wrong if row[1] != row[2]]
    assert not wrong, wrong[:5]


def test_every_shown_name_comes_back_the_same() -> None:
    wrong = []
    for case in load()["hints"]:
        got = app_notes.shown_name_hint(case["app"], [tuple(pair) for pair in case["running"]])
        if got != case["hint"]:
            wrong.append((case["app"], case["hint"], got))
    assert not wrong, wrong[:5]


@pytest.mark.parametrize("field,checker", [("apps", "_check_app"), ("lines", "_check_line")])
def test_every_refusal_keeps_its_words(field: str, checker: str) -> None:
    fn = getattr(app_notes, checker)
    key = "name" if field == "apps" else "line"
    wrong = []
    for case in load()[field]:
        got = outcome(fn, case[key])
        if got != case["result"]:
            wrong.append((case[key], case["result"], got))
    assert not wrong, wrong[:5]
