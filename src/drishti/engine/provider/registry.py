"""Which adapter serves a provider spec, and how to build it.

A spec is `vendor:model`, the same shape the rest of the tree uses. Building
one never reads an env var for a key directly: the config object owns that, so
a key chosen with `--key-env` or a config file reaches the adapter here too.

`DRISHTI_PROVIDERS=ours` hands provider creation to this package. Unset keeps
the vendored adapters, which is the default until our engine passes a real
desktop session. A vendor this package does not cover raises instead of
quietly falling back: a run must never claim to be ours when it is not.
"""

from __future__ import annotations

import os
from typing import Any

from .anthropic import AnthropicProvider
from .gemini import GeminiProvider
from .llamacpp import LlamaCppProvider
from .ollama import OllamaProvider
from .openai_compatible import OpenAICompatibleProvider as OpenAIProvider
from .openai_compatible import is_ollama

MODE_ENV = "DRISHTI_PROVIDERS"
MODE_OURS = "ours"

# vendor alias -> family served by one adapter in this package
FAMILIES: dict[str, str] = {
    "anthropic": "anthropic",
    "claude": "anthropic",
    "gemini": "gemini",
    "google": "gemini",
    "openai-compatible": "chat",
    # The local servers have adapters of their own: Ollama's native API answers
    # which tags exist, and a GGUF server is named by the file it loaded.
    "ollama": "ollama",
    "llamacpp": "llamacpp",
    "lmstudio": "chat",
    "vllm": "chat",
    "openrouter": "chat",
    "deepseek": "chat",
}

# Vendors the vendored tree serves that this package does not: a spec for one of
# these is an error when our layer is selected, not a silent fallback.
NOT_YET: tuple[str, ...] = (
    "openai",
    "openai-responses",
    "openai-realtime",
    "realtime",
    "gemini-live",
    "gemini-computer-use",
    "vercel",
    "chatgpt",
    "codex",
    "fake",
)


def split(spec: str) -> tuple[str, str]:
    """`openrouter:google/gemini-3.1-flash-lite` -> (vendor, model)."""
    vendor, _, rest = spec.partition(":")
    return vendor.strip().lower(), rest.strip()


def _api_key(config: Any, vendor: str) -> str | None:
    getter = getattr(config, "api_key", None)
    if callable(getter):
        value: str | None = getter(vendor)
        return value
    return None


def _base_url(config: Any, vendor: str) -> str:
    getter = getattr(config, "base_url", None)
    if callable(getter):
        url: str = getter(vendor)
        return url
    urls = getattr(config, "base_urls", None)
    if isinstance(urls, dict):
        return str(urls.get(vendor, "")).rstrip("/")
    return ""


def _reasoning_effort(config: Any) -> str:
    value = getattr(config, "reasoning_effort", "")
    return value if isinstance(value, str) else ""


def _ollama_think(model: str, config: Any) -> bool:
    getter = getattr(config, "ollama_think", None)
    return bool(getter(model)) if callable(getter) else False


def build(spec: str, config: Any = None) -> Any:
    """Build our adapter for `spec`. Raises for a vendor we do not serve yet."""
    vendor, model = split(spec)
    family = FAMILIES.get(vendor)
    if family is None:
        if vendor in NOT_YET:
            raise ValueError(
                f"our provider layer does not serve {vendor!r} yet; unset {MODE_ENV} to use the vendored adapter"
            )
        raise ValueError(f"unknown provider vendor {vendor!r}; known: {', '.join(sorted(FAMILIES))}")
    if not model and vendor != "llamacpp":  # llamacpp: the alias the loaded GGUF answers to
        raise ValueError(f"provider spec {spec!r} needs a model, e.g. {vendor}:<model>")
    key_vendor = (
        vendor if vendor in ("anthropic", "gemini", "google", "openrouter", "deepseek") else "openai-compatible"
    )
    if family == "anthropic":
        return AnthropicProvider(model, _api_key(config, "anthropic"), _base_url(config, "anthropic"))
    if family == "gemini":
        return GeminiProvider(model, _api_key(config, "gemini"), _base_url(config, "gemini"))
    if family == "ollama":
        return OllamaProvider(model, _base_url(config, "ollama"), think=_ollama_think(model, config))
    if family == "llamacpp":
        return LlamaCppProvider(model, _base_url(config, "llamacpp"))
    base = _base_url(config, vendor)
    return OpenAIProvider(
        model,
        _api_key(config, key_vendor),
        base,
        vendor=vendor,
        think_off=is_ollama(vendor, base) and not _ollama_think(model, config),
        reasoning_effort=_reasoning_effort(config)
        if vendor in ("openai-compatible", "ollama", "lmstudio", "vllm")
        else "",
    )


def mode() -> str:
    """Which provider layer is selected: `ours` or `vendored`."""
    value = os.environ.get(MODE_ENV, "").strip().lower()
    return MODE_OURS if value == MODE_OURS else "vendored"


def provider_from_env(spec: str, config: Any = None) -> Any:
    """Our adapter when this process selected ours, else None (vendored default)."""
    if mode() != MODE_OURS:
        return None
    return build(spec, config)
