"""Which adapter serves a spec, and what happens when it cannot.

A wrong answer here sends a key, or a screen frame, to the wrong vendor, so each
refusal is asserted with the sentence it gives the user.
"""

from __future__ import annotations

import pytest

from drishti.engine.provider import registry


def test_a_spec_splits_into_vendor_and_model() -> None:
    assert registry.split("openrouter:google/gemini-3.1-flash-lite") == (
        "openrouter",
        "google/gemini-3.1-flash-lite",
    )
    assert registry.split("  OLLAMA:qwen2.5-vl  ") == ("ollama", "qwen2.5-vl")


def test_a_vendor_this_layer_does_not_serve_says_so_and_names_the_way_back() -> None:
    with pytest.raises(ValueError) as caught:
        registry.build("openai:gpt-6-luna")
    message = str(caught.value)
    assert "does not serve 'openai' yet" in message
    assert registry.MODE_ENV in message


def test_a_vendor_nobody_serves_lists_the_ones_that_exist() -> None:
    with pytest.raises(ValueError) as caught:
        registry.build("bogus:x")
    assert "unknown provider vendor 'bogus'" in str(caught.value)
    assert "openrouter" in str(caught.value)


def test_a_spec_without_a_model_is_refused_with_an_example() -> None:
    with pytest.raises(ValueError) as caught:
        registry.build("openrouter:")
    assert "needs a model" in str(caught.value)


def test_the_layer_is_vendored_unless_the_environment_selects_ours(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(registry.MODE_ENV, raising=False)
    assert registry.mode() == "vendored"
    assert registry.provider_from_env("openrouter:google/gemini-3.1-flash-lite") is None
    monkeypatch.setenv(registry.MODE_ENV, "ours")
    assert registry.mode() == registry.MODE_OURS


def test_building_our_openrouter_adapter_keeps_the_model_it_was_given() -> None:
    provider = registry.build("openrouter:google/gemini-3.1-flash-lite")
    assert "google/gemini-3.1-flash-lite" in str(getattr(provider, "name", "")) or "gemini" in str(
        getattr(provider, "model", "")
    )
