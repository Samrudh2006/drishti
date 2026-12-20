"""The setup page must say what the client does, and what the brain would do.

The page is the on-ramp: it is the only place a person learns the hotkey and whether
this machine can think. Two facts on it are written twice - the hotkey here and in the
client's own chord handler, the model row here and the planner's own choice - and two
places that must agree is the bug patch 5 fixed in the .bat files. These tests pin both
to the one source, so they cannot drift apart again.

Read as a person on 20 December 2026 with the page rendered: the hotkey row said
"Ctrl + Alt + Space", and the model row said "your local model: qwen3-vl:2b" when Ollama
was serving one and "no model yet / no key in the environment, and no local server
answered" when it was not. Both were true. These tests keep them true.
"""

from __future__ import annotations

import pytest

from drishti.client import hotkey, setup, setup_page
from drishti.config import Config


def test_the_page_shows_the_hotkey_the_client_registers() -> None:
    """One hotkey, written once: the page's label and the client's chord must agree."""
    label = " + ".join(setup.HOTKEY_KEYS)
    assert label in setup_page.PAGE, f"the page no longer shows {label!r}, which is what the client registers"
    chord = hotkey.HotkeyState(lambda: None, lambda: None)
    for vk in (hotkey.VK_CONTROL, hotkey.VK_MENU, hotkey.VK_SPACE):
        chord.key_down(vk)
    assert chord.chord, "the client's chord is not Control+Alt+Space any more, so the page is now wrong"


def _no_server(_spec: str, _cfg: Config) -> object:
    raise OSError("connection refused")


def test_the_model_row_says_no_model_when_there_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """The not-reachable case: the row must not claim a model the planner cannot use."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    cfg = Config()
    cfg.local_llm = ""
    model = setup.detect(cfg, probe=_no_server)
    assert model.kind == "none"
    assert model.label == "no model yet"
    assert "no key in the environment" in model.detail


def test_the_model_row_says_key_set_when_a_key_is(monkeypatch: pytest.MonkeyPatch) -> None:
    """The reachable case: a key in the environment is reported as the planner sees it."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-not-used")
    cfg = Config()
    cfg.local_llm = ""
    model = setup.detect(cfg, probe=_no_server)
    assert model.kind == "key"
    assert model.label == "OpenRouter key set"
    assert "a key is set" in model.detail
