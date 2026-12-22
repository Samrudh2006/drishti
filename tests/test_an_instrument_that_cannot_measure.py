"""A check that cannot measure must fail, and say that measuring is what failed.

Three of them reported success while proving nothing: a step that printed COULD NOT PROVE
and exited 0, a first-run artifact whose log ended `wrote []`, and a 160x96 frame of one
flat colour kept as the picture of the pill. Green while proving nothing is worse than red,
because a red gets fixed and a green gets trusted.

The pictures are made here rather than captured, so this runs anywhere.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from scripts.ci.measured import one_colour, photograph

ROOT = Path(__file__).resolve().parents[1]


def a_picture(path: Path, colours: list[tuple[int, int, int]]) -> Path:
    image = Image.new("RGB", (160, 96), colours[0])
    for index, colour in enumerate(colours[1:], start=1):
        image.putpixel((index, 0), colour)
    image.save(path)
    return path


def test_one_flat_colour_is_not_a_photograph(tmp_path: Path) -> None:
    flat = a_picture(tmp_path / "0-rest.png", [(0, 0, 0)])
    assert one_colour(flat) is True
    said = photograph(flat, "the rest shot")
    assert "0-rest.png is one flat colour" in said, said
    assert said.startswith("the rest shot:"), said


def test_a_picture_with_two_colours_is(tmp_path: Path) -> None:
    drawn = a_picture(tmp_path / "1-open.png", [(0, 0, 0), (255, 255, 255)])
    assert one_colour(drawn) is False
    assert photograph(drawn, "the rest shot") == ""


def test_nothing_written_is_not_a_photograph(tmp_path: Path) -> None:
    said = photograph(tmp_path / "missing.png", "a first-run shot")
    assert "nothing was written" in said, said


def test_a_file_that_is_not_a_picture_is_not_a_photograph(tmp_path: Path) -> None:
    broken = tmp_path / "0-rest.png"
    broken.write_bytes(b"not a png")
    assert one_colour(broken) is True
    assert "is one flat colour" in photograph(broken, "the rest shot")


def test_the_three_instruments_check_their_pictures() -> None:
    """The wiring, so removing a guard fails here rather than in a person's evening."""
    for name in ("icon_entry_check.py", "panel_toggle_check.py", "first_run_shots.py"):
        source = (ROOT / "scripts" / "ci" / name).read_text(encoding="utf-8")
        assert "photograph(" in source, f"{name} keeps a picture without checking it is one"


def test_could_not_prove_is_a_failure() -> None:
    """The branch that printed COULD NOT PROVE and returned 0 is the one that hid all of this."""
    source = (ROOT / "scripts" / "ci" / "panel_toggle_check.py").read_text(encoding="utf-8")
    assert "COULD NOT MEASURE" in source
    after = source.split("COULD NOT MEASURE", 1)[1]
    assert "return 2" in after, "the could-not-measure path still returns success"


def test_no_photograph_written_is_a_failure() -> None:
    source = (ROOT / "scripts" / "ci" / "first_run_shots.py").read_text(encoding="utf-8")
    assert "if not written:" in source, "a run that wrote nothing still reports success"
    assert 'print(f"wrote {sorted(path.name for path in written)}")' in source
