"""The speech-agent lane: one always-on realtime session that acts for the user.

This is not `drishti/live.py`. That module is the push-to-talk loop the user
feels - hold the key, talk, let go, see the pill, watch the tasks run - and it is
what `drishti live` runs. This package is the other lane: a persistent session
with a multimodal realtime model (Gemini Live, OpenAI Realtime, Qwen Omni, or the
scripted backend for benches), where audio and screen frames stream in and tool
calls stream out, and `LiveAgent` turns those calls into line commands. The two
are separate on purpose and neither imports the other.

Everything in it is ours now: `base` (types, prices, the PCM resampler), `fake`
(the scripted backend the offline benches drive the loop through), `resolve` (the
element and coordinate resolver), `openai` and `gemini` and `qwen` (the realtime
backends) and `agent` (the tool-call loop and the prompt).
"""

from __future__ import annotations

import importlib
from typing import Any

from drishti.config import split_spec
from .agent import LIVE_PROMPT, TOOLS, LiveAgent
from .base import PRICES, LiveBackend, LiveEvent, Usage
from .resolve import Found, ProviderGrounder, Resolver, match_ax

__all__ = [
    "LIVE_PROMPT",
    "TOOLS",
    "LiveAgent",
    "LiveBackend",
    "LiveEvent",
    "Usage",
    "PRICES",
    "Found",
    "ProviderGrounder",
    "Resolver",
    "match_ax",
    "make_backend",
    "DEFAULT_LIVE",
]

DEFAULT_LIVE = "gemini-live:gemini-4-live"
LIVE_VENDORS = {
    "gemini-live": "gemini",
    "gemini": "gemini",
    "openai-realtime": "openai",
    "realtime": "openai",
    "openai": "openai",
    "qwen": "qwen",
    "qwen-omni": "qwen",
    "dashscope": "qwen",
    "fake": "fake",
}


def make_backend(spec: str | None, config: Any, **kw: Any) -> LiveBackend:
    vendor, model = split_spec(spec or DEFAULT_LIVE)
    mod = LIVE_VENDORS.get(vendor)
    if mod is None:
        raise ValueError(f"unknown live provider {vendor!r}; known: {', '.join(sorted(LIVE_VENDORS))}")
    module = importlib.import_module(f"{__name__}.{mod}")
    backend: LiveBackend = module.create(model, config, **kw)
    return backend
