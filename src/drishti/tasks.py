"""Several instructions in one breath, carried out in order.

`split_tasks` turns one utterance into an ordered list of goals, and `run_all`
walks that list through a single runner, so "open Chrome, then search flights,
then email me the cheapest" needs to be said once.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

MAX_TASKS = 6

_IMPERATIVE_VERBS = frozenset(
    """
    open close go click double right type press hit search find look send write copy paste
    save delete remove turn enable disable set switch start stop play pause resume scroll
    select choose fill enter download upload install uninstall run launch create add move
    drag check uncheck toggle refresh reload zoom take make put show tell read summarize
    summarise email message call book schedule cancel mute unmute increase decrease
    minimize minimise maximize maximise clear reply forward print export import rename
    organize organise sort filter mark archive log sign log-in login sign-in sign-out
    buy order pay submit confirm accept decline approve reject rename duplicate share
    """.split()
)

_NUMBERED = re.compile(r"(?:^|\s)\d{1,2}[.)]\s+")
_SEQUENCER = re.compile(
    r"(?:^|[,;]\s*|\s+)(?:and\s+)?(?:then|after\s+that|afterwards)\s+"
    r"|(?:^|[,;]\s*|\band\s+)(?:also|next)\s+",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_LEAD_SEQUENCER = re.compile(r"^(?:then|and\s+then|next|after\s+that|also)\b", re.IGNORECASE)
_LEADING = re.compile(
    r"^(?:and|then|also|next|after\s+that|afterwards|plus|please|,\s*)+[\s,]*",
    re.IGNORECASE,
)
_TRAILING = re.compile(r"[\s,.;]+$")


def _strip(fragment: str) -> str:
    text = _LEADING.sub("", fragment.strip())
    text = _TRAILING.sub("", text.strip())
    return text.strip()


def _first_word(fragment: str) -> str:
    match = re.match(r"\s*(?:please\s+)?([A-Za-z][A-Za-z'-]*)", fragment)
    return match.group(1).lower() if match else ""


def is_imperative(fragment: str) -> bool:
    return _first_word(fragment) in _IMPERATIVE_VERBS


_CONNECTORS = (" and ", " also ")


def _split_on_connectors(text: str) -> list[str]:
    """Split on 'and' / 'also' only when the right side starts with an instruction."""
    parts: list[str] = []
    rest = text
    while True:
        lowered = rest.lower()
        found = None
        for connector in _CONNECTORS:
            index = lowered.find(connector)
            if index > 0 and (found is None or index < found[0]):
                found = (index, len(connector))
        if found is None:
            break
        index, width = found
        left, right = rest[:index], rest[index + width :]
        if is_imperative(right) and left.strip():
            parts.append(left)
            rest = right
            continue
        break
    parts.append(rest)
    return parts


def _join_sentences(text: str) -> str:
    """Keep a sentence together unless the next one starts a new instruction."""
    parts = _SENTENCE.split(text)
    if len(parts) <= 1:
        return text
    merged = [parts[0]]
    for part in parts[1:]:
        if is_imperative(part) or _LEAD_SEQUENCER.match(part):
            merged.append(part)
        else:
            merged[-1] = merged[-1] + " " + part
    return "; ".join(merged)


def split_tasks(text: str, *, max_tasks: int = MAX_TASKS) -> list[str]:
    """One utterance -> ordered goals. A single instruction stays single."""
    raw = (text or "").strip()
    if not raw:
        return []

    # Numbered or bulleted lists on one line, e.g. "1. open settings 2. dark mode"
    if len(_NUMBERED.findall(raw)) >= 2:
        raw = _NUMBERED.sub("\n", raw)

    raw = _join_sentences(raw)

    chunks: list[str] = []
    for block in re.split(r"[;\n]+", raw):
        block = block.strip()
        if not block:
            continue
        chunks.extend(_SEQUENCER.split(block))

    tasks: list[str] = []
    for chunk in chunks:
        for part in _split_on_connectors(chunk):
            cleaned = _strip(part)
            if cleaned and cleaned not in tasks:
                tasks.append(cleaned)

    if not tasks:
        return []
    if len(tasks) > max_tasks:
        head = tasks[: max_tasks - 1]
        tail = ", ".join(tasks[max_tasks - 1 :])
        tasks = head + [tail]
    return tasks


@dataclass
class TaskOutcome:
    task: str
    ok: bool
    summary: str = ""
    steps: int = 0
    reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "task": self.task,
            "ok": self.ok,
            "summary": self.summary,
            "steps": self.steps,
            "reason": self.reason,
        }


def run_all(
    tasks: Sequence[str],
    run_one: Callable[[str], dict[str, Any]],
    *,
    on_start: Callable[[int, int, str], None] | None = None,
    on_done: Callable[[int, TaskOutcome], None] | None = None,
    stop_on_error: bool = False,
) -> list[TaskOutcome]:
    """Run each goal through `run_one`, in order, and keep going after a failure."""
    outcomes: list[TaskOutcome] = []
    total = len(tasks)
    for index, task in enumerate(tasks):
        if on_start is not None:
            on_start(index, total, task)
        try:
            result = run_one(task) or {}
            outcome = TaskOutcome(
                task=task,
                ok=bool(result.get("ok")),
                summary=str(result.get("summary", "")),
                steps=int(result.get("steps", 0) or 0),
                reason=str(result.get("reason", "") or ""),
            )
        except Exception as exc:  # one broken task must not drop the rest
            outcome = TaskOutcome(task=task, ok=False, summary=f"{type(exc).__name__}: {exc}", reason=str(exc))
        outcomes.append(outcome)
        if on_done is not None:
            on_done(index, outcome)
        if not outcome.ok and stop_on_error:
            break
    return outcomes


def _clause(text: str, limit: int = 70) -> str:
    clean = " ".join(text.split())
    return clean if len(clean) <= limit else clean[: limit - 1].rstrip() + "…"


def summarize(outcomes: Iterable[TaskOutcome]) -> str:
    items = list(outcomes)
    if not items:
        return "Nothing to do."
    done = [item for item in items if item.ok]
    if len(items) == 1:
        only = items[0]
        return only.summary or (only.task if only.ok else f"Failed: {only.reason or only.summary}")
    if len(done) == len(items):
        return f"All {len(items)} done. " + "; ".join(_clause(item.task) for item in items)
    failed = [item for item in items if not item.ok]
    parts = [f"{len(done)} of {len(items)} done"]
    if failed:
        parts.append(
            "failed: "
            + "; ".join(
                f"{_clause(item.task, 50)} ({_clause(item.reason or item.summary, 40)})" for item in failed
            )
        )
    return ". ".join(parts)
