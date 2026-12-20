"""The capability registry: what it says, and that it cannot quietly say more.

`drishti/act/vocabulary.py` is the list a person reads as a promise. These tests are
what keep it honest:

* every verb the grammar accepts is either in the table or in the list of lines
  that change nothing, so a new verb cannot arrive without a state;
* every row marked proven names a test that exists in this repository, so the
  evidence is a test and not a sentence;
* every unproven row says what would prove it, in one sentence;
* the table the module renders carries every row, so a document built from it
  cannot lose one.
"""

from __future__ import annotations

import re
from pathlib import Path

from drishti.act import vocabulary
from drishti.engine.commands import INK_VERBS, VERBS

TESTS = Path(__file__).parent


def _test_names() -> set[str]:
    names: set[str] = set()
    for path in TESTS.glob("test_*.py"):
        names.update(re.findall(r"^def (test_\w+)\(", path.read_text(encoding="utf-8"), re.MULTILINE))
    return names


def test_every_verb_the_grammar_accepts_has_a_state() -> None:
    covered = {row.id.split(".")[0] for row in vocabulary.CAPABILITIES}
    covered |= {row.id for row in vocabulary.CAPABILITIES}
    # `hold` and `release` are two lines and one capability: nothing holds a key
    # without letting it go, so the row that proves one proves both.
    for row in vocabulary.CAPABILITIES:
        if row.id.startswith("hold."):
            covered |= {"hold", "release"}
    outside = set(vocabulary.NO_MACHINE_EFFECT)
    missing = set(VERBS) - covered - outside
    # The drawing verbs are one row ("ink"), because they are one lane: the shape
    # names travel with it and a row per shape would say the same thing nine times.
    missing -= set(INK_VERBS)
    assert not missing, f"these verbs have no state in the registry: {sorted(missing)}"


def test_no_verb_is_listed_twice() -> None:
    ids = [row.id for row in vocabulary.CAPABILITIES]
    assert len(ids) == len(set(ids)), f"a row is listed twice: {sorted(ids)}"


def test_every_proven_row_names_a_test_that_exists() -> None:
    names = _test_names()
    for row in vocabulary.CAPABILITIES:
        if row.state == vocabulary.UNPROVEN:
            continue
        assert row.proof in names, f"{row.id} names {row.proof!r}, which no test file defines"


def test_every_unproven_row_says_what_would_prove_it() -> None:
    for row in vocabulary.unproven():
        assert len(row.would_prove) > 30, f"{row.id} does not say enough about what would prove it"
        assert not row.proof, f"{row.id} is unproven and names a proof anyway"


def test_the_windows_column_never_borrows_the_linux_proof() -> None:
    """A proof on X11 says nothing about SendInput, and the table must say so."""
    for row in vocabulary.CAPABILITIES:
        assert row.windows.startswith("unproven"), (
            f"{row.id} claims something on Windows: {row.windows!r}. Nothing in this "
            "repository has driven a Windows desktop from a test; `evals/desktop` does."
        )


def test_the_counts_are_the_rows() -> None:
    counts = vocabulary.counts()
    assert sum(counts.values()) == len(vocabulary.CAPABILITIES)
    assert counts[vocabulary.PROVEN] > 0 and counts[vocabulary.CREATED] > 0


def test_the_rendered_table_carries_every_row() -> None:
    table = vocabulary.render()
    for row in vocabulary.CAPABILITIES:
        assert f"`{row.id}`" in table, f"{row.id} is missing from the rendered table"
        assert row.state in table
    assert table.startswith(f"{len(vocabulary.CAPABILITIES)} rows:")


def test_desktop_evidence_page_covers_every_registry_row_and_keeps_windows_unproven() -> None:
    path = TESTS.parent / "docs" / "VERBS.md"
    states = {
        vocabulary.PROVEN: "PROVEN ON A REAL X SERVER",
        vocabulary.CREATED: "PROVEN AGAINST A FIXTURE",
        vocabulary.UNPROVEN: "UNPROVEN",
    }
    entries = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("| `"):
            name, linux, evidence, windows = line.strip("|").split("|")
            key = name.strip().strip("`")
            assert key not in entries, key
            entries[key] = (linux.strip(), evidence.strip(), windows.strip())
    assert set(entries) == {row.id for row in vocabulary.CAPABILITIES}
    for row in vocabulary.CAPABILITIES:
        linux, evidence, windows = entries[row.id]
        assert linux == states[row.state], row.id
        assert windows == "UNPROVEN", row.id
        assert len(evidence) > 30, row.id
