"""The real-model harness must hand the brain the key the brain actually reads.

The stock benchmark scrubs every model key on purpose. The real-model variant puts
back only the names it lists, so a vendor whose key the brain reads under a different
name is served a brain with no key at all: the run then produces zero model calls,
which is a harness fault that reads like a product result.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_real.py"


def _module():
    spec = importlib.util.spec_from_file_location("benchmark_real_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_groq_key_the_brain_reads_is_handed_over(monkeypatch, tmp_path: Path) -> None:
    module = _module()
    monkeypatch.setenv("GROQ_API_KEY", "stub-key-not-a-secret")
    env = module.runnable_env(tmp_path, "")
    assert env.get("GROQ_API_KEY") == "stub-key-not-a-secret", (
        "the brain reads its Groq key from GROQ_API_KEY (config.py), so a harness that does not "
        "hand it over serves a brain with no key and the run measures nothing"
    )


def test_a_key_the_brain_does_not_read_is_still_scrubbed(monkeypatch, tmp_path: Path) -> None:
    module = _module()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "stub-not-a-secret")
    env = module.runnable_env(tmp_path, "")
    assert "ANTHROPIC_API_KEY" not in env, (
        "forwarding every key in the environment is not the fix: the harness hands over the "
        "names the brain reads, and nothing else"
    )
