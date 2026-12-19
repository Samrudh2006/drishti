"""Every build path carries the OCR packs, and carries them unmodified.

The packs are the difference between a Telugu-first product that can read a Telugu
control and one that cannot: measured on 30 screens, 0 of 27 Telugu names found with the
English pack alone, 5 of 27 with the Telugu pack loaded. A build path that forgets them
ships a product that answers "the language pack is not installed" in its own primary
language - and the path that is easiest to test is the one that gets fixed, so all four
are checked here rather than the one that was run tonight.

Three PyInstaller specs and the wheel: `drishti.spec` (the brain), `drishti-bundle.spec`
(brain and client in one file), `drishti-client.spec` (the client, which reads the picture
itself when a window publishes no tree), and `[tool.setuptools.package-data]`, which is
what the wheel, the Linux tarball and `pip install` all get their copy from.
"""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import pytest

from drishti.structure import ocr

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging"
TESSDATA = ROOT / "src" / "drishti" / "structure" / "tessdata"


def _fetch_script() -> object:
    """`scripts/fetch_tessdata.py`, which is where the pins live."""
    path = ROOT / "scripts" / "fetch_tessdata.py"
    spec = importlib.util.spec_from_file_location("fetch_tessdata", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FILES = _fetch_script().FILES  # type: ignore[attr-defined]


@pytest.mark.parametrize("name", sorted(FILES))
def test_a_pack_is_the_file_upstream_published(name: str) -> None:
    """Pinned by size and hash: a different pack is a different reader, and the numbers
    in the eval belong to these files."""
    size, sha = FILES[name]
    path = TESSDATA / name

    assert path.is_file(), f"{name} is not in the tree"
    assert path.stat().st_size == size
    assert hashlib.sha256(path.read_bytes()).hexdigest() == sha


def test_the_licence_travels_with_the_packs() -> None:
    """Apache-2.0 asks for a copy of the licence with the work."""
    licence = (TESSDATA / "LICENSE").read_text(encoding="utf-8")

    assert "Apache License" in licence
    assert "Version 2.0" in licence


@pytest.mark.parametrize("spec", sorted(PACKAGING.glob("*.spec")), ids=lambda path: path.name)
def test_every_spec_carries_the_packs(spec: Path) -> None:
    text = spec.read_text(encoding="utf-8")

    assert "tessdata" in text, f"{spec.name} does not carry the OCR packs"
    assert "*.traineddata" in text, f"{spec.name} names no pack files"
    assert "tessdata\" / \"LICENSE\"" in text or "tessdata/LICENSE\"" in text, f"{spec.name} drops the licence"


def test_the_wheel_carries_the_packs() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert '"drishti.structure" = ["tessdata/*.traineddata"' in pyproject
    assert '"tessdata/LICENSE"' in pyproject


def test_the_reader_finds_the_packs_beside_itself() -> None:
    """A frozen build and an installed wheel both answer this by the module's own path."""
    folder = ocr.packs_dir()

    assert folder is not None
    assert folder.resolve() == TESSDATA.resolve()
    assert {"eng", "hin", "tel"} <= set(ocr.carried())


def test_no_spec_or_the_wheel_leaves_the_packs_to_the_machine() -> None:
    """The three specs are the three ways this ships as a program, and none of them may
    rely on a tessdata folder the person happens to have."""
    for spec in sorted(PACKAGING.glob("*.spec")):
        text = spec.read_text(encoding="utf-8")
        assert "structure\" / \"tessdata\"" in text or "structure/tessdata" in text, spec.name
