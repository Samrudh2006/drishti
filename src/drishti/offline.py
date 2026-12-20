"""Offline: a state where nothing this machine runs sends a byte off it.

`offline = true` (or `DRISHTI_OFFLINE=1`) is a promise with three parts, and each
one is enforced where it can actually be broken rather than described:

* **No hosted model.** `get_provider` refuses a spec whose vendor serves someone
  else's computer, so a request cannot be built at all, whoever asks for it: a
  planning brain, a screen question, a decider, an artifact lane.
* **The local model, or a sentence.** The planning brain uses the model named in
  `local_llm`, and when none is named it uses the one this machine can run
  (`local_llm.suggest`). There is no hosted fallback behind it, because a
  fallback in offline mode is the thing the person turned off.
* **Named refusals for network features.** The catalog, the free-model list, the
  update check, the YouTube resolver, the image route, the phone tunnel and the
  on-device speech download each answer with a sentence that names the feature and
  the reason. "Network unavailable" is not a sentence a person can act on; "the
  YouTube search needs the network, and this machine is set to offline" is.

A loopback address is this machine. The two local servers (`ollama`, `llamacpp`)
and an OpenAI-compatible server whose base URL is loopback are allowed; everything
else is refused, including the `chatgpt:` provider, which runs a local CLI but
reaches OpenAI.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from drishti.config import Config, split_spec

__all__ = [
    "LOCAL_VENDORS",
    "LOOPBACK_VENDORS",
    "feature_refused",
    "is_local",
    "on",
    "refused",
    "spec_for",
]

# Vendors whose server is on this machine by definition.
LOCAL_VENDORS: frozenset[str] = frozenset({"ollama", "llamacpp", "llama.cpp", "llama-cpp", "fake", "demo"})

# Vendors that may be either: allowed only when their base URL is loopback.
LOOPBACK_VENDORS: frozenset[str] = frozenset({"openai-compatible", "lmstudio", "vllm"})


def on(config: Config | None) -> bool:
    """Whether this config is set to offline."""
    return bool(getattr(config, "offline", False)) if config is not None else False


def _loopback_host(url: str) -> bool:
    """True for a URL whose host is this machine. An empty or unreadable URL is not."""
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return False
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback


def is_local(spec: str, config: Config | None) -> bool:
    """Whether `spec` runs on this machine: a local server, or a loopback one."""
    vendor, _model = split_spec(spec)
    if vendor in LOCAL_VENDORS:
        return True
    if vendor in LOOPBACK_VENDORS and config is not None:
        try:
            return _loopback_host(config.base_url_unchecked(vendor))
        except ValueError:
            return False
    return False


def refused(spec: str) -> str:
    """The sentence for a hosted model asked for while offline. Names both ways out."""
    from .engine.model_defaults import DEFAULT_SPEC

    vendor, model = split_spec(spec)
    shown = f"{vendor}:{model}" if model else vendor
    return (
        f"{shown} is a hosted model, and this machine is set to offline (offline = true), "
        "so no request was sent and nothing left this machine. Set offline = false to allow it, "
        f'or name a model on this machine: local_llm = "{DEFAULT_SPEC}".'
    )


def feature_refused(feature: str, what: str) -> str:
    """The sentence for a feature that is only a call to somebody else's server.

    `feature` is the thing a person asked for ("the YouTube search", "the update
    check") and `what` is where it would have gone ("the network", "GitHub").
    """
    return (
        f"{feature} needs {what}, and this machine is set to offline (offline = true), "
        "so it was not asked. Set offline = false to allow it."
    )


def spec_for(config: Config) -> tuple[str, str]:
    """The model an offline planning brain uses, and the sentence explaining it.

    The person's own `local_llm` wins. Otherwise the model this machine can run is
    named by `local_llm.suggest`, which measures the GPU and picks a tier; the
    sentence says that is what happened, because a model chosen for someone is a
    decision they should be able to see and change.
    """
    named = str(getattr(config, "local_llm", "") or "").strip()
    if named:
        return named, ""
    from drishti.engine import local_llm

    suggestion = local_llm.suggest(config)
    sentence = (
        f"Offline is on, so the model on this machine answers: {suggestion.spec}. "
        'Set local_llm in config.toml to choose a different one.'
    )
    return suggestion.spec, sentence
