"""OpenRouter: one key, most models. Any model id OpenRouter lists works,
e.g. openrouter:google/gemini-3.1-flash-lite or openrouter:qwen/qwen2.5-vl-72b-instruct."""

from __future__ import annotations

from typing import Any, Sequence, cast

from drishti.engine.types import Frame, Message

from .base import ProviderError
from .errors import CONFIG, own_failure
from .openai_compatible import OpenAICompatibleProvider


class OpenRouterProvider(OpenAICompatibleProvider):
    vendor = "openrouter"

    def headers(self) -> dict[str, str]:
        if not self._key:
            raise ProviderError(
                "no OpenRouter API key (set OPENROUTER_API_KEY)",
                failure=own_failure(
                    CONFIG, "no OpenRouter API key (set OPENROUTER_API_KEY)", provider=self.vendor, model=self.model
                ),
            )
        h = super().headers()
        h["x-title"] = "Drishti"
        return h

    def payload(self, messages: list[Message], images: Sequence[Frame], max_tokens: int) -> dict[str, Any]:
        p = super().payload(messages, images, max_tokens)
        # Keep latency low: no reasoning tokens unless the model requires them.
        p["reasoning"] = {"enabled": False}
        p["usage"] = {"include": True}
        return p


async def list_models(base_url: str = "https://openrouter.ai/api/v1") -> list[dict[str, Any]]:
    """The public model list. No key needed."""
    from ._http import client

    resp = await client(base_url).get(f"{base_url}/models")
    resp.raise_for_status()
    return cast("list[dict[str, Any]]", resp.json().get("data", []))


def create(model: str, config: Any) -> OpenRouterProvider:
    return OpenRouterProvider(model, config.api_key("openrouter"), config.base_url("openrouter"))
