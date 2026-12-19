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


# Model families that can read a picture. A local provider serves whatever the person
# configured, so for those the model's own name is the only honest answer to "can it
# see" - and `supports_images = True` on the adapter was being taken as yes for a
# text-only model, which meant screenshots sent to a model that could not read them.
VISION_FAMILIES: tuple[str, ...] = (
    "qwen3-vl",
    "qwen2.5-vl",
    "qwen2-vl",
    "qwen3.5-vl",
    "gemma3",
    "llava",
    "moondream",
    "minicpm-v",
    "llama3.2-vision",
    "llama4",
    "pixtral",
    "internvl",
)

# Names inside a family that are text-only anyway: Gemma 3's 1B has no vision encoder
# while its 4B, 12B and 27B do. Checked before the families, because a family match
# would otherwise say yes to the one member that cannot see.
TEXT_ONLY_NAMES: tuple[str, ...] = ("gemma3:1b", "gemma-3-1b")

# Vendors that serve a model this machine runs, where the name decides.
LOCAL_MODEL_VENDORS: tuple[str, ...] = ("ollama", "llamacpp")

# Vendors that serve either a model on this machine or somebody else's, where the
# base URL decides. `openai-compatible:` pointed at a loopback llama-server is the
# same local model as `llamacpp:`, and it was being handed the screenshot because
# only the vendor name was read: the server answered HTTP 500 "image input is not
# supported" on every turn. `offline.LOOPBACK_VENDORS` is the same list for the same
# reason, and this one cannot import it: `offline` reads a Config.
LOOPBACK_MODEL_VENDORS: tuple[str, ...] = ("openai-compatible", "lmstudio", "vllm")


def _serves_this_machine(provider: object) -> bool:
    """Whether this provider's base URL is loopback: a model on this machine."""
    from urllib.parse import urlsplit

    try:
        host = urlsplit(str(getattr(provider, "base_url", "") or "")).hostname or ""
    except ValueError:
        return False
    if host == "localhost":
        return True
    import ipaddress

    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def model_sees(model: str) -> bool:
    """Whether a model name is one of the families that can read a picture."""
    name = (model or "").strip().lower().rsplit("/", 1)[-1]
    if any(name.startswith(text_only) for text_only in TEXT_ONLY_NAMES):
        return False
    return any(name.startswith(family) for family in VISION_FAMILIES)


def sees_images(provider: object) -> bool:
    """Whether this provider may be handed a frame.

    A hosted provider was chosen by name as a vision model, so its own declaration is
    the answer. A local one serves whatever model the person configured, and a text-only
    model handed a screenshot does not fail loudly: it answers about text it was given
    and ignores a picture it cannot see, which reads as a model that is bad at the job
    rather than one that was never shown it. So for a local provider the model's name
    decides, and a family not on the list is a no.

    A provider with another behind it (a local model that hands over to a hosted one) is
    not gated here: the hosted model may see, and dropping the frame would blind it.
    """
    if not bool(getattr(provider, "supports_images", False)):
        return False
    name = str(getattr(provider, "name", "") or "")
    if " then " in name:
        return True
    vendor, _, model = name.partition(":")
    vendor = vendor.strip().lower()
    if vendor in LOCAL_MODEL_VENDORS:
        return model_sees(model)
    if vendor in LOOPBACK_MODEL_VENDORS:
        # The same server reached by its compatible name is the same local model, and
        # the name is the only honest answer to whether it can see.
        return model_sees(model) if _serves_this_machine(provider) else True
    return True


def images_for(provider: object, frames: Sequence[Frame], extra: Sequence[Frame] = ()) -> list[Frame]:
    """The frames a provider may be handed: all of them when it can see, none when not.

    One function so every caller asks the same question. A model that cannot see still
    gets the element table in its prompt, which is what it plans from.
    """
    if not sees_images(provider):
        return []
    return list(frames) + list(extra)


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
