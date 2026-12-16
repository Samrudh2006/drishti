"""One Decisions request per shared observation."""

import os
from time import perf_counter

from typing import Any, Sequence

import httpx

from drishti.engine.provider._http import client
from drishti.engine.provider.openai_responses import image_part
from .base import Answer, Question
from .structured import answers, levels, validate


def question(q: Question) -> dict[str, Any]:
    item: dict[str, Any] = {"name": q.name, "type": q.kind, "instructions": q.instructions}
    if q.kind == "choice":
        item["choices"] = [{"value": option} for option in (q.options or [])]
    elif q.kind == "score":
        item["levels"] = [{"label": str(i), "description": label} for i, label in enumerate(levels(q))]
    return item


class OpenAIDecisions:
    name = "openai:gpt-6-luna"

    def __init__(self, *, api_key: str | None = None, base_url: str = "https://api.openai.com/v1") -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")

    async def decide(
        self,
        questions: list[Question],
        *,
        text: str = "",
        images: Sequence[Any] = (),
        state: dict[str, Any] | None = None,
    ) -> list[Answer]:
        if not questions:
            return []
        validate(questions)
        start = perf_counter()
        parts: list[dict[str, Any]] = [{"type": "input_text", "text": text}] if text else []
        if state is not None:
            parts.append({"type": "input_json", "data": state})
        parts.extend(image_part(frame) for frame in images)
        body = {
            "model": "gpt-6-luna",
            "input": [{"role": "user", "content": parts}],
            "questions": [question(q) for q in questions],
        }
        key = self.api_key or os.environ["OPENAI_API_KEY"]
        # Pooled per base URL: risk, step_done and replan questions reuse one
        # warm TLS connection instead of a fresh handshake per call.
        response = await client(self.base_url).post(
            f"{self.base_url}/decisions",
            json=body,
            headers={"Authorization": f"Bearer {key}"},
            timeout=httpx.Timeout(30.0, connect=10.0),
        )
        response.raise_for_status()
        return answers(questions, response.json()["answers"], self.name, start)


def create(model: str, config: Any) -> OpenAIDecisions:
    if model and model != "gpt-6-luna":
        raise ValueError("Decisions requires gpt-6-luna")
    return OpenAIDecisions(
        api_key=config.api_key("openai"),
        base_url=config.base_url("openai") or "https://api.openai.com/v1",
    )
