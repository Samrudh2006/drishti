"""The local decider's readings, replayed against what they decided before.

`src/drishti/decide/local.py` is the decider that answers without a model, and its
verdicts are the ones that stop a line: `risky` says whether a sentence carries a word
that can send, delete, pay or sign in, and it is read four ways on purpose - as written,
without combining marks, and both with Cyrillic and Greek letters taken as the Latin ones
they imitate. A rewrite that loses one of those readings stops catching "Ѕеnd" while every
example in the suite still passes.

`tests/corpus/decide_local_corpus.json` holds 47 sentences with the answers the module
gave before the change - plain and shouted commands, questions, lookalike-script words,
zero-width and soft-hyphen insertions, the Spanish "pagó" that must stay safe, whitespace
and empty input, emoji and the mild verbs - for all six of its pure functions.
"""

from __future__ import annotations

import json
from pathlib import Path

from drishti.decide import local

CORPUS = Path(__file__).with_name("corpus") / "decide_local_corpus.json"


def load() -> list[dict]:
    return json.loads(CORPUS.read_text(encoding="utf-8"))["cases"]


def test_the_corpus_is_the_size_it_says_it_is() -> None:
    assert len(load()) == 47


def test_every_reading_comes_back_the_same() -> None:
    wrong = []
    for case in load():
        text = case["text"]
        got = {
            "normalize": local.normalize(text),
            "strip_marks": local.strip_marks(text),
            "readings": local.readings(text),
            "risky": local.risky(text),
            "imperative": local.imperative(text),
            "risk_level": local.risk_level(text),
        }
        for key, value in got.items():
            if value != case[key]:
                wrong.append((text, key, case[key], value))
    assert not wrong, "\n".join(f"{t!r} {k}: want {w!r} got {g!r}" for t, k, w, g in wrong[:5])
