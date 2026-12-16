"""The steps the engine means to run, written down before it runs any of them.

A screen agent that starts clicking while it is still deciding is impossible to
supervise: by the time the plan is on screen, half of it has happened. So the
plan comes first, as data: the steps, in order, each one a line this engine knows
how to send. Only then may the first line go.

This module is the plan itself and nothing else - the model's answer read into
steps, with the rules that make a plan worth showing:

* **Every step must be a line the engine can actually send.** A plan that names
  a verb we do not have is a plan that will fail at step three, and showing it
  would be a promise nobody can keep.
* **No more steps than a person can read.** A plan of thirty lines is not a plan,
  it is a transcript of what will happen anyway.
* **No plan, no acting.** An answer with no usable steps is refused, so the
  caller cannot mistake an empty list for permission to carry on.
"""

from __future__ import annotations

import os
import re
from typing import Any, Literal

MAX_STEPS = 8

_NUMBERED = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s*(?P<line>.+?)\s*$")


def enabled(config: Any) -> bool:
    """Whether the engine shows a plan and waits before it acts.

    Off unless asked for: the flag lives on the config when a caller sets it, and
    in DRISHTI_PLAN_PREVIEW otherwise, so a live session can prove the flow
    without changing what every other run does.
    """
    value = getattr(config, "plan_preview", None)
    if isinstance(value, bool):
        return value
    return os.environ.get("DRISHTI_PLAN_PREVIEW") == "1"


def known_verbs() -> set[str]:
    from drishti.engine.commands import VERBS

    return set(VERBS)


def prompt(task: str, *, screen: str = "") -> list[tuple[Literal["system", "user"], str]]:
    """What the model is asked for a plan: the steps, one per line, nothing else."""
    system = (
        "You are about to carry out one task on a computer, step by step. "
        "Reply with the steps and nothing else: one per line, numbered, each a single command "
        f"of at most {MAX_STEPS} steps. Start from what is on the screen now. "
        "Do not explain, do not greet, do not describe the result."
    )
    user = f"Task: {task}"
    if screen:
        user += f"\n\nWhat is on the screen now:\n{screen}"
    return [("system", system), ("user", user)]


class PlanRefused(Exception):
    """There is no plan to show, and this is why."""


def steps(reply: str, *, verbs: set[str] | None = None) -> list[str]:
    """Read a plan out of the model's answer, or refuse it with the reason."""
    allowed = known_verbs() if verbs is None else verbs
    found: list[str] = []
    for raw in (reply or "").splitlines():
        match = _NUMBERED.match(raw)
        line = (match.group("line") if match else raw).strip()
        if not line:
            continue
        verb = line.split(" ", 1)[0].strip().lower().rstrip(":")
        if verb not in allowed:
            continue
        found.append(line)
    if not found:
        raise PlanRefused("the answer contained no step this engine can send")
    return found[:MAX_STEPS]


def approved(reply: str) -> bool:
    """Whether the user's answer to a shown plan is a go.

    Only an explicit yes is a yes: a question, a silence or a different answer
    leaves the plan waiting, because a plan that runs on an ambiguous answer is
    the thing the plan was supposed to prevent.
    """
    text = " ".join((reply or "").split()).strip().lower().rstrip(".!")
    return text in {"yes", "yeah", "yep", "go", "go ahead", "do it", "ok", "okay", "sure", "run it", "start"}
