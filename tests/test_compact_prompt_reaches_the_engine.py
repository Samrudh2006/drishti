"""A small local model answering on its own reads the compact prompt, and nothing else does.

`compact_system_prompt()` arrived with the local-model switch and was measured on a real
laptop: `qwen2.5:1.5b` went from 2,619 prompt tokens and an 88 s cold `prompt_eval` to
319 tokens and 7 s (`docs/real-laptop-evidence.md`). Nothing in the engine called it -
every turn, local or hosted, was sent the full planner prompt, so the lane that was
measured was not the lane that shipped. These tests pin the call site: the engine that
runs a live session sends the compact prompt exactly when a local model is the planner
with nothing behind it, and the full prompt otherwise.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from drishti.brain.loop import BrainConfig
from drishti.brain.prompt import compact_system_prompt
from drishti.config import Config
from drishti.engine import local_llm
from drishti.engine.session import SessionOurBrain


def engine(**kwargs: Any) -> SessionOurBrain:
    return SessionOurBrain(
        provider=None,
        decider=None,
        ring=None,
        executor=None,
        gate=None,
        clock=None,
        **kwargs,
    )


def frame() -> SimpleNamespace:
    return SimpleNamespace(
        meta={"app": "Notepad"},
        jpeg=b"",
        width=100,
        height=100,
        t=0.0,
        at_ms=0,
        display=SimpleNamespace(display_id=1, width_pt=100, height_pt=100),
    )


def test_a_local_model_answering_alone_is_sent_the_compact_prompt() -> None:
    brain = engine(config=BrainConfig(compact_prompt=True, platform="windows"))
    system = str(brain._messages(frame(), "type hello", [])[0].content)
    assert system == compact_system_prompt("windows"), (
        "the engine that runs a live session ignored compact_prompt and sent the full prompt"
    )
    assert "Never send, delete, buy or submit without clear user request." in system


def test_a_hosted_turn_still_gets_the_full_prompt() -> None:
    brain = engine(config=BrainConfig(platform="windows"))
    system = str(brain._messages(frame(), "type hello", [])[0].content)
    compact = compact_system_prompt("windows")
    assert system != compact, "a hosted turn was handed the compact prompt"
    assert len(system) > 4 * len(compact), (
        "the full prompt is not the one being sent: the compact prompt names four verbs, "
        "and a hosted model is entitled to the rest"
    )


def test_offline_is_a_local_model_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    assert local_llm.answers_alone(Config(offline=True)) is True


def test_no_key_for_the_hosted_provider_leaves_the_local_model_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    config = Config(local_llm="ollama:qwen2.5:1.5b")
    assert local_llm.answers_alone(config) is True


def test_a_hosted_key_keeps_the_full_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    config = Config(local_llm="ollama:qwen2.5:1.5b")
    assert local_llm.answers_alone(config) is False, (
        "the local model hands the turn over to the hosted provider, so the hosted "
        "provider must not be given a prompt that names four verbs"
    )


def test_a_mid_or_large_local_model_keeps_the_full_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert local_llm.answers_alone(Config(local_llm="ollama:qwen3-vl:32b", local_tier="large")) is False
