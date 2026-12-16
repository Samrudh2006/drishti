"""Our provider layer: one text stream per request, no vendor SDKs.

`registry.provider_from_env` is the seam the tree calls; `wire` owns the HTTP,
the SSE parsing, the timing marks and the key scrubbing; one module per wire
format sits between them.
"""

from __future__ import annotations

from .anthropic import AnthropicProvider
from .gemini import GeminiProvider
from .openai import OpenAIProvider
from .registry import FAMILIES, MODE_ENV, NOT_YET, build, mode, provider_from_env, split
from .wire import MARK, ProviderError, StreamTiming, close_clients, scrub

__all__ = [
    "AnthropicProvider",
    "FAMILIES",
    "GeminiProvider",
    "MARK",
    "MODE_ENV",
    "NOT_YET",
    "OpenAIProvider",
    "ProviderError",
    "StreamTiming",
    "build",
    "close_clients",
    "mode",
    "provider_from_env",
    "scrub",
    "split",
]
