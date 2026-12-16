"""The direct path writes real files, not descriptions of files."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from drishti.deliver import build, detect_kind, outline, plan, route


@pytest.mark.parametrize(
    "instruction,expected",
    [
        ("make me a ppt on Telugu speech models", "pptx"),
        ("write a report about the Skydive launch", "docx"),
        ("create a poster for the launch", "png"),
        ("make a video about our roadmap", "mp4"),
        ("open chrome and search for flights", None),
        ("click the Save button", None),
    ],
)
def test_detect_kind(instruction: str, expected: str | None) -> None:
    assert detect_kind(instruction) == expected


def test_route_prefers_the_direct_path_for_files() -> None:
    assert route("make a ppt on Telugu speech models") == "artifact"
    assert route("write a report about the launch") == "artifact"
    assert route("open chrome and search for flights") == "screen"
    assert route("click the Save button") == "screen"
    assert route("") == "screen"


def test_plan_strips_the_verb_and_picks_a_name() -> None:
    target = plan("make me a presentation about Telugu ASR")
    assert target.kind == "pptx"
    assert target.title == "Telugu ASR"
    assert target.filename == "telugu-asr.pptx"


def test_outline_is_deterministic_and_never_empty() -> None:
    first = outline("make a report about speech")
    second = outline("make a report about speech")
    assert first == second
    assert len(first) >= 1
    assert all(isinstance(heading, str) and bullets for heading, bullets in first)


def test_pptx_is_a_real_presentation(tmp_path: Path) -> None:
    artifact = build("make a ppt on Telugu speech models", tmp_path)
    assert artifact.path.suffix == ".pptx"
    assert artifact.bytes > 5000
    with zipfile.ZipFile(artifact.path) as archive:
        names = archive.namelist()
    assert "ppt/presentation.xml" in names
    assert len([n for n in names if n.startswith("ppt/slides/slide")]) >= 2


def test_docx_is_a_real_document(tmp_path: Path) -> None:
    from docx import Document

    artifact = build("write a report about the launch", tmp_path)
    assert artifact.path.suffix == ".docx"
    text = "\n".join(paragraph.text for paragraph in Document(str(artifact.path)).paragraphs)
    assert "The launch" in text or "launch" in text.lower()
    assert len(text) > 200


def test_png_is_a_real_image(tmp_path: Path) -> None:
    from PIL import Image

    artifact = build("create a poster for the launch", tmp_path)
    with Image.open(artifact.path) as image:
        assert image.size == (1600, 900)
        assert image.convert("RGB").getextrema() != ((0, 0), (0, 0), (0, 0))


def test_markdown_is_written_with_sections(tmp_path: Path) -> None:
    artifact = build("write notes about speech models", tmp_path)
    body = artifact.path.read_text(encoding="utf-8")
    assert body.startswith("# ")
    assert "## " in body


def test_gif_has_frames(tmp_path: Path) -> None:
    from PIL import Image

    artifact = build("make an image series for the launch", tmp_path, kind="gif")
    with Image.open(artifact.path) as image:
        assert getattr(image, "n_frames", 1) >= 2


def test_unknown_format_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        build("make a thing", tmp_path, kind="exe")
