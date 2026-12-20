"""Vision tier runs on demand only: empty useful UIA tree or failed verification."""

from __future__ import annotations

from drishti.engine import model_defaults
from drishti.engine.vision_tier import choose_tier, needs_vision


def test_text_tier_is_default_when_uia_elements_exist() -> None:
    assert needs_vision(useful_elements=9, verification_failed=False) is False
    choice = choose_tier(useful_elements=9, verification_failed=False)
    assert choice.use_vision is False
    assert choice.spec == model_defaults.DEFAULT_SPEC
    assert choice.send_screenshot is False


def test_vision_tier_triggers_when_no_useful_elements() -> None:
    assert needs_vision(useful_elements=0, verification_failed=False) is True
    choice = choose_tier(useful_elements=0, verification_failed=False)
    assert choice.use_vision is True
    assert choice.spec == model_defaults.VISION_SPEC
    assert choice.send_screenshot is True
    assert "no useful" in choice.reason.lower()


def test_vision_tier_triggers_after_failed_verification() -> None:
    assert needs_vision(useful_elements=9, verification_failed=True) is True
    choice = choose_tier(useful_elements=9, verification_failed=True)
    assert choice.use_vision is True
    assert choice.spec == model_defaults.VISION_SPEC
    assert choice.send_screenshot is True
    assert "verification" in choice.reason.lower()
