"""First-run hardware model selection never picks a thinking model on 8 GB / no-GPU laptops."""

from __future__ import annotations

from drishti.client import setup
from drishti.engine import model_defaults


def test_laptop_8gb_no_gpu_gets_non_thinking_model() -> None:
    spec, why = setup.pick_local_model_for_hardware(ram_gb=7.81, vram_gb=0.0)
    assert spec == model_defaults.DEFAULT_SPEC == "ollama:qwen2.5:1.5b"
    assert not setup.is_thinking_model(spec)
    assert "no dedicated gpu" in why.lower()


def test_thinking_model_families_detected() -> None:
    assert setup.is_thinking_model("ollama:qwen3-vl:2b") is True
    assert setup.is_thinking_model("ollama:qwen3-vl:8b") is True
    assert setup.is_thinking_model("ollama:qwen2.5:1.5b") is False


def test_big_gpu_machine_may_offer_upgrade_model() -> None:
    spec, _why = setup.pick_local_model_for_hardware(ram_gb=32.0, vram_gb=12.0)
    assert spec == model_defaults.UPGRADE_SPEC
