"""A capture that holds one colour is not evidence that the icon came up."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci" / "icon_entry_check.py"


def _module():
    spec = importlib.util.spec_from_file_location("icon_entry_check", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_flat_black_capture_is_refused(tmp_path: Path) -> None:
    Image = pytest.importorskip("PIL.Image")
    module = _module()
    path = tmp_path / "0-rest.png"
    Image.new("RGB", (160, 96), (0, 0, 0)).save(path)
    assert "one flat colour" in module.flat_capture(path)


def test_a_capture_with_the_pill_drawn_in_it_passes(tmp_path: Path) -> None:
    Image = pytest.importorskip("PIL.Image")
    module = _module()
    path = tmp_path / "0-rest.png"
    image = Image.new("RGB", (160, 96), (236, 236, 236))
    image.putpixel((80, 48), (20, 20, 20))
    image.save(path)
    assert module.flat_capture(path) == ""


def test_the_window_grab_composites_alpha_instead_of_dropping_it() -> None:
    """The fault: a transparent pill became a black square when alpha was discarded."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert "Image.alpha_composite(background, image)" in text
    assert 'flat_capture(out / "0-rest.png")' in text, "the icon step must look at its own picture"
