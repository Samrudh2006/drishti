"""Only free models, only ones that can see a screen, and nothing that can bill."""

from __future__ import annotations

import pytest

from drishti.free_models import FREE_VISION_MODELS, config_block, pick, vision_model_ids


def test_every_listed_model_is_free_and_sees_images() -> None:
    for model in FREE_VISION_MODELS:
        assert model.id.endswith(":free"), model.id
        assert model.sees_images, model.id


def test_default_pick_is_a_free_vision_model() -> None:
    chosen = pick()
    assert chosen.endswith(":free")
    assert chosen in vision_model_ids()


def test_paid_model_ids_are_refused() -> None:
    for paid in ("openai/gpt-4o", "anthropic/claude-sonnet-4", "google/gemini-2.5-pro"):
        with pytest.raises(ValueError):
            pick(paid)


def test_unknown_free_id_is_refused() -> None:
    with pytest.raises(ValueError):
        pick("someone/not-in-our-list:free")


def test_config_block_never_offers_a_paid_fallback() -> None:
    block = config_block()
    values = {}
    for line in block.splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"')
    assert values["brain"].startswith("openrouter:")
    assert values["brain"].split("openrouter:", 1)[1].endswith(":free")
    assert values["on_rate_limit"] == "fallback"
    assert values["fallback"].startswith("ollama:")
