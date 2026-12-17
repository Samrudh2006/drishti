"""Assert requests that actually reach the provider honor the task allowance."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from drishti.engine.local_llm import LocalFirst
from tests.test_engine_vendored_parity import Provider
from tests.test_observation_authority_wire import CaptureSession, build


class RecordingProvider(Provider):
    def __init__(self, lines: list[list[str]]) -> None:
        super().__init__(lines)
        self.request_caps: list[int] = []

    def stream(self, messages: Any, *, images: Any = (), tools: Any = (), max_tokens: int = 800) -> Any:
        self.request_caps.append(max_tokens)
        return super().stream(messages, images=images, tools=tools, max_tokens=max_tokens)


def test_planner_cannot_transport_a_request_past_the_task_budget() -> None:
    session = CaptureSession(False)
    provider = RecordingProvider([["move 20 20"], ["move 30 30"], ["move 40 40"]])
    planner = build(session, provider)
    # Set up a fresh brain with a deliberately small task budget; production is 3600.
    config = planner.cfg
    config.max_turns = 3
    config.max_tokens = 10
    config.task_output_tokens = 12
    planner.__post_init__()
    result = asyncio.run(planner.run("Inspect the sample panel"))
    assert provider.request_caps == [10, 2]
    assert "output budget" in (result.error or "")
    assert [data["cmds"][0]["line"] for _, kind, _, data in session.requests if kind == "computer.commands"] == [
        "move 20 20", "move 30 30"
    ]


def test_local_first_fallback_is_charged_before_hosted_provider_request() -> None:
    session = CaptureSession(False)
    local = RecordingProvider([[]])
    hosted = RecordingProvider([['say "checked"', 'done "checked"']])
    planner = build(session, local)
    planner.provider = LocalFirst(local, hosted, budget=1)
    planner.cfg.max_tokens = 10
    planner.cfg.task_output_tokens = 12
    planner.__post_init__()
    asyncio.run(planner.run("Inspect the sample panel"))
    assert local.request_caps == [10]
    assert hosted.request_caps == [2]


def test_adaptive_retry_cannot_send_a_third_backend_request() -> None:
    from drishti.engine.role_brains import RoleChains, Rung, checked_route
    from drishti.engine.token_budget import OutputBudgetExhausted, TaskOutputBudget

    caps: list[int] = []

    async def fake(rung, role, messages, frames, limit):
        caps.append(limit)
        yield '{"route":"not valid"}'

    async def exercise() -> None:
        tiers = tuple(Rung("groq", f"fixture-{i}", 1) for i in range(3))
        chain = RoleChains({"router": tiers}, call=fake)
        with pytest.raises(OutputBudgetExhausted):
            await chain.answer("router", [], checked_route, lambda *_a, **_kw: None,
                               limit=10, output_budget=TaskOutputBudget(12))

    asyncio.run(exercise())
    assert caps == [10, 2]


def test_openrouter_http_retry_cannot_post_after_the_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    import httpx

    from drishti.engine.provider import _http
    from drishti.engine.provider.openrouter import OpenRouterProvider

    caps: list[int] = []

    def handle(request: httpx.Request) -> httpx.Response:
        caps.append(json.loads(request.content)["max_tokens"])
        if len(caps) == 1:
            return httpx.Response(429, headers={"retry-after": "0"}, text="fixture busy")
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"done checked"}}]}\n\n')

    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(_http, "client", lambda *_: httpx.AsyncClient(transport=transport))
    session = CaptureSession(False)
    planner = build(session, RecordingProvider([]))
    planner.provider = OpenRouterProvider("fixture", "mock-key-never-sent", "https://provider.test/v1")
    planner.cfg.max_tokens = 10
    planner.cfg.task_output_tokens = 12
    planner.__post_init__()
    result = asyncio.run(planner.run("Inspect the sample panel"))
    assert caps == [10]
    assert "output budget" in (result.error or "")
    assert not session.requests
