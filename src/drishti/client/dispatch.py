"""Who carries out a line, and what the brain is told back.

The client has four things that can do work - a desktop actor, a drawing layer,
a place to say things, and nothing at all - and a line belongs to exactly one of
them. This picks the one, runs it, and returns the acknowledgement the brain
expects: what was done, how, and what the person was told.

Two rules it keeps:

* a dry-run session never posts input, whatever the line says, and it says so
  instead of claiming it acted;
* a client that cannot do a thing refuses in words the person can read, and
  `ok` is false. A swallowed line is how a task comes back done having done
  nothing.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from .. import driving as drive
from .desktop import desktop, on_the_desktop
from .lines import BadLine, Line, parse

# The protocol's client error codes, so a refusal reads the same here as in any
# other client. `error` on the wire is words, so the code goes first and the
# words after it.
STALE_TARGET = "stale_target"
NO_TARGET_APP = "no_target_app"
OFF_TARGET_ELEMENT = "off_target_element"
BAD_COMMAND = "bad_command"
DRAW_PAUSED = "draw_paused"
NO_POINTER = "no_pointer"
NO_BACKGROUND = "no_background_input"


class Screen(Protocol):
    """What a desktop actor has to offer the dispatcher."""

    def run(self, cmd: dict[str, Any]) -> dict[str, Any]: ...


class Drawings(Protocol):
    """A drawing layer: shapes, ink and the written answer."""

    def draw(self, line: str) -> dict[str, Any]: ...


@dataclass
class Outcome:
    """What happened to one line, in the shape the brain reads."""

    ok: bool
    observed: dict[str, Any] = field(default_factory=dict)
    error: str = ""

    @property
    def did(self) -> str:
        return str(self.observed.get("did", ""))

    @property
    def via(self) -> str:
        return str(self.observed.get("via", ""))


def _refused(code: str, words: str) -> Outcome:
    return Outcome(ok=False, observed={"via": "client", "notes": [words]}, error=f"{code}: {words}")


def _actor_refusal(exc: Exception, line: Line) -> Outcome:
    """The refusal for anything the actor raised while carrying out one line.

    A wait that reached its ceiling knows which code it is - a screen that never
    showed what the line expected, or a control that is still greyed out - and that
    code decides whether the planner gets another turn or the task stops. Everything
    else is a line the client could not carry out, which is what `bad_command` says.
    """
    from ..actor import BackgroundRefused, TypingMismatch, WaitTimedOut

    if isinstance(exc, TypingMismatch):
        # Input reached the platform. The observation, not a pre-send rejection,
        # tells the brain that the field did not match.
        return Outcome(True, exc.observed)
    if isinstance(exc, (BackgroundRefused, WaitTimedOut)):
        # Both carry the code the brain routes on: a wait that reached its ceiling and a
        # line Background mode will not carry out are refusals with a reason, and the
        # reason is what tells the planner to look again rather than the person to
        # wonder why a line they asked for did nothing.
        return _refused(exc.code, exc.words)
    return _refused(BAD_COMMAND, f"{line.text!r} was not carried out: {exc}")


def desktop_actor(platform: str | None = None) -> Any:
    """The actor this client drives the desktop with, or None when it cannot.

    One function answers "can this client drive?", and the packaged entry point,
    the `client` subcommand and Client's own default all call it. A second copy of
    this decision is how the packaged exe came to build its Dispatcher with no
    actor at all: it offered dry-run only and open() refused a drive session
    before the socket was ever opened, on every run it ever made.

    None is not a failure to start. A box that is not Windows, or a Windows
    session with no desktop to drive, still runs a dry-run session; it just
    cannot claim it will carry a line out.
    """
    import sys

    this = platform or sys.platform
    if this.startswith("linux"):
        from drishti.actor_linux import LinuxActor, have_actor

        # No X server is the ordinary headless case, not a failure to report: a
        # client on such a box is a dry-run client, and printing a sentence about it
        # would break the one-sentence contract a failed start has. Only an X server
        # that is there and still cannot be driven is worth a line.
        if not have_actor():
            return None
        try:
            # Built on the desktop thread, like the Windows actor: the object that
            # drives the desktop is made where it is used, not handed across.
            return desktop().build(LinuxActor, this)
        except Exception as exc:
            print(f"cannot drive this desktop: {type(exc).__name__}: {exc}", flush=True)
            return None
    if this != "win32":
        return None
    from drishti.actor import DesktopActor

    try:
        # The actor is built on the one thread that owns the COM apartment, and every
        # call to it is handed back to that thread. Built here instead, its handles
        # belong to a thread the apartment does not own, which is what the frozen
        # build refused when the call was moved to a pool thread and nothing else was.
        return desktop().build(DesktopActor)
    except Exception as exc:  # a Windows session with no desktop is still a client
        print(f"cannot drive this desktop: {type(exc).__name__}: {exc}", flush=True)
        return None


def element_centre(element: dict[str, Any]) -> tuple[int, int] | None:
    """The point a person would press: the centre of the control's box, in screen pixels.

    The table carries the box twice: `x, y, w, h` in the frame the model was shown, and
    `sx, sy, sw, sh` in screen pixels. A pointer only understands the second, so it is
    preferred; a table from an older client has only the first, and that is used as it
    always was. A box with no size is not a control on screen, and half a box is not a
    place, so both answer None.
    """
    numbers: list[int] = []
    keys = ("sx", "sy", "sw", "sh") if "sx" in element else ("x", "y", "w", "h")
    for key in keys:
        value = element.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        numbers.append(int(value))
    x, y, w, h = numbers
    if w <= 0 or h <= 0:
        return None
    return x + w // 2, y + h // 2


# A desktop line has no business taking two seconds: a focus, one SendInput and a
# read-back poll are all under it. A line that is still running after this long is written
# to the client's log, and again every few seconds until it returns - because the failure
# this instrument exists for is a call that never returns at all, and a line logged only
# on the way out would say nothing in exactly that case.
SLOW_LINE_S = 2.0
SLOW_EVERY_S = 5.0


def _screen_centre(element: dict[str, Any], x: int, y: int) -> tuple[int, int]:
    """The centre of the control in screen pixels, which is where a point lookup looks.

    The frame box is what the model was shown and the screen box is what a pointer can
    reach; the invoke is aimed at the second one. A row that arrived without it falls
    back to the centre the click would have used, because a route that cannot be aimed
    is not a route this code should invent coordinates for.
    """
    if all(key in element for key in ("sx", "sy", "sw", "sh")):
        return int(element["sx"]) + int(element["sw"]) // 2, int(element["sy"]) + int(element["sh"]) // 2
    return x, y


def _how(line: Line, observed: dict[str, Any]) -> None:
    """One line in the client's log saying how this line reached the app.

    Background mode's promise - the pointer stays yours - is a fact the client knows
    and the brain only hears about. Writing it here is what makes "say so in the log"
    true on the machine that did it: a person reading the log after a run can see, per
    line, whether the mouse was taken, and so can a check on a runner.
    """
    from ..act.background import short_honest

    said = short_honest(observed)
    words = str(observed.get("words") or "")
    if said and words:
        # The poster already says how many messages it posted and where; a check that
        # can read only "no pointer moved" cannot tell a click that posted nothing from
        # one that posted three messages nobody acted on.
        said = f"{said}: {words}"
    if said:
        _note(f"{line.text[:80]!r}: {said}")


def _note(text: str) -> None:
    """Write one line to the client's log, and never raise: a log must not stop a line."""
    try:
        from . import applog

        applog.write(text)
    except Exception:
        pass


async def _watch_line(text: str, started: float) -> None:
    """Say a line is still running, every few seconds, until the caller cancels this."""
    await asyncio.sleep(SLOW_LINE_S)
    while True:
        _note(f"still running after {time.monotonic() - started:.1f}s: {text[:120]!r}")
        await asyncio.sleep(SLOW_EVERY_S)


class Dispatcher:
    """Reads the brain's lines and hands each to whoever can carry it out."""

    def __init__(
        self,
        *,
        actor: Screen | None = None,
        drawings: Drawings | None = None,
        say: Any = None,
        mode: str = "dry-run",
        supports_elements: bool = False,
        driving: Any = None,
        beat_ms: int = drive.BEAT_MS,
        target_app: str = "",
    ) -> None:
        self.actor = actor
        self.drawings = drawings
        self.say = say
        self.mode = mode
        self.supports_elements = supports_elements
        # The one app this session acts in, when the client was started with one. It is
        # what Background mode posts to, and what makes "act on this app without taking
        # the screen" a sentence with a subject.
        self.target_app = target_app
        # The border that says the agent is driving, and the beat before an input
        # line. Both are optional so a client with no screen still drives: it just
        # does it without the person being told.
        self.driving = driving
        self.beat_ms = int(beat_ms)
        self.stopped: Callable[[], bool] = lambda: False

    @property
    def posts_input(self) -> bool:
        """Whether this client can act without taking the pointer and the focus.

        The actor is the only thing that knows: a Windows actor posts window messages,
        and a client with no such actor cannot. Asked before the mode is offered, so
        the person is never shown a mode this machine would silently carry out with
        the real pointer instead.
        """
        return bool(getattr(self.actor, "posts_input", False))

    async def run(self, cmd: dict[str, Any]) -> Outcome:
        """Carry out one command from `computer.commands`."""
        # A long line is typed in pieces, and each piece asks whether the person has
        # taken the keyboard back. The answer is the same one the kill switch gives,
        # read fresh on every command because the app assigns it after this object
        # exists.
        if self.actor is not None and hasattr(self.actor, "interrupted"):
            self.actor.interrupted = self.stopped
        line_text = str(cmd.get("line", ""))
        mode = str(cmd.get("mode") or self.mode)
        try:
            line = parse(line_text)
        except BadLine as bad:
            return _refused(bad.code, bad.words)

        if line.verb == "point":
            # A point asks for a mark on the screen, and this client has no overlay to
            # put one on. It used to be in the silent lane, so it was acknowledged as
            # "nothing to post" and the brain counted the mark as shown: a line the
            # client cannot carry out, answered as though it had. The lane a line is in
            # does not decide this - whether anything here can show it does. Refused
            # before the dry-run answer too, because a dry run that says "would run"
            # over a mark this client can never show is the same false claim.
            return _refused(NO_POINTER, f"this client cannot show a pointer mark, so {line.text!r} was not shown")

        if line.lane == "silent":
            # say, done, note, task, inspect: the brain says these to itself and
            # wants only to know they arrived.
            return Outcome(True, {"via": "noop", "did": f"{line.verb}: nothing to post"})

        if mode == "dry-run":
            # Never posts input, in any lane. The brain shows this as a plan.
            return Outcome(True, {"via": "dry-run", "planned": [line_text], "did": f"would run {line_text}"})
        if mode == "background" and line.lane == "input" and not self.posts_input:
            # The one refusal this lane exists for: a client that cannot post messages
            # must not answer a Background line with the real pointer. It says what is
            # missing instead, and the person can run the line in Drive mode knowingly.
            return _refused(
                NO_BACKGROUND,
                f"this client cannot post input to an app, so {line.text!r} was not run: "
                "Background mode would have taken the mouse, and it says so rather than doing it",
            )

        if line.lane == "draw":
            return await self._draw(line)
        if line.lane == "wait":
            return await self._wait(cmd, line)
        if line.lane == "file":
            return await self._file(cmd, line)
        if line.lane == "element":
            return await self._element(cmd, line)
        return await self._input(cmd, line)

    async def _beat(self, line: Line) -> None:
        """The deliberate pause before an input line, with the border already up.

        The click mark is placed by the sink before this is reached, so the eye has
        something to follow for the whole of the wait. Nothing is posted here.
        """
        beat = drive.beat_for(line.verb, line.lane, ms=self.beat_ms)
        if beat is None:
            return
        if self.driving is not None:
            self.driving.act(beat.words)
        await asyncio.sleep(beat.seconds)

    # -- the lanes ----------------------------------------------------------

    async def _draw(self, line: Line) -> Outcome:
        if self.drawings is None:
            return _refused(DRAW_PAUSED, f"this client has no drawing layer, so {line.verb} cannot be drawn")
        try:
            done = self.drawings.draw(line.text)
        except Exception as exc:
            return _refused(DRAW_PAUSED, f"the drawing layer refused {line.verb}: {exc}")
        return Outcome(True, {"via": "overlay", **dict(done)})

    async def _wait(self, cmd: dict[str, Any], line: Line) -> Outcome:
        """Time passing, or the screen reaching the state a line expects.

        A sleep posts nothing and is answered here. A wait for a window, for text, or
        for a control to stop being greyed out is spent looking at the screen, so it
        belongs to the actor that owns the screen - and it runs off the event loop,
        because ten seconds of looking is ten seconds in which this session's socket
        would stop being answered. That is the same fault a long line of typing had,
        and it is not repeated in the one verb that is defined by being slow.
        """
        kind = str(line.args.get("kind") or "ms")
        if kind == "ms":
            await asyncio.sleep(int(line.args.get("ms") or 0) / 1000)
            return Outcome(True, {"via": "noop", "did": f"waited {line.args.get('ms')} ms"})
        if self.actor is None:
            return _refused(NO_TARGET_APP, f"this client has no desktop to watch, so {line.text!r} was not run")
        if not hasattr(self.actor, "wait"):
            return _refused(BAD_COMMAND, f"this client cannot wait for {kind} yet, so {line.text!r} was not run")
        item = {"line": line.text, "mode": cmd.get("mode") or self.mode}
        try:
            done = await on_the_desktop(self.actor.run, item)
        except Exception as exc:
            return _actor_refusal(exc, line)
        observed = dict(done)
        observed.setdefault("did", line.text)
        _how(line, observed)
        return Outcome(True, observed)

    async def _file(self, cmd: dict[str, Any], line: Line) -> Outcome:
        """A line that changes the machine instead of the screen: a command, a file.

        It runs off the event loop, like a wait does: a command is allowed a minute and
        the session's socket has to keep being answered while it runs. The line is not
        an input line, so there is no beat before it - nothing is about to be typed
        into anybody's window.
        """
        if self.actor is None:
            return _refused(
                NO_TARGET_APP, f"this client has nothing that can run a command, so {line.text!r} was not run"
            )
        item = {"line": line.text, "mode": cmd.get("mode") or self.mode}
        try:
            done = await on_the_desktop(self.actor.run, item)
        except Exception as exc:
            return _actor_refusal(exc, line)
        observed = dict(done)
        observed.setdefault("did", line.text)
        _how(line, observed)
        return Outcome(True, observed)

    async def _element(self, cmd: dict[str, Any], line: Line) -> Outcome:
        element = cmd.get("element")
        if not isinstance(element, dict) or "table" not in element or "n" not in element:
            return _refused(BAD_COMMAND, f"{line.text!r} arrived without the element it names")
        if self.actor is None:
            return _refused(NO_TARGET_APP, f"this client has no desktop to act on, so {line.text!r} was not run")
        if str(cmd.get("mode") or self.mode) == "background" and not self.posts_input:
            # The element lane presses by a point, so it has the same rule as the input
            # lane: a client with no way to post must not answer a Background line with
            # the real pointer. Checked here too because this lane does not pass through
            # the input lane's refusal.
            return _refused(
                NO_BACKGROUND,
                f"this client cannot post input to an app, so {line.text!r} was not run: "
                "Background mode would have taken the mouse, and it says so rather than doing it",
            )
        if not self.supports_elements:
            # Ours cannot press, type into or focus an element yet. Saying so is
            # the difference between a refusal and a task that quietly did nothing.
            return _refused(
                OFF_TARGET_ELEMENT,
                f"this client cannot act on element #{element['n']} yet, so {line.text!r} was not run",
            )
        centre = element_centre(element)
        if centre is None:
            # A name without a box is not a control anybody can press. Refused rather
            # than guessed at: a click in the wrong place is worse than a line that did
            # not run, and this line would otherwise be counted as carried out.
            return _refused(
                OFF_TARGET_ELEMENT,
                f"element #{element['n']} arrived without its box, so {line.text!r} was not run",
            )
        await self._beat(line)
        return await self._act_on(centre, line, element)

    async def _input(self, cmd: dict[str, Any], line: Line) -> Outcome:
        if self.actor is None:
            return _refused(NO_TARGET_APP, f"this client has no desktop to act on, so {line.text!r} was not run")
        # The beat belongs to an action that is really about to be posted: a line
        # that is going to be refused shows nothing, because nothing will happen.
        await self._beat(line)
        return await self._run_actor(cmd, line)

    async def _act_on(self, centre: tuple[int, int], line: Line, element: dict[str, Any]) -> Outcome:
        """Carry out an element line at the centre of the control it names.

        The control is pressed by its box, not through the accessibility interface: the
        box travelled with the line, and the brain re-read it from a fresh table
        immediately before sending. The acknowledgement names the control and the point,
        because "a click happened" is the same sentence whether it landed on Save or on
        Close. Whether the control acted is the brain's change check, not this line's.
        """
        x, y = centre
        name = str(element.get("title") or element.get("name") or element.get("role") or "")
        # WHERE THE PRESS WILL GO, in one line. Run 50614837714 named the button the
        # client itself numbers #2, measured its box centre over the button's own handle,
        # and the actor still posted to the form - so the box that arrived is not the box
        # that was measured, and nothing in the log could say which of the two numbers was
        # used. This says it: both boxes and the point the actor is handed.
        # WHAT the row is, not only where it is. Run 51039022116 pressed #2 three times and
        # the line said only boxes: the row was a 22x22 box while the control the check had
        # numbered #2 measured 240x64, and nothing in the log named the control that was
        # actually invoked. The role and title make the subject visible beside the point.
        print(
            f"element press: #{element.get('n')} "
            f"role={element.get('role')!r} title={element.get('title') or element.get('name') or ''!r} "
            f"frame=({element.get('x')},{element.get('y')},{element.get('w')},{element.get('h')}) "
            f"screen=({element.get('sx')},{element.get('sy')},{element.get('sw')},{element.get('sh')}) "
            f"-> centre ({x},{y})",
            flush=True,
        )
        what = f"#{element['n']} {name!r} at ({x},{y})"
        # THE CONTROL'S OWN PRESS FIRST, aimed at the box the table measured. A posted
        # mouse message is what this used to be, and a WinForms control turns one into
        # nothing: run 51011540992 named the button #2, posted to the form, and the
        # window's own counter stayed at zero while the answer said "sent". InvokePattern
        # is the call the control publishes for exactly this - no pointer, no keys,
        # nothing taken from the person - and the sentence below says which route ran, so
        # an invoke can never be read as a posted click or the other way round.
        route = ""
        if line.verb == "press #":
            sx, sy = _screen_centre(element, x, y)
            try:
                from ..structure.reader import invoke_at_point

                invoked, why = await on_the_desktop(invoke_at_point, sx, sy)
            except Exception as exc:  # a helper that is not there is a route not taken
                invoked, why = False, f"{type(exc).__name__}: {exc}"
            if invoked:
                observed = {
                    "did": f"pressed {what}",
                    "pointer": "untouched",
                    "route": "invoke",
                }
                _how(line, observed)
                return Outcome(True, observed)
            route = f"the control publishes no invoke pattern ({why})"
        click = Line(verb="click", lane="input", text=f"click {x} {y}")
        pressed = await self._run_actor({"line": click.text}, click)
        if not pressed.ok:
            return pressed
        observed = dict(pressed.observed)
        if route:
            observed["route"] = route
        observed["did"] = f"pressed {what}" if line.verb == "press #" else f"focused {what}"
        if line.verb != "type #":
            return Outcome(True, observed)
        text = str(line.args.get("text", ""))
        typed_line = Line(verb="type", lane="input", args={"text": text}, text=f'type "{text}"')
        typed = await self._run_actor({"line": typed_line.text}, typed_line)
        if not typed.ok:
            return typed
        observed = dict(typed.observed)
        observed["did"] = f"typed into {what}"
        return Outcome(True, observed)

    async def _run_actor(self, cmd: dict[str, Any], line: Line) -> Outcome:
        assert self.actor is not None
        if "expected_text_focus" in cmd:
            from drishti.engine.confirmtarget import matches_text_focus

            if line.verb != "type" or not await matches_text_focus(cmd["expected_text_focus"]):
                return _refused(STALE_TARGET, "the focused text field changed before typing")
        if "confirmed_target" in cmd:
            from drishti.engine.confirmtarget import matches_binding

            if not await matches_binding(cmd["confirmed_target"]):
                return _refused(STALE_TARGET, "the control changed after it was confirmed")
        if self.stopped():
            return _refused("stopped", "Esc was pressed twice, so this line did not run")
        item = {"line": line.text, "mode": cmd.get("mode") or self.mode}
        if self.target_app:
            item["target_app"] = self.target_app
        if "element" in cmd:
            item["element"] = cmd["element"]
        if "confirmed_target" in cmd or "expected_text_focus" in cmd:
            item["preserve_focus"] = True
        # Off the loop: the line takes as long as the desktop takes, and the loop has a
        # socket to keep answering - the keepalive included - while it does. A watchdog
        # on the loop says so in the log for as long as it is still running, so a call
        # that never comes back names itself instead of leaving an exit code to guess at.
        started = time.monotonic()
        watcher = asyncio.create_task(_watch_line(line.text, started))
        try:
            done = await on_the_desktop(self.actor.run, item)
        except Exception as exc:
            return _actor_refusal(exc, line)
        finally:
            watcher.cancel()
        observed = dict(done)
        observed.setdefault("did", line.text)
        _how(line, observed)
        return Outcome(True, observed)
