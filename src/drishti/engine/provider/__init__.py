"""Model providers: "vendor:model" -> an adapter, imported only when asked for.

A spec names a vendor and a model (`gemini:gemini-4-flash`, `ollama:qwen3-vl:8b`,
`llamacpp:local`). The two local servers keep their own adapters: Ollama over its
native `/api/chat`, which can also say which tags are pulled, and llama.cpp's
llama-server over the chat shape a GGUF file is served with.
`get_provider` is the one place the tree turns a spec into an adapter, and the
import is lazy, so a machine with no Gemini key never loads the Gemini module.

Each vendor module exposes `create(model, config)`, or failing that a class whose
name ends in `Provider`; `instantiate` is the one rule for both, so a module can
be added without touching this file.
"""

from __future__ import annotations

import importlib
import inspect
from typing import Any, cast

from drishti.config import Config, split_spec

from .base import Frame, Message, Provider, ProviderError, StreamTiming, ToolSpec

__all__ = ["get_provider", "VENDORS", "Provider", "Message", "Frame", "ToolSpec", "StreamTiming", "ProviderError"]

# vendor alias -> module name in this package
VENDORS: dict[str, str] = {
    "openai": "openai_responses",
    "openai-responses": "openai_responses",
    "openai-realtime": "openai_realtime",
    "realtime": "openai_realtime",
    "anthropic": "anthropic",
    "claude": "anthropic",
    "gemini": "gemini",
    "google": "gemini",
    "gemini-live": "gemini_live",
    "gemini-computer-use": "gemini_computer_use",
    "openrouter": "openrouter",
    # Groq speaks the OpenAI chat-completions shape, so it rides the compatible
    # adapter with its own base URL and key (config: DEFAULT_BASE_URLS,
    # DEFAULT_KEY_ENVS). Without this entry the vendor was known to the config layer
    # and unknown to the factory, so a `groq:` spec raised "unknown provider vendor"
    # at task start and reached the client as "Invalid event or busy session" with no
    # model call at all.
    "groq": "openai_compatible",
    "deepseek": "deepseek",
    "vercel": "vercel",
    "openai-compatible": "openai_compatible",
    "ollama": "ollama",
    "llamacpp": "llamacpp",
    "llama.cpp": "llamacpp",
    "llama-cpp": "llamacpp",
    "lmstudio": "openai_compatible",
    "vllm": "openai_compatible",
    "chatgpt": "chatgpt",
    "codex": "chatgpt",
    "fake": "fake",
    # The first run's demo: a scripted model with no key and no network, so a stranger
    # can see the pipeline work before configuring anything. Same adapter as `fake`,
    # named differently because the label a person reads must say what it is.
    "demo": "fake",
}


def instantiate(module: Any, suffix: str, rest: str, config: Config, **extra: Any) -> Any:
    """Call `module.create(rest, config)`, or fall back to a `*<suffix>` class."""
    create = getattr(module, "create", None)
    if callable(create):
        return create(rest, config, **extra) if extra else create(rest, config)
    for _, cls in inspect.getmembers(module, inspect.isclass):
        if cls.__module__ == module.__name__ and cls.__name__.endswith(suffix):
            params = inspect.signature(cls).parameters
            kwargs: dict[str, Any] = {}
            if "model" in params:
                kwargs["model"] = rest
            if "config" in params:
                kwargs["config"] = config
            kwargs.update({k: v for k, v in extra.items() if k in params})
            return cls(**kwargs)
    raise ValueError(f"{module.__name__} has no create() or *{suffix} class")


DEFAULT_MODELS: dict[str, str] = {
    # The one Groq model this product has actually called: five real calls on this
    # spec proved it. Speech to text and text to speech have no default on purpose -
    # whisper large v3 turbo and Orpheus were the design's picks and neither has been
    # called here, and Orpheus is where the Telugu gap lives. Naming either explicitly
    # still resolves; a first-run default must not be a model nobody has called.
    "groq": "qwen/qwen3.8-27b",
}


def get_provider(spec: str, config: Config | None = None) -> Provider:
    """The adapter for `spec`. Raises for a vendor we do not serve, by name.

    Offline is enforced here rather than in each caller, because this is the one
    place a spec becomes a provider: a planning brain, a screen question, a
    decider and an artifact lane all arrive through this door, and none of them
    can hand a frame or a sentence to a hosted vendor while `offline` is on.
    """
    config = config or Config()
    from drishti import offline
    from drishti.engine.provider import _http

    # One door for every adapter, so this is the one place the configured read timeout
    # reaches the HTTP layer. Without it a slow local model is killed by a constant in
    # `_http.py` while the config's own deadline is enforced above it and never fires.
    _http.set_read_timeout(getattr(config, "model_call_timeout_s", None))

    if offline.on(config) and not offline.is_local(spec, config):
        raise ValueError(offline.refused(spec))
    vendor, model = split_spec(spec)
    mod_name = VENDORS.get(vendor)
    if mod_name is None:
        raise ValueError(f"unknown provider vendor {vendor!r}; known: {', '.join(sorted(VENDORS))}")
    # fake, chatgpt (= Codex's default model) and llamacpp (the alias the loaded GGUF
    # answers to) have a model without one being written in the spec.
    if not model:
        # A vendor with a default the product has actually called gets it, and the spec
        # is rewritten so everything downstream sees a spec with a model in it.
        model = DEFAULT_MODELS.get(vendor, "")
        if model:
            spec = f"{vendor}:{model}"
    if not model and vendor not in ("fake", "chatgpt", "codex", "llamacpp", "llama.cpp", "llama-cpp"):
        raise ValueError(f"provider spec {spec!r} needs a model, e.g. {vendor}:<model>")
    try:
        module = importlib.import_module(f"{__name__}.{mod_name}")
    except ModuleNotFoundError as exc:
        raise ValueError(f"provider {vendor!r} is not available in this build ({exc.name})") from exc
    extra = {"vendor": vendor} if mod_name == "openai_compatible" else {}
    return cast(Provider, instantiate(module, "Provider", model, config, **extra))
