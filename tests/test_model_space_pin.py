"""Which coordinate space a model writes in, pinned name by name.

The table is a convention, not a guess: getting it wrong puts every click at the
wrong place on the screen and looks like a model failure instead of ours. These
names are pinned so a change to the pattern has to change a test.
"""

import pytest

from drishti.engine.commands import NORM1000, PIXELS, model_space


@pytest.mark.parametrize(
    "model",
    [
        "qwen/qwen3.8-27b",
        "qwen3.8-27b",
        "ollama/qwen3.8-27b",
        "qwen/qwen2.5-vl-7b",
        "openai/gpt-6-luna",
        "meta/llama-4-70b",
    ],
)
def test_pixels_for_everything_that_is_not_a_grid_model(model: str) -> None:
    assert model_space(model) == PIXELS


@pytest.mark.parametrize(
    "model",
    [
        "qwen3-vl:8b",
        "qwen/qwen3-vl-30b",
        "Qwen/Qwen3-VL-8B",
        "google/gemini-3.1-flash-lite",
    ],
)
def test_the_grid_is_only_for_the_names_trained_on_it(model: str) -> None:
    assert model_space(model) == NORM1000


def test_a_qwen_name_that_is_not_qwen3_vl_stays_in_pixels() -> None:
    """The near-miss: "qwen3.8-27b" must not be read as a vision model."""
    assert model_space("qwen/qwen3.8-27b") == PIXELS
    assert model_space("qwen3.8-27b") != NORM1000
