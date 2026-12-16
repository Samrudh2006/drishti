"""The engine ratio: counted from the files, and the recorded number cannot go stale."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path("scripts").resolve()))

from engine_ratio import count, counted_lines, markdown, measure, render  # noqa: E402

DOC = Path("docs/ENGINE-RATIO.md")


def test_blank_lines_and_whole_line_comments_are_not_counted(tmp_path: Path) -> None:
    path = tmp_path / "a.py"
    path.write_text(
        "# a comment\n\ncode = 1\n   \n// rust style\n/* block */\nx = 2  # trailing stays\n",
        encoding="utf-8",
    )
    assert counted_lines(path) == 2


def test_a_tree_is_counted_by_language(tmp_path: Path) -> None:
    (tmp_path / "src" / "drishti").mkdir(parents=True)
    (tmp_path / "src" / "drishti" / "a.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    (tmp_path / "src" / "freefall").mkdir(parents=True)
    (tmp_path / "src" / "freefall" / "b.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "clients" / "core").mkdir(parents=True)
    (tmp_path / "clients" / "core" / "c.rs").write_text("fn main() {}\n", encoding="utf-8")
    (tmp_path / "clients" / "core" / "__pycache__").mkdir()
    (tmp_path / "clients" / "core" / "__pycache__" / "d.py").write_text("x = 1\n", encoding="utf-8")

    part = count(tmp_path, "ours", "src/drishti", ".py")
    assert (part.files, part.lines) == (1, 2)


def test_the_ratio_is_ours_over_ours_plus_vendored() -> None:
    ratio = measure()
    assert ratio.our_lines > 0 and ratio.vendored_lines > 0
    expected = round(100.0 * ratio.our_lines / (ratio.our_lines + ratio.vendored_lines), 1)
    assert ratio.percent_ours == expected


def test_the_rendered_line_names_both_numbers_and_the_percentage() -> None:
    ratio = measure()
    said = render(ratio)
    assert f"ours {ratio.our_lines} lines" in said
    assert f"{ratio.percent_ours}% ours" in said


def test_the_recorded_document_matches_a_fresh_count() -> None:
    """If the doc and the tree disagree, the doc is wrong: run --write."""
    assert DOC.is_file(), "docs/ENGINE-RATIO.md is missing; run scripts/engine_ratio.py --write"
    assert DOC.read_text(encoding="utf-8") == markdown(measure()), (
        "docs/ENGINE-RATIO.md is stale; run python scripts/engine_ratio.py --write docs/ENGINE-RATIO.md"
    )


def test_the_vendored_engine_covers_both_python_and_rust() -> None:
    """Both halves have to be replaced, so both are in the denominator."""
    labels = [part.label for part in measure().vendored]
    assert any("python" in label for label in labels)
    assert any("rust" in label for label in labels)
