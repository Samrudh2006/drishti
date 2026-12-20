"""Executor: runs validated commands as OS input (live) or prints them (dry-run)."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Callable

from drishti.engine.limits import ACTION_LIMIT_ERROR, ActionRate
from drishti.engine.commands import ELEMENT_VERBS, Command
from drishti.engine.mapping import Mapping
from drishti.engine.types import Frame

# Both still live in the vendored tree: the clock and the kill switch are theirs
# until they are ported, and nothing in this module decides either one.
from drishti.clock import SessionClock
from drishti.killswitch import KillSwitch

from .events import HeldState, OSEvent, plan_events, release_all

INPUT_VERBS = {"move", "click", "double", "drag", "scroll", "type", "press", "hold", "release", "wait"}


@dataclass
class ExecResult:
    command: Command
    events: list[OSEvent] = field(default_factory=list)
    posted_t: float | None = None  # session time the last OS event was posted
    # A remote client's own clock when it posted the input (its ack's `at`),
    # comparable with frames' `captured`; None for local input.
    posted_client_t: float | None = None
    injected: bool = False
    error: str | None = None
    # The line was refused by the gate at the boundary, rather than by the screen or
    # the wire: no pass, or a pass that did not cover these bytes. The loop marks the
    # step refused instead of unverified, because nothing was attempted.
    safety: bool = False
    # The line was accepted but nothing was carried out: a dry run answers every
    # command with "would run ...", and a client in that mode posts no input. The
    # caller must not count such a result as a verified action.
    planned: bool = False
    # What the field held afterwards, when the client could read it back. The one
    # action lane that can see its own effect: a click has only the ack, but a typed
    # field has a value, and the client already reports it (`observed.text`). None
    # means nothing read the field, which is not the same as an empty field.
    shown: str | None = None
    # The whole of what the client observed, for the lines whose result is not on the
    # screen at all: a command's exit code, its output, a file's contents. A build log
    # scrolls past and a file is not open; the ack is where their answer lives.
    observed: dict[str, Any] = field(default_factory=dict)
    # What the application itself said about the line, when it said anything: the field
    # holds the text, the control changed. A screen that did not move is the ordinary
    # reason a done turn is refused, and this is the one answer that overrules it - a read
    # that came back and agreed, never the client's acknowledgement of the line.
    #
    # It is a field on the result rather than a sentence in the log because the vendored
    # loop (`drishti run`) reads it with `getattr(res, "witness", "")`. Until 20 December
    # that attribute did not exist, so the vendored loop's witness branch could not run at
    # all and a confirmed action there could never end the task.
    witness: str = ""


class Executor:
    def __init__(
        self,
        backend: Any,
        clock: SessionClock,
        killswitch: KillSwitch | None = None,
        live: bool = False,
    ) -> None:
        self.backend = backend
        self.clock = clock
        self.killswitch = killswitch or KillSwitch()
        self.live = live
        self.action_rate = ActionRate()
        self.user_event_count: Callable[[], int] | None = None
        self.held = HeldState()
        # Where the last posted pointer event went, and where the held mouse
        # button went down: release_all lets go there.
        self.pointer: tuple[float, float] | None = None
        self.pressed_at: tuple[float, float] | None = None

    async def execute(self, cmd: Command, frame: Frame | None) -> ExecResult:
        res = ExecResult(cmd)
        if cmd.verb in ELEMENT_VERBS:
            # Only a client that sent the element table can act on its ids.
            res.error = "element commands need a client with an element table"
            return res
        if cmd.verb == "open" and self.live:
            # Opening apps and folders is done by the Drishti app client.
            res.error = "open needs the Drishti app client"
            return res
        if cmd.verb == "copy" and self.live:
            res.error = "copy needs the Drishti app client"
            return res
        if cmd.verb not in INPUT_VERBS:
            res.posted_t = self.clock.now()
            return res
        if self.live and not self.action_rate.take(cmd, self.clock.now()):
            res.error = ACTION_LIMIT_ERROR
            return res
        try:
            mapping = Mapping.for_frame(frame) if frame is not None else None
            res.events = plan_events(cmd, mapping, deepcopy(self.held))
        except Exception as exc:
            res.error = str(exc)
            return res
        try:
            await self._post_events(res)
        except BaseException:
            self.release_all()
            raise
        if res.error:
            self.release_all()
        res.posted_t = self.clock.now()
        res.injected = self.live and res.error is None
        return res

    async def _post_events(self, res: ExecResult) -> None:
        prev: OSEvent | None = None
        count = self.user_event_count if self.live and res.command.verb == "type" else None
        before = count() if count is not None else 0
        posted = 0
        for index, ev in enumerate(res.events, 1):
            if self.killswitch.stopped:
                res.error = "stopped by kill switch"
                break
            if ev.kind == "sleep":
                await asyncio.sleep(ev.ms / 1000.0)
                continue
            if self.live and prev is not None and prev.kind == "mouse_move" and ev.kind == "mouse_down":
                await asyncio.sleep(0.015)  # let the target see hover before the press
            if self.killswitch.stopped:
                res.error = "stopped by kill switch"
                break
            self.backend.post(ev)
            posted = index
            if self.live and ev.kind == "unicode":
                # Backends pace each chunk synchronously. Let queued stops run
                # before the next chunk or a following command such as Enter.
                await asyncio.sleep(0)
                if self.killswitch.stopped:
                    res.error = "stopped by kill switch"
                    break
                if count is not None and count() != before:
                    res.error = "typing interrupted by user input"
                    break
            if ev.kind == "key_down" and ev.key is not None and ev.key not in self.held.keys:
                self.held.keys.append(ev.key)
            elif ev.kind == "key_up" and ev.key is not None and ev.key in self.held.keys:
                self.held.keys.remove(ev.key)
            elif ev.kind == "mouse_down":
                self.held.button = ev.button
                # `hold mouse` goes down where the last move left the pointer.
                self.pressed_at = (ev.x, ev.y) if ev.x is not None and ev.y is not None else self.pointer
            elif ev.kind == "mouse_up":
                self.held.button = None
                self.pressed_at = None
            if ev.x is not None and ev.y is not None:
                self.pointer = (ev.x, ev.y)
            prev = ev
        if res.error:
            # The CLI reports these events as posted. Omit the unsent tail, in a
            # dry run as well: a dry-run result is what the run would have posted.
            del res.events[posted:]

    def release_all(self) -> list[OSEvent]:
        """Let go of every held key and button: Esc twice, a stop, a failed
        line, a lost screen or the end of a run. A held mouse button is
        dragged back to where it went down and let go there, since a button
        fires where it is released. Posts even after the kill switch: it only
        lets go. A `release all` line from the planner is planned like any
        line and lets go where the pointer is."""
        back = self.pressed_at if self.held.button else None
        self.pressed_at = None
        evs = release_all(self.held)
        if back is not None:
            x, y = back
            evs = [OSEvent("mouse_drag", x, y, button=evs[0].button)] + [
                OSEvent("mouse_up", x, y, button=e.button) if e.kind == "mouse_up" else e for e in evs
            ]
            self.pointer = back
        for ev in evs:
            try:
                self.backend.post(ev)
            except Exception:
                pass
        return evs
