"""llama.cpp's llama-server: a GGUF file, served over the OpenAI chat shape.

`llama-server -m model.gguf` answers `/v1/chat/completions` and `/v1/models`, so
the streaming half of this adapter is the compatible one we already keep. What
is different is what a GGUF server needs and what it can tell us:

- no key, and the default is loopback (`127.0.0.1:8080`), because the model is
  on this machine and nothing about the request should leave it;
- the model name is the alias the server reports, so a spec may leave it out
  (`llamacpp:`) and the loaded file answers for it;
- `/props` names the GGUF that is actually loaded, which is what a person needs
  to see when the file they thought they started is not the one answering.

Nothing here downloads a GGUF or starts a server. A file is the person's to
choose; `served()` only asks what this one has loaded.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from .openai_compatible import OpenAICompatibleProvider

__all__ = ["LlamaCppProvider", "DEFAULT_BASE_URL", "loaded", "served", "create"]

DEFAULT_BASE_URL = "http://127.0.0.1:8080/v1"
# llama-server's own alias for the file it was started with, when a spec names none.
DEFAULT_MODEL = "local"


def _root(base_url: str) -> str:
    """The server root from a configured base URL: `/v1` is the API, not the root."""
    return base_url.strip().rstrip("/").removesuffix("/v1")


class LlamaCppProvider(OpenAICompatibleProvider):
    """One llama.cpp server, streamed with the chat shape it serves."""

    supports_images = True
    supports_audio_in = False
    vendor = "llamacpp"

    def __init__(self, model: str = DEFAULT_MODEL, base_url: str = DEFAULT_BASE_URL):
        super().__init__(model or DEFAULT_MODEL, None, base_url.rstrip("/") or DEFAULT_BASE_URL, vendor="llamacpp")

    def payload(self, messages: Any, images: Any, max_tokens: int) -> dict[str, Any]:
        """The request, with the line grammar attached.

        A GGUF this machine runs is usually small, and a small model asked for a line
        invents syntax: `click 2 375 right`, `move #2 375`, `press #2 right` - measured on
        the benchmark window, six of ten attempts. The grammar is generated from the
        engine's own verb table (`engine/linegrammar.py`), so the decoder cannot produce
        a line the parser refuses, and `say "..."` is in it so the model can still answer
        that it cannot see what was asked for.
        """
        from drishti.engine.linegrammar import GBNF, GBNF_ELEMENTS

        body = super().payload(messages, images, max_tokens)
        # `elements_only` is set by the engine for each turn, from the table that turn
        # carries: when the table has a named clickable control, the coordinate press
        # is not offered at all, because it is the line a small model writes wrong
        # while the name is right there in front of it.
        body["grammar"] = GBNF_ELEMENTS if getattr(self, "elements_only", False) else GBNF
        return body


@dataclass(frozen=True)
class Loaded:
    """What a llama-server says it has loaded. Empty fields are unknown, never guessed."""

    model_path: str = ""
    context: int | None = None

    def line(self) -> str:
        name = self.model_path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1] or "a model with no name in /props"
        context = f", {self.context} tokens of context" if self.context else ""
        return f"{name}{context}"


def served(
    base_url: str = DEFAULT_BASE_URL, *, timeout: float = 0.8, transport: httpx.BaseTransport | None = None
) -> tuple[str, ...] | None:
    """The model ids this server serves, or None when it is not answering."""
    root = _root(base_url)
    if not root:
        return None
    try:
        with httpx.Client(timeout=timeout, trust_env=False, transport=transport) as client:
            response = client.get(f"{root}/v1/models")
            if response.status_code != 200:
                return None
            data = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return ()
    return tuple(row["id"] for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str))


def loaded(
    base_url: str = DEFAULT_BASE_URL, *, timeout: float = 0.8, transport: httpx.BaseTransport | None = None
) -> Loaded | None:
    """The GGUF this server loaded, from `/props`, or None when it will not say.

    Older and newer llama-server builds put the path in different places, so both
    are read and an unknown shape answers None instead of a guess.
    """
    root = _root(base_url)
    if not root:
        return None
    try:
        with httpx.Client(timeout=timeout, trust_env=False, transport=transport) as client:
            response = client.get(f"{root}/props")
            if response.status_code != 200:
                return None
            data = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    generation = data.get("default_generation_settings")
    nested = generation if isinstance(generation, dict) else {}
    path = data.get("model_path") or nested.get("model_path") or nested.get("model") or ""
    context = data.get("n_ctx") or nested.get("n_ctx")
    return Loaded(
        model_path=path if isinstance(path, str) else "",
        context=context if isinstance(context, int) and not isinstance(context, bool) else None,
    )


def create(model: str, config: Any) -> LlamaCppProvider:
    return LlamaCppProvider(model, config.base_url("llamacpp"))
