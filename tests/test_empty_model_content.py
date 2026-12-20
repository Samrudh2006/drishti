"""Empty model content must fail loudly with a named error, never silently no-op."""

from __future__ import annotations

import pytest

from drishti.engine.commands import EmptyModelContent, require_non_empty_content


def test_empty_string_raises_named_failure() -> None:
    with pytest.raises(EmptyModelContent, match="empty content"):
        require_non_empty_content("", provider="ollama:qwen3-vl:2b")


def test_whitespace_only_raises_named_failure() -> None:
    with pytest.raises(EmptyModelContent, match="empty content"):
        require_non_empty_content("   \n\t  ", provider="ollama:qwen3-vl:2b")


def test_non_empty_content_passes_through() -> None:
    out = require_non_empty_content('click 509 470\ntype "hello"', provider="ollama:qwen2.5:1.5b")
    assert out == 'click 509 470\ntype "hello"'
