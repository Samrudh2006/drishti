"""BrainLoop must route compact turns through vision_tier.choose_tier."""

from __future__ import annotations

from pathlib import Path

LOOP = Path(__file__).resolve().parents[1] / "src" / "drishti" / "brain" / "loop.py"


def test_loop_calls_vision_tier_choose_tier() -> None:
    text = LOOP.read_text(encoding="utf-8")
    assert "choose_tier(" in text, "brain/loop.py never calls vision_tier.choose_tier"
