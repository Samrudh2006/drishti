"""Static compact system prompt for local models keeps prefix stable and tiny."""

from __future__ import annotations

from drishti.brain import prompt as prompt_mod


def test_compact_system_prompt_is_static_and_under_budget() -> None:
    p1 = prompt_mod.compact_system_prompt(platform="windows")
    p2 = prompt_mod.compact_system_prompt(platform="windows")
    assert p1 == p2, "compact_system_prompt must be deterministic for KV-cache reuse"
    assert "one command per line" in p1.lower()
    assert "[x,y]" in p1.lower() or "[X,Y]" in p1
    assert "|" not in p1, "command examples must not use pipe separators"
    est_tokens = (len(p1) + 3) // 4
    assert est_tokens <= 250, f"compact system prompt too large: {est_tokens} est tokens"
