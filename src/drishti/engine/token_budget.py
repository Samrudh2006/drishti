"""Reserve completion-token allowance before a task's planner provider call.

This is an output request budget, not a billing meter. Vendor tokenizers,
images, hidden reasoning, and auxiliary non-planner calls are not measured here.
A timeout may still have been billed, so a failed attempt is never refunded.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextvars import ContextVar
from dataclasses import dataclass, field
from inspect import isawaitable
from threading import Lock
from typing import Any

from .provider.base import ProviderError

TASK_OUTPUT_TOKENS = 3600


class OutputBudgetExhausted(ProviderError):
    def __init__(self) -> None:
        super().__init__("The task used its model output budget; no further planner request was made.")


@dataclass
class TaskOutputBudget:
    remaining: int = TASK_OUTPUT_TOKENS
    _lock: Any = field(default_factory=Lock, repr=False)

    def reserve(self, preferred: int) -> int:
        with self._lock:
            if self.remaining <= 0:
                raise OutputBudgetExhausted()
            granted = min(max(1, preferred), self.remaining)
            self.remaining -= granted
            return granted

    def reserve_retry(self, amount: int) -> None:
        with self._lock:
            if self.remaining < amount:
                raise OutputBudgetExhausted()
            self.remaining -= amount

    def stream(self, provider: Any, messages: Any, *, images: Any, max_tokens: int) -> Any:
        # A composite must reserve each actual backend attempt rather than
        # hiding a second request behind the single logical stream call.
        composite = getattr(provider, "stream_budgeted", None)
        if callable(composite):
            return composite(messages, images=images, max_tokens=max_tokens, output_budget=self)
        return self.backend_stream(provider, messages, images=images, tools=(), max_tokens=max_tokens)

    async def backend_stream(self, provider: Any, messages: Any, *, images: Any, tools: Any,
                             max_tokens: int) -> AsyncGenerator[str, None]:
        allowance = _WireAllowance(self, self.reserve(max_tokens))
        call = _stream_chunks(provider, messages, images=images, tools=tools, max_tokens=allowance.limit)
        try:
            while True:
                marker = _active_wire_allowance.set(allowance)
                try:
                    chunk = await anext(call)
                except StopAsyncIteration:
                    return
                finally:
                    _active_wire_allowance.reset(marker)
                yield chunk
        finally:
            await call.aclose()


async def _stream_chunks(provider: Any, messages: Any, *, images: Any, tools: Any,
                         max_tokens: int) -> AsyncGenerator[str, None]:
    kwargs = {"tools": tools} if tools else {}
    stream = provider.stream(messages, images=images, max_tokens=max_tokens, **kwargs)
    if isawaitable(stream):
        stream = await stream
    try:
        if isinstance(stream, str):
            yield stream
        elif hasattr(stream, "__aiter__"):
            async for chunk in stream:
                yield str(chunk)
        else:
            for chunk in stream:
                yield str(chunk)
    finally:
        close = getattr(stream, "aclose", None)
        if callable(close):
            await close()


@dataclass
class _WireAllowance:
    budget: TaskOutputBudget
    limit: int
    attempts: int = 0


_active_wire_allowance: ContextVar[_WireAllowance | None] = ContextVar("planner_wire_allowance", default=None)


def charge_http_attempt() -> None:
    """Count any retries in the shared HTTP transport, with no silent overrun."""
    active = _active_wire_allowance.get()
    if active is None:
        return
    if active.attempts:
        active.budget.reserve_retry(active.limit)
    active.attempts += 1
