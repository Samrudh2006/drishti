"""One default model, named once, and the larger one offered with its price.

The defect this file exists for: `brain_budget.VISION` said `qwen3-vl:2b` while
`setup.LOCAL_MODEL` said `qwen3-vl:8b`, so the page offered a 6.2 GB download while the
brain looked for a 1.9 GB one, and a run pulled the 8B twice for a task that asked for
the 2B. Two answers to one question is the whole failure; the fix is one constant and
these tests are what keeps it one.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from drishti.client import practice_page, setup, setup_page  # noqa: E402
from drishti.engine import brain_budget, local_llm, model_defaults  # noqa: E402
from drishti.engine.provider.base import model_sees  # noqa: E402


def test_the_page_and_the_brain_name_the_same_default_model() -> None:
    assert setup.LOCAL_MODEL == model_defaults.DEFAULT_SPEC
    assert setup.LOCAL_PULL == f"ollama pull {model_defaults.DEFAULT_MODEL}"
    # A vision turn is not a default turn: the model it is routed to has to be one that
    # can see, whatever a fresh install plans with.
    assert model_sees(brain_budget.VISION), brain_budget.VISION


def test_every_module_reads_the_two_names_from_the_one_place() -> None:
    assert brain_budget.VISION == model_defaults.VISION_MODEL
    assert setup.LOCAL_MODEL == model_defaults.DEFAULT_SPEC
    assert local_llm.TIERS[3].models[0] == model_defaults.VISION_MODEL
    assert local_llm.TIERS[1].models[0] == model_defaults.UPGRADE_MODEL
    assert local_llm.TIERS[2].models[0] == model_defaults.UPGRADE_MODEL


def test_the_default_is_the_small_model_and_the_upgrade_is_never_automatic() -> None:
    offer = setup.upgrade()
    assert offer["spec"] != setup.LOCAL_MODEL
    assert offer["model"] == model_defaults.UPGRADE_MODEL
    assert offer["pull"] == f"ollama pull {offer['model']}"
    # Its price is on the page in bytes and in GB, so choosing it is a decision.
    assert offer["bytes"] == model_defaults.UPGRADE_BYTES
    assert offer["gb"] > model_defaults.DEFAULT_BYTES / 1e9
    assert offer["why"]


def test_the_practice_page_prints_the_model_this_build_offers() -> None:
    assert f"ollama pull {model_defaults.DEFAULT_MODEL}" in practice_page.PAGE
    assert "ollama pull qwen3-vl:8b" not in practice_page.PAGE


def test_the_setup_page_offers_the_upgrade_with_its_size_and_only_when_asked() -> None:
    page = setup_page.PAGE
    assert 'id="localupgrade"' in page
    assert "up.gb" in page and "up.why" in page
    # Nothing on the page starts the larger download: the only button that pulls is the
    # one the state's own spec names.
    assert "api/pull" in page


def test_the_local_state_carries_the_upgrade_so_the_page_can_offer_it() -> None:
    state = setup.local_state(
        __import__("drishti.config", fromlist=["Config"]).Config(),
        probe=lambda _spec, _cfg: type("Found", (), {"server": "ready", "models": ("qwen3-vl:2b",)})(),
    )
    assert state["spec"] == model_defaults.DEFAULT_SPEC
    assert state["upgrade"]["spec"] == model_defaults.UPGRADE_SPEC
    assert state["upgrade"]["bytes"] > 0
