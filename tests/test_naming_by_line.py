"""Every line says how it aimed, and the named-against-pixel count is read from the record.

The product's claim is that it presses controls by name instead of guessing pixels. A
claim is worth what its counter says, so the counter is here: the loop writes `by` on
each journal line from the decision itself, `naming.tally` counts those fields, and
`drishti journal` prints the sentence. Nothing in this file parses a line's text to
decide how it aimed - that would be a second opinion beside the record.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from drishti.engine import naming
from drishti.engine.decide import Decision
from drishti.engine.journal import Journal, records


def test_a_control_number_is_a_name_and_a_coordinate_is_a_pixel() -> None:
    assert naming.of(Decision("click", element=3)) == naming.BY_NAME
    assert naming.of(Decision("type", element=7, text="hello")) == naming.BY_NAME
    assert naming.of(Decision("focus", element=2)) == naming.BY_NAME
    assert naming.of(Decision("click", x=10, y=20)) == naming.BY_PIXEL
    assert naming.of(Decision("drag", x=1, y=2, x2=3, y2=4)) == naming.BY_PIXEL
    assert naming.of(Decision("scroll", x=1, y=2, dx=0, dy=300)) == naming.BY_PIXEL


def test_a_line_that_aims_at_nothing_is_not_counted_either_way() -> None:
    """A key chord, a wait and a typed line aim at no control and no pixel.

    Counting them as either would make the share move for reasons that have nothing to
    do with naming, which is how a number stops being worth reading.
    """
    assert naming.of(Decision("press", keys=("ctrl", "s"))) == ""
    assert naming.of(Decision("wait", ms=500)) == ""
    assert naming.of(Decision("type", text="hello")) == ""
    assert naming.of(Decision("done", text="finished")) == ""


def test_the_journal_keeps_the_label_beside_the_line(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1000.0)
    book.record("click #3", by=naming.BY_NAME)
    book.record("click 320 20", by=naming.BY_PIXEL)
    book.record("press ctrl+s")
    rows = list(records(tmp_path / "journal.jsonl"))
    assert [row.get("by") for row in rows] == ["name", "pixel", None]
    # The chain still verifies: the label is a field like any other, and a field the
    # hash covers is a field nobody can add afterwards.
    assert book.verify() is None


def test_a_record_written_before_the_label_existed_still_verifies(tmp_path: Path) -> None:
    book = Journal(tmp_path / "journal.jsonl", clock=lambda: 1000.0)
    book.record("click 320 20")
    assert "by" not in next(iter(records(tmp_path / "journal.jsonl")))
    assert book.verify() is None


def test_the_count_comes_out_of_the_records() -> None:
    rows: list[dict[str, Any]] = [
        {"line": "click #3", "by": "name"},
        {"line": "click #4", "by": "name"},
        {"line": "click 320 20", "by": "pixel"},
        {"line": "press ctrl+s"},
        {"line": 'done "finished"'},
    ]
    count = naming.tally(rows)
    assert (count.named, count.pixel, count.total, count.unlabelled) == (2, 1, 3, 0)
    assert count.share_named == 2 / 3
    assert "2 lines by name" in count.sentence()
    assert "67% by name" in count.sentence()


def test_an_older_journal_is_counted_apart_rather_than_guessed() -> None:
    """A pointer line with no label is neither way, and saying so is the honest count.

    Reading `#3` out of the text would be a second parser with its own bugs; counting
    the line as a name because it looks like one would be a claim about a record that
    does not say.
    """
    rows = [{"line": "click 320 20"}, {"line": "click #2"}, {"line": "press ctrl+s"}]
    count = naming.tally(rows)
    assert (count.named, count.pixel, count.unlabelled) == (0, 0, 2)
    assert count.share_named is None
    assert "no pointer line has been recorded since lines started carrying a label" in count.sentence()
    assert "2 older lines" in count.sentence()


def test_the_counter_imports_nothing_that_can_act() -> None:
    """The same guard the journal reader has, for the same reason.

    `journal_view` may import this module and nothing else of ours, so what it imports
    has to stay a pure reader: no socket, no subprocess, no model, no input.
    """
    tree = ast.parse(Path("src/drishti/engine/naming.py").read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert imported <= {"__future__", "collections.abc", "dataclasses", "typing"}, imported
