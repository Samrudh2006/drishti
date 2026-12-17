"""The contract every adapter keeps.

A provider streams plain text and nothing else. The brain parses command lines
out of that text while the model is still writing, so an adapter that buffers a
reply looks exactly like a model that has stalled.

Conventions, for every adapter here including the OpenAI-shaped ones:

- A module exposes `create(model, config) -> provider`. `config` owns the
  secrets and the URLs (`config.api_key(vendor)`, `config.base_url(vendor)`);
  an adapter never reads an environment variable for a key.
- Set `self.timing` at the start of every `stream()` call, so the brain can
  tell transport time from inference time.
- Use httpx directly. No vendor SDKs.
- Never put a key in a message. `ProviderError` scrubs one as a backstop, but
  the adapter is what should have kept it out.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, AsyncIterator, Protocol, Sequence, runtime_checkable

from drishti.engine.types import Frame, Message, ToolSpec

if TYPE_CHECKING:
    from .errors import Failure

__all__ = [
    "Frame",
    "Message",
    "ToolSpec",
    "Provider",
    "StreamTiming",
    "ProviderError",
]


class ProviderError(RuntimeError):
    """An HTTP or protocol error, with every configured key scrubbed out.

    `failure` is the taxonomy's account of it (engine.provider.errors): which
    adapter hit it, whether asking again can help, and whether the request ever
    reached the model. An exception raised without one is still a sentence a
    person can read; it just cannot say who failed or whether to retry.
    """

    def __init__(self, *args: object, failure: "Failure | None" = None) -> None:
        from drishti.redact import redact

        self.failure = failure
        super().__init__(*(redact(a) if isinstance(a, str) else a for a in args))

    @property
    def provider(self) -> str:
        """The adapter's own name (`openrouter:google/x`), or "" when unnamed."""
        return self.failure.name() if self.failure is not None else ""

    @property
    def retryable(self) -> bool | None:
        """Whether asking again can help, or None when nothing established it."""
        return self.failure.retryable if self.failure is not None else None

    def sentence(self) -> str:
        """The whole failure, model named, for anything that shows it alone."""
        if self.failure is not None:
            return self.failure.sentence()
        return str(self)


@dataclass
class StreamTiming:
    """Wall-clock marks (time.monotonic seconds) for one streamed request."""

    request_start: float = field(default_factory=time.monotonic)
    headers_at: float | None = None  # response headers received (transport done)
    first_token_at: float | None = None  # first non-empty text delta
    done_at: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None

    def mark_headers(self) -> None:
        if self.headers_at is None:
            self.headers_at = time.monotonic()

    def mark_token(self) -> None:
        if self.first_token_at is None:
            self.first_token_at = time.monotonic()

    def mark_done(self) -> None:
        self.done_at = time.monotonic()


@runtime_checkable
class Provider(Protocol):
    name: str  # "openai:gpt-6.1-terra"
    supports_images: bool
    supports_audio_in: bool

    def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        """Yield text deltas, as `async def ... yield`."""
        ...
