"""The language count the product quotes is the one the build can defend.

A number in a README or a page is a claim, and a claim about languages is the easiest one
to inflate: count a phrase list twice, count a language nobody wrote phrases for, or count
"supported" as "the model can answer in it". This test keeps the published figure tied to
the tables that actually answer - `docs/LANGUAGES.md` and `drishti languages` must both say
what `instant_phrases.inventory()` counts, and a phrase table without a source cannot be
counted at all.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from drishti import cli
from drishti.instant_phrases import TABLES, inventory

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "LANGUAGES.md"


def doc_rows() -> list[tuple[str, int]]:
    """The code and phrase count in each table row of the published page."""
    rows: list[tuple[str, int]] = []
    for line in DOC.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 4 and re.fullmatch(r"[a-z]{2}", cells[0]) and cells[2].isdigit():
            rows.append((cells[0], int(cells[2])))
    return rows


def test_every_table_is_counted_once_and_named_in_the_published_page() -> None:
    counted = [(str(row["code"]), int(row["phrases"])) for row in inventory()]
    assert doc_rows() == counted, "the page and the tables disagree"


def test_the_published_total_is_the_sum_of_the_tables() -> None:
    total = sum(len(table.phrases) for table in TABLES)
    text = DOC.read_text(encoding="utf-8")
    assert f"{len(TABLES)} languages of whole-phrase commands, {total} phrases" in text


def test_every_language_table_names_who_wrote_its_phrases() -> None:
    for table in TABLES:
        assert table.source.strip(), table.code


def test_the_command_prints_the_same_numbers(capsys: object) -> None:
    assert cli.main(["languages", "--json"]) == 0
    printed = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert printed["total"] == sum(len(table.phrases) for table in TABLES)
    assert [row["code"] for row in printed["languages"]] == [table.code for table in TABLES]


def test_a_new_language_arrives_with_its_phrases_in_the_corpus() -> None:
    corpus = json.loads((ROOT / "tests" / "corpus" / "instant_phrases.json").read_text(encoding="utf-8"))
    have = {entry["code"]: entry for entry in corpus["languages"]}
    for table in TABLES:
        assert table.code in have, f"{table.code} ships phrases with no corpus entry"
        assert {row["said"] for row in have[table.code]["commands"]} == set(table.phrases)
