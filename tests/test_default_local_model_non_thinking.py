"""Fresh installs default to a non-thinking text model for text/element turns."""

from __future__ import annotations

from drishti import offline
from drishti.engine import model_defaults


def test_default_local_model_is_non_thinking_text_model() -> None:
    assert model_defaults.DEFAULT_MODEL == "qwen2.5:1.5b"
    assert model_defaults.DEFAULT_SPEC == "ollama:qwen2.5:1.5b"
    assert model_defaults.DEFAULT_BYTES == 986_061_892


def test_vision_model_is_preserved_for_on_demand_fallback() -> None:
    assert model_defaults.VISION_MODEL == "qwen3-vl:2b"
    assert model_defaults.VISION_SPEC == "ollama:qwen3-vl:2b"


def test_offline_refusal_names_current_default_model() -> None:
    msg = offline.refused("openrouter:google/gemini-3.1-flash-lite")
    assert model_defaults.DEFAULT_SPEC in msg
