"""Replaying a recorded skill in the live path.

`drishti do` has always been able to replay a recording. A task started from the pill or
the app that matched the same skill handed its steps to the model as prompt text, so the
same job cost a model call every time and could come out differently every time. This is
the other half: the recording is tried first, one step at a time, through the dispatcher
every other line goes through - so the safety gate, the confirmation, the freshness check
and the refusal that follows a stale target all apply unchanged - and the planner is asked
only when a step no longer matches the screen. When that happens the caller is told which
step it was, because a replay that quietly became a model run is a different thing from
the one the person asked for.

Nothing here decides a target: a step names a control (`role=button name=Save`), and the
frame's own element table says whether that control is on screen now. A step that names
only a point is carried out as that point, which is what the recorder meant by it, and a
step that names a DOM selector is left to the planner because no desktop table can
confirm it.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

from dataclasses import dataclass

from drishti.brain.loop import RunResult
from drishti.clock import ActionTiming
from drishti.elements import ElementTable
from drishti.engine.commands import Command, element_name, element_role, parse_line, quote
from drishti.record import Recording, Step
from drishti.server.dispatch import recoverable

# A recorded selector is `role=button name=Save` (recorder.selector_for), but the name is
# free text and can carry spaces or the other key, so both orders are read.
_PART = re.compile(r"(role|name)=([^\s]+(?:\s+(?!(?:role|name)=)[^\s]+)*)")


def selector_parts(uia: str) -> tuple[str, str] | None:
    """The role and the name a recorded UIA selector names, or None."""
    found: dict[str, str] = {}
    for match in _PART.finditer(uia or ""):
        found.setdefault(match.group(1), " ".join(match.group(2).split()))
    role, name = found.get("role", ""), found.get("name", "")
    return (role, name) if role and name else None


def find_target(table: ElementTable, uia: str) -> int | None:
    """The number of the control this selector names in this frame, or None.

    Exact on both role and name, and only an enabled control: a replay may find the
    same control where it was, never a different kind of control that happens to be
    called the same thing, and never a greyed-out one.
    """
    parts = selector_parts(uia)
    if parts is None:
        return None
    role, name = parts
    wanted_role, wanted_name = role.casefold(), name.casefold()
    for number, element in table.elements.items():
        if element.get("enabled") is False:
            continue
        if element_role(element).casefold() != wanted_role:
            continue
        if " ".join(element_name(element).split()).casefold() != wanted_name:
            continue
        return number
    return None


def line_for(step: Step, table: ElementTable) -> str | None:
    """The command line that carries out one recorded step in this frame, or None.

    None means "this step no longer matches the screen", and the caller hands the task
    to the planner with the step named. A wait is carried out by the caller and has no
    line.
    """
    if step.kind == "open":
        return f"open {step.value}" if step.value.startswith(("http://", "https://", "file://")) else None
    if step.kind == "key":
        return f"press {step.value}" if step.value.strip() else None
    if step.kind in ("click", "type"):
        if step.selector.uia:
            number = find_target(table, step.selector.uia)
            if number is None:
                return None
            if step.kind == "click":
                return f"click #{number}"
            return f"type #{number} {quote(step.value)}" if step.value else None
        if step.selector.point:
            x, y = step.selector.point
            if not (0 <= x < table.width and 0 <= y < table.height):
                return None
            # A click can land on a point; typing cannot - text has to go into a named
            # field, and a point does not say which one.
            return f"click {x} {y}" if step.kind == "click" else None
        return None  # a DOM selector: only a browser replay can confirm one
    return None


def describe(step: Step) -> str:
    """One step in a few words, for the log and for the sentence a fallback says."""
    if step.kind in ("click", "type") and step.selector.uia:
        parts = selector_parts(step.selector.uia)
        if parts is not None:
            return f"{step.kind} {parts[0]} {parts[1]!r}"
    return f"{step.kind} {step.selector.describe()}".strip()


def fell_back(skill: str, done: int, step: Step) -> str:
    """The sentence a person hears when a recording stops matching part way through."""
    if done:
        return (
            f"The saved steps for {skill} ran {done} step(s), then {describe(step)} was no longer "
            "on screen, so I am planning the rest instead."
        )
    return f"The saved steps for {skill} no longer match this screen ({describe(step)}), so I am planning it instead."


def handoff(skill: str, recording: Recording, done: int, step: Step) -> str:
    """What the planner is told when a recording stops matching part way through."""
    return (
        f"Saved skill {skill!r}: {done} of {len(recording.steps)} recorded step(s) already ran, "
        f"and step {done + 1} ({describe(step)}) no longer matches this screen. Check the current "
        "screen and finish the original request without repeating the steps that already ran."
    )


@dataclass
class Attempt:
    """What a replay got to: a finished run, or the step the planner has to take over."""

    result: RunResult | None = None  # None: the recording stopped matching, the planner runs
    done: int = 0
    step: Step | None = None


async def replay(brain: Any, skill: str, recording: Recording) -> Attempt:
    """Replay a recording in the live path, one verified step at a time."""
    session = brain.executor.s
    brain.task = getattr(brain, "task", "") or skill
    if not await brain.ring.wait_first():
        return Attempt(
            result=RunResult(
                "error",
                error=(
                    "No screen frame for this saved skill: Drishti is not getting the screen. "
                    "Run `drishti capture-probe` and it names which capture layer is missing."
                ),
            )
        )
    for index, step in enumerate(recording.steps, 1):
        done = index - 1
        if session.guard_tripped() or session.stopping or brain.killswitch.stopped or brain.interrupted.is_set():
            return Attempt(result=RunResult("stopped"), done=done, step=step)
        if step.kind == "wait":
            try:
                await asyncio.sleep(max(0, min(int(step.value or "0"), 10_000)) / 1000.0)
            except ValueError:
                return Attempt(done=done, step=step)
            continue
        frame = brain.ring.newest()
        if not frame or not brain.elements:
            return Attempt(done=done, step=step)
        table = await brain.elements.wait_for(frame.seq, frame.width, frame.height)
        if session.guard_tripped() or session.stopping:
            return Attempt(result=RunResult("stopped"), done=done, step=step)
        frame = brain.ring.newest()
        if not table or not frame or table.frame_seq != frame.seq or not table.fits(frame.width, frame.height):
            return Attempt(done=done, step=step)
        line = line_for(step, table)
        if line is None:
            return Attempt(done=done, step=step)
        cmd = parse_line(line, width=frame.width, height=frame.height, elements=table)
        if not isinstance(cmd, Command):
            return Attempt(done=done, step=step)
        brain.table = table
        now = brain.clock.now()
        timing = ActionTiming(1, index, cmd.raw, frame.t, now, now, now, now)
        await brain._dispatch(cmd, timing, frame)
        error = timing.extra.get("error")
        if brain.killswitch.stopped or timing.extra.get("verdict") not in ("allow", "confirm"):
            return Attempt(result=RunResult("stopped", "saved skill action refused"), done=done, step=step)
        if error:
            # Only explicit, unposted refusals can hand off to the planner; a stale
            # target is re-observed rather than planned around.
            if str(error).split(":")[0].strip() == "stale_target" or recoverable(error, session.mode):
                return Attempt(done=done, step=step)
            return Attempt(result=RunResult("stopped", "saved skill action failed"), done=done, step=step)
        if index < len(recording.steps) and not brain.cfg.dry_run:
            if not await brain.ring.wait_for(lambda f, seq=frame.seq: f.seq > seq, brain.cfg.app_response_timeout_s):
                return Attempt(done=done, step=step)
    result = RunResult(
        "done",
        f"{skill}: replayed {len(recording.steps)} step(s)",
        commands=len(recording.steps),
        timings=brain.timings,
    )
    brain._log("run_done", status=result.status, summary=result.summary, turns=0, commands=result.commands)
    return Attempt(result=result, done=len(recording.steps))


def steps_text(recording: Recording) -> list[str]:
    """The recorded steps as lines a person can read before the run starts.

    Shown once per session, through the same plan slot the planner's plan uses, because
    a recording is a transcript and the transcript is shown before the action. It is not
    a confirmation on every step: a saved workflow the person recorded is not a model
    deciding, and the yes is about the whole run.
    """
    out: list[str] = []
    for step in recording.steps:
        if step.kind == "wait":
            out.append(f"wait {step.value or '0'} ms")
        elif step.kind == "open":
            out.append(f"open {step.value}")
        elif step.kind == "key":
            out.append(f"press {step.value}")
        elif step.kind == "type" and step.value:
            out.append(f"{describe(step)} {step.value[:80]!r}")
        else:
            out.append(describe(step))
    return out
