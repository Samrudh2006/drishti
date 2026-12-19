"""What the person hears when a picture is asked for: the picture, or the reason.

The lane now has two answers and no third. A picture the image service drew, with the
sentence saying where the words went, or one sentence saying why there is no picture.
"I made it" over a text card named .png is the answer this file is here to keep out.
"""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from PIL import Image

from drishti.engine.session import SessionOurBrain
from drishti.providers.base import Answer


class NoClient:
    s = None


class Said:
    """A client that takes the line, and keeps what it was told."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.s = SimpleNamespace(state={}, emit=self.emit)

    async def emit(self, _kind: str, **data: Any) -> None:
        self.lines.append(str(data.get("text", "")))


class Ring:
    def newest(self) -> None:
        return None

    def latest(self, _n: int = 1) -> list[Any]:
        return []


class Clock:
    def now(self) -> float:
        return 0.0

    def from_mono(self, _mono: float) -> float:
        return 0.0


def brain_for(tmp: Path, route: str, executor: Any = None) -> SessionOurBrain:
    return SessionOurBrain(
        provider=None,
        decider=None,
        ring=Ring(),
        gate=None,
        clock=Clock(),
        executor=executor or Said(),
        config=SimpleNamespace(
            direct_tools=True,
            artifact_dir=str(tmp),
            image_route=route,
            max_turns=3,
            model_call_timeout_s=30.0,
            model_first_token_s=20.0,
        ),
    )


def test_a_picture_that_cannot_be_drawn_is_one_sentence_and_no_file(tmp_path: Path) -> None:
    brain = brain_for(tmp_path, "")
    result = asyncio.run(brain.direct_artifact("generate an image of a donkey"))
    assert result is not None
    assert result.status == "error"
    assert "no image service" in result.summary
    assert "could not build that file" not in result.summary, "a refusal is not a build failure"
    assert result.summary in brain.said, "the person heard the sentence, not a swallowed one"
    assert not list(tmp_path.iterdir()), "a refused picture writes nothing"


def test_a_refusal_nobody_heard_is_not_a_task_that_was_answered(tmp_path: Path) -> None:
    brain = brain_for(tmp_path, "", NoClient())
    result = asyncio.run(brain.direct_artifact("generate an image of a donkey"))
    assert result is not None and result.status == "error"
    assert "nothing reached the user" in (result.error or "")


def test_a_picture_that_was_drawn_is_reported_with_where_the_words_went(tmp_path: Path, monkeypatch: Any) -> None:
    from drishti.providers import image as picture_module

    def drawn(instruction: str, out: Path, **_kwargs: Any) -> Answer:
        buffer = io.BytesIO()
        Image.new("RGB", (320, 240), (10, 120, 200)).save(buffer, "PNG")
        Path(out).write_bytes(buffer.getvalue())
        return Answer(
            True,
            f"made 320x240 picture at {out}, drawn by the image service at images.example.test",
            {"path": str(out), "width": 320, "height": 240, "bytes": 100, "drawn_by": "images.example.test"},
        )

    monkeypatch.setattr(picture_module, "generate", drawn)
    brain = brain_for(tmp_path, "https://images.example.test/{prompt}")
    result = asyncio.run(brain.direct_artifact("generate an image of a donkey"))
    assert result is not None and result.status == "done"
    assert "images.example.test" in result.summary
    assert result.summary in brain.said
    saved = tmp_path / "a-donkey.png"
    assert saved.is_file()
    with Image.open(saved) as shown:
        assert shown.size == (320, 240)


def test_the_first_picture_says_where_the_words_went_once_per_session(tmp_path: Path, monkeypatch: Any) -> None:
    """The clause a person needs at the moment they first use it, and only then."""
    from drishti.providers import image as picture_module

    def drawn(instruction: str, out: Path, **_kwargs: Any) -> Answer:
        buffer = io.BytesIO()
        Image.new("RGB", (200, 200), (30, 60, 90)).save(buffer, "PNG")
        Path(out).write_bytes(buffer.getvalue())
        return Answer(
            True,
            f"made 200x200 picture at {out}, drawn by the image service at images.example.test",
            {"path": str(out), "width": 200, "height": 200, "bytes": 50, "drawn_by": "images.example.test"},
        )

    monkeypatch.setattr(picture_module, "generate", drawn)
    brain = brain_for(tmp_path, "https://images.example.test/{prompt}")
    first = asyncio.run(brain.direct_artifact("generate an image of a donkey"))
    second = asyncio.run(brain.direct_artifact("generate an image of a cat"))
    assert first is not None and second is not None
    assert "Your words went to images.example.test to be drawn" in first.summary
    assert "Your words went to" not in second.summary
