"""A spoken name that is drawn rather than published, found without a model.

The resolver's tiers were the tree and then a vision model. Between them sits the case
this product was blind to: a window that publishes a toolbar and draws its content, so
the tree answers for every control except the one the person named. The frame read as
text answers it offline, for no money, before a model is asked anything.
"""

from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.engine.live import resolve as resolve_module
from drishti.structure import ocr


def picture() -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (640, 240), (250, 250, 252))
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 20)
    draw.rectangle([400, 40, 560, 90], outline=(120, 120, 130), width=2)
    draw.text((420, 55), "Export", font=font, fill=(20, 20, 25))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def frame(image: bytes | None = None) -> Any:
    return SimpleNamespace(
        jpeg=picture() if image is None else image,
        width=640,
        height=240,
        display=SimpleNamespace(width_pt=640, height_pt=240),
        meta={},
    )


def resolver(*, ax: list[dict[str, Any]] | None = None, picture_frame: Any = None, grounder: Any = None) -> Any:
    async def ax_query() -> list[dict[str, Any]] | None:
        return ax

    return resolve_module.Resolver(ax_query, grounder, lambda: picture_frame, chooser=None)


@pytest.mark.skipif(not ocr.available(), reason="tesseract is not installed here")
def test_a_drawn_name_is_found_in_the_picture(monkeypatch: pytest.MonkeyPatch) -> None:
    """The case the tree cannot answer: a toolbar it publishes, a label it only draws."""
    toolbar = [{"role": "AXButton", "title": "Print", "x": 10, "y": 10, "w": 40, "h": 20}]
    built = resolver(ax=toolbar, picture_frame=frame())

    found = asyncio.run(built.find("Export"))

    assert found is not None
    assert found.via == "picture"
    assert built.stats["picture"] == 1
    assert 400 <= found.x <= 560 and 40 <= found.y <= 90


def test_a_name_the_tree_carries_never_reads_the_picture(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> list[Any]:
        raise AssertionError("the picture was read for a name the tree already carried")

    monkeypatch.setattr(ocr, "read_frame", refuse)
    toolbar = [{"role": "AXButton", "title": "Export", "x": 10, "y": 10, "w": 40, "h": 20}]

    found = asyncio.run(resolver(ax=toolbar, picture_frame=frame()).find("Export"))

    assert found is not None
    assert found.via == "ax"


def test_no_reader_is_a_miss_and_not_an_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*args: Any, **kwargs: Any) -> list[Any]:
        raise ocr.OcrUnavailable("install it with: apt install tesseract-ocr")

    monkeypatch.setattr(ocr, "read_frame", missing)
    built = resolver(ax=[], picture_frame=frame())

    assert asyncio.run(built.find("Export")) is None
    assert built.stats["picture"] == 0
    assert built.stats["miss"] == 1


def test_no_frame_is_not_a_picture(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> list[Any]:
        raise AssertionError("the picture was read with no frame")

    monkeypatch.setattr(ocr, "read_frame", refuse)
    built = resolver(ax=[], picture_frame=None)

    assert asyncio.run(built.find("Export")) is None


@pytest.mark.skipif(not ocr.available(), reason="tesseract is not installed here")
def test_the_point_is_the_box_the_word_sits_in() -> None:
    """A word box's centre, in screen pixels, is where a person would press."""
    built = resolver(ax=[], picture_frame=frame())

    found = asyncio.run(built.find("the Export button"))

    assert found is not None and found.via == "picture"
