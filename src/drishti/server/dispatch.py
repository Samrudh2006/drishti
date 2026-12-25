"""Per-run bridge from the streaming planner to an acknowledging client."""

import base64
import sys
import math
from contextlib import suppress
from io import BytesIO
from collections.abc import Callable
from typing import Any, cast

from PIL import Image
from drishti import draw
from drishti import endings
from drishti.act.backend import DryRunBackend
from drishti.act.executor import Executor, ExecResult
from drishti.brain.loop import NO_ACKNOWLEDGEMENT, STOPPED_BEFORE_SEND, Brain
from drishti.clock import ActionTiming
from drishti.engine.limits import ACTION_LIMIT_ERROR, session_action_rate
from drishti.engine.commands import (
    COORD_VERBS,
    ELEMENT_REF_VERBS,
    GUIDE_VERBS,
    MUTATING,
    Command,
    parse_line,
)
from drishti.elements import _clean_text
from drishti.engine import confirmwire
from drishti.engine.framespace import scaled_command
from drishti.engine.safety import MODIFIER_KEYS, SafetyGate
from drishti.engine.routines import Recording


def target(cmd: Any, frame: Any) -> dict[str, Any] | None:
    if cmd.verb in ELEMENT_REF_VERBS:
        el = cmd.args["element"]
        return dict(x=el["x"] + el["w"] // 2, y=el["y"] + el["h"] // 2, display=frame.meta.get("display", 0))
    if cmd.verb not in COORD_VERBS:
        return None
    a = cmd.args
    return dict(
        x=a.get("x", a.get("x1")),
        y=a.get("y", a.get("y1")),
        display=frame.meta.get("display", 0),
    )


CLIPBOARD_NOTICE = "I copied a picture to your clipboard. It replaced what you had copied before."


def crop_png(frame: Any, a: Any) -> dict[str, Any] | None:
    """`copy X Y W H`: that region of `frame` as a base64 PNG with its size,
    clipped to the frame, or None when nothing of it is inside."""
    try:
        img = Image.open(BytesIO(frame.jpeg))
        box = (max(0, a["x"]), max(0, a["y"]), min(img.width, a["x"] + a["w"]), min(img.height, a["y"] + a["h"]))
        if box[2] - box[0] < 2 or box[3] - box[1] < 2:
            return None
        crop = img.crop(box).convert("RGB")
        buf = BytesIO()
        crop.save(buf, "PNG")
    except Exception:
        return None
    return dict(png=base64.b64encode(buf.getvalue()).decode("ascii"), width=crop.width, height=crop.height)


# How long the client is given to take a fresh picture after a person answers a
# confirmation. The line a confirmation approved is judged on a look taken after the
# answer, never on the frame the question was built on: a person can take a minute to
# answer, and the screen they were looking at while they decided is not the screen the
# line will act on. Short, because the capture is already running - this waits for the
# next frame, it does not ask for a slow one.
LOOK_AFTER_ANSWER_S = 2.0

# The answer arrived and no picture was taken after it. Refused rather than acted on
# from the old frame: the whole point of the question is that the person looked, and a
# look the brain cannot see is not one it can act on.
NO_LOOK_SINCE_THE_ANSWER = "no_look_since_the_answer"


def stale(cmd: Any, frame: Any, latest: Any, now: float) -> bool:
    if cmd.verb in ELEMENT_REF_VERBS:
        return False  # the client re-reads the element itself before acting
    point = target(cmd, frame)
    if not point or latest is frame or now - frame.t <= 1.5:
        return False
    if (frame.width, frame.height, frame.meta.get("display")) != (
        latest.width,
        latest.height,
        latest.meta.get("display"),
    ):
        return True
    if frame.jpeg == latest.jpeg:
        return False
    x, y = point["x"], point["y"]
    u, v = cmd.args.get("x2", x), cmd.args.get("y2", y)
    box = (min(x, u) - 8, min(y, v) - 8, max(x, u) + 9, max(y, v) + 9)

    def pixels(f: Any) -> bytes:
        with Image.open(BytesIO(f.jpeg)) as im:
            return im.crop(box).tobytes()

    return pixels(frame) != pixels(latest)


class WireGate(SafetyGate):
    def __init__(self, session: Any, decider: Any) -> None:
        self.s = session
        cfg = session.cfg
        live = session.mode != "dry-run"
        super().__init__(
            decider,
            live=live,
            confirm=self.ask,
            threshold=cfg.risk_threshold,
            timeout_s=cfg.risk_timeout_s,
            # risk_check = "off" only applies to dry runs. In background and
            # drive mode, sends, deletes, purchases, payments and credentials
            # are always risk-checked, whatever the config file says.
            mode=cfg.risk_check if not live else "mutating",
            confirmations=getattr(session, "confirmations", True),
            platform=getattr(session, "platform", None),
            fast_path=cfg.risk_fast_path,
            # The per-app permission levels this session reads: what may be done in one
            # app, and what may not be done in the next.
            permissions=getattr(session, "app_permissions", None),
        )

        self.held = session.held
        self.desktop_app = lambda: str(
            (getattr(session, "target_app", None) if session.mode == "background" else None)
            or session.state.get("frontmost_app")
            or ""
        )
        if getattr(session, "tasks", None) is not None:
            self.audit_preference = lambda reason: session.tasks.audit_approval(
                reason, getattr(session, "line_task", None)
            )

    def reported_held(self) -> set[str]:
        """Keys the client says are down (client.state `held`), named as the
        gate names them (mouse_left is the mouse). A report the gate cannot
        read counts as every modifier held."""
        names = self.s.state.get("held") or []
        if not isinstance(names, list) or not all(isinstance(k, str) for k in names):
            return set(MODIFIER_KEYS)
        return {"mouse" if k.startswith("mouse") else k for k in names}

    # The gate's own held set holds only keys it approved; the client
    # reports what is really down. After a desync (a reconnect with cmd
    # still down, the set cleared on Paused or Listening) either can miss a
    # key, so a key either one holds counts: `press delete` under a reported
    # cmd asks like `press cmd+delete`.
    def held_keys(self, held: Any = ()) -> Any:
        return super().held_keys(set(held) | self.reported_held())

    def mouse_held(self, held: Any = ()) -> Any:
        return super().mouse_held(set(held) | self.reported_held())

    async def ask(self, cmd: Any, verdict: Any) -> bool:
        approved = await confirmwire.ask(self.s, cmd, verdict, self.held)
        # How the person answered rides to the gate with the yes: the lock it keeps
        # (`engine/personlock.py`) mints authority only from an answer that says a
        # person gave it, and a yes that says nothing mints nothing.
        self.confirm_how = getattr(self.s, "last_answer_how", "none") or "none"
        self.confirm_id = getattr(self.s, "last_confirm_id", "") or ""
        return approved

    async def finalize(self, cmd: Any, v: Any) -> Any:
        v = self.ordered_verdict(cmd, v)
        s = self.s
        await s.emit(
            "computer.safety.finished",
            cmd_id=s.cmd_id,
            outcome="block" if v.action == "deny" else v.action,
            risk=v.risk,
            reason=v.reason,
        )
        return await super().finalize(cmd, v)


class ConsentNeeded(ValueError):
    """The run has not been allowed to look at the screen yet.

    Raised where a task or a call would start the capture, before a frame is made.
    The person's answer is the only thing that clears it, so a client that cannot
    show the question gets the sentence instead of a session that never looks.
    """

    MESSAGE = (
        "I have not looked at the screen yet: the first picture waits for your yes. "
        "Open Drishti's panel to see what it would send and where, then answer there."
    )

    def __init__(self, message: str = MESSAGE) -> None:
        super().__init__(message)


class DryRunOnly(ValueError):
    """A scripted (fake:) planner asked to act outside dry-run."""

    MESSAGE = (
        "The Demo model is scripted and runs in dry-run only. "
        "Switch to Dry-run, or pick a real model for Background or Drive."
    )

    def __init__(self, message: str = MESSAGE):
        super().__init__(message)


# How the apps name each keyed vendor (Settings > Models).
VENDOR_NAMES = {
    "openrouter": "OpenRouter",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "gemini": "Gemini",
    "deepseek": "DeepSeek",
    "vercel": "Vercel AI Gateway",
    "typesafe": "Typesafe",
}


class MissingKey(ValueError):
    """The chosen model needs an API key that is not set (code `missing_key`).

    Configuration, not a failure: no provider was called, so the ending names every way
    to a model - the one that needs no key, the one that bills nothing, and the key
    itself - rather than one vendor's. A key that exists and is rejected is the other
    state, and its sentence is the provider's own. `endings.no_key_ending` says why the
    two are kept apart.

    The message leads with "No key for <provider>." so it survives the Mac overlay's
    40 characters."""

    def __init__(self, vendor: str, env: str):
        self.vendor, self.env = vendor, env
        name = VENDOR_NAMES.get(vendor, vendor)
        super().__init__(endings.no_key_ending(name, env))


SCRIPTED_VENDORS = {"fake"}


def scripted(spec: str | None) -> bool:
    """True for providers that replay a fixed script instead of looking at the screen."""
    return (spec or "").partition(":")[0].strip().lower() in SCRIPTED_VENDORS


class WireSink(Executor):
    def __init__(self, session: Any, scripted: bool = False) -> None:
        super().__init__(DryRunBackend(), session.clock)
        self.s = session
        self.rate = session_action_rate(session)
        # Set when a scripted planner drives this sink: its lines never leave dry-run.
        self.scripted = scripted
        self.clipboard_said = False
        # The brain's stop check (SessionBrain sets it): asked again after the
        # last await before a line is posted.
        self.stopping: Callable[[], bool] = lambda: False

    async def execute(self, cmd: Any, frame: Any) -> Any:
        s = self.s
        if self.scripted and not s.scripted_ok(s.mode):
            return ExecResult(cmd, error="dry_run_only: this run is a dry run, so nothing was posted")
        if s.mode == "guide" and cmd.verb not in GUIDE_VERBS:
            # The brain refuses these first; this holds even if a caller skips it. The
            # sentence is the one a person reads, so it says what the mode does not do
            # and how to leave it.
            return ExecResult(cmd, error="guide_mode: Guide mode shows and does not act, so the line was not sent")
        if cmd.verb == "say":
            await s.emit("say", text=cmd.args["text"])
        if cmd.verb == "task":
            await s.publish_tasks()
        if s.local:
            if s.mode != "dry-run" and not self.rate.take(cmd, s.clock.now()):
                return ExecResult(cmd, error=ACTION_LIMIT_ERROR)
            s.sent_cmd_id = s.cmd_id  # runs here, in the brain: not withdrawn
            res = await super().execute(cmd, frame)
            if cmd.verb == "scroll" and res.error is None:
                s.last_scroll = (s.clock.now(), cmd.args["dx"], cmd.args["dy"])
            return res
        s.validate_mode(s.mode)
        answered_at = getattr(s, "answered_at", None)
        if answered_at is not None:
            # A confirmation was answered. The line is judged on a picture taken after
            # that answer, and on no other: waiting for one is the whole rule, and a
            # client that does not send one gets a refusal rather than the old frame.
            s.answered_at = None
            look = await s.ring.wait_for(lambda held: held.t >= answered_at, LOOK_AFTER_ANSWER_S)
            if look is None:
                return ExecResult(cmd, error=NO_LOOK_SINCE_THE_ANSWER)
            frame = look
        if stale(cmd, frame, s.ring.newest(), s.clock.now()):
            return ExecResult(
                cmd, error="stale_target: the screen changed between the read and the line, so it was not sent"
            )
        if cmd.verb == "inspect":
            # The rect the ink is planned at, in the numbers the client reads.
            # A run that puts ink in the wrong place is a space question - page
            # space or frame space - and these four numbers are what tells them
            # apart. stderr, so it never lands in the answer.
            print(f"ink: emitted rect {cmd.args!r} ttl 1200ms", file=sys.stderr, flush=True)
            await s.emit("ink.draw", shape="rect", params=cmd.args, color="#4285ff", ttl_ms=1200)
        item = dict(
            cmd_id=s.cmd_id,
            line=cmd.raw,
            seq=frame.seq,
            frame_seq=frame.seq,
            mode=s.mode,
        )
        if cmd.verb == "type" and (focus_id := cmd.args.get("_native_focus_id")):
            item["native_focus_id"] = focus_id
        if point := target(cmd, frame):
            item["target"] = point
        if cmd.verb == "copy":
            # The picture is cut from the frame the model looked at, so it is
            # exactly what it asked for and nothing the client did not send.
            image = crop_png(frame, cmd.args)
            if image is None:
                return ExecResult(cmd, error="bad_command: nothing to copy in that region")
            item["image"] = image
        if cmd.verb in ELEMENT_REF_VERBS:
            if cmd.args.get("table") is None:
                return ExecResult(
                    cmd, error="no_element_table: this client sent no control list, so a numbered line cannot run"
                )
            # The client resolves #N in this table and re-reads the element. The box
            # travels with it when the brain has one, so both sinks post the same
            # message: a client that acts on a control presses the centre of the box
            # this line was checked against, and a client that re-reads it still has
            # the table and the number. tests/test_sink_ours.py holds the two sinks to
            # the same payload, and it is right to.
            element = cmd.args.get("element")
            item["element"] = dict(
                element if isinstance(element, dict) else {},
                table=cmd.args["table"],
                n=cmd.args["el"],
            )
            if cmd.args.get("ax_only"):
                # The line took the gate's fast path: no click or keys at the
                # element's centre if AX focus fails (ax_focus_failed).
                item["ax_only"] = True
        decided = s.clock.now()
        await s.label("Working")
        if self.stopping():
            # A stop or interrupt landed while the label went out: post nothing.
            return ExecResult(cmd, error=STOPPED_BEFORE_SEND)
        if s.mode != "dry-run" and not self.rate.take(cmd, s.clock.now()):
            return ExecResult(cmd, error=ACTION_LIMIT_ERROR)
        s.sent_cmd_id = s.cmd_id
        reply = await s.request(s.cmd_id, "computer.commands", 30, cmds=[item])
        if reply is None:
            # Posted, and nothing came back: the client's answer timed out or the socket
            # went away under it. The line may have run, and only the person can tell by
            # looking, so this is its own outcome rather than a failure.
            return ExecResult(cmd, error=NO_ACKNOWLEDGEMENT)
        if reply.get("ok") is not True:
            return ExecResult(cmd, error=reply.get("error") or "refused by the app")
        if cmd.verb in MUTATING:
            acked = s.clock.now()
            s.acted.append((acked, cmd.verb, cmd.raw))
            s.action_times.append(
                dict(
                    line=cmd.raw,
                    frame_t=frame.t,
                    decided_t=decided,
                    posted_t=client_to_session(reply.get("at"), s.ring.newest()),
                    acked_t=acked,
                )
            )
        if cmd.verb == "copy" and s.mode != "dry-run" and not self.clipboard_said:
            # The picture replaced whatever the user had copied: say so, once per task.
            self.clipboard_said = True
            await s.emit("say", text=CLIPBOARD_NOTICE)
        if cmd.verb == "scroll":  # "again" / "a little more" repeat it (instant.py)
            s.last_scroll = (s.clock.now(), cmd.args["dx"], cmd.args["dy"])
        at = reply.get("at")
        client_t = (
            float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and math.isfinite(at) else None
        )
        return ExecResult(cmd, posted_t=s.clock.now(), posted_client_t=client_t)


# Client refusals the planner can work around. Nothing was posted for any of
# them, so another turn is safe. A safety denial, a failed post or anything
# unknown still stops the task, and so does every refusal in Drive mode, where
# the real pointer and keyboard are in play.
RECOVERY_HINTS = {
    "no_target_app": 'no app is receiving input yet. Write open "App name" for the app you need, or click '
    "inside one of its windows first; system-wide shortcuts such as Spotlight do not work here.",
    "open_not_found": "no app or folder has that name on this computer. Use the exact app name, or do the job "
    "in an app that is already open.",
    "off_target_app": "this session is limited to one app, so another app or a folder cannot be opened. Do the "
    "task inside the shared app, or tell the user with say what you need them to share.",
    "element_disabled": "that element is disabled right now. Look at the screenshot for what must happen first.",
    "off_target_element": "that element is not in the app you are working in. Use the elements listed this turn.",
}
MAX_RECOVERIES = 2  # refusals in a row before the task stops
FOCUS_REPORT_LAG_S = 1.2  # a client.state this long after a focus move reflects it


def _cmd_serial(cmd_id: Any) -> int:
    """c_000000000012 -> 12; 0 for anything else (no command run yet)."""
    if isinstance(cmd_id, str) and cmd_id.startswith("c_") and cmd_id[2:].isdigit() and len(cmd_id) <= 24:
        return int(cmd_id[2:])
    return 0


def recoverable(error: Any, mode: Any) -> str | None:
    """The planner hint for a client refusal it may recover from, else None."""
    if not isinstance(error, str) or mode not in ("background", "dry-run"):
        return None
    return RECOVERY_HINTS.get(error.split(":")[0].strip())


def client_to_session(at: Any, frame: Any) -> float | None:
    """A client-clock time on the session clock, offset by the newest frame
    (its client timestamp vs when it reached the brain; on loopback the
    upload time, a few ms, is the error). None without both."""
    client_ts = frame.meta.get("client_ts") if frame is not None else None
    if not isinstance(at, (int, float)) or not isinstance(client_ts, (int, float)):
        return None
    return float(at + (frame.t - client_ts))


class SessionBrain(Brain):
    @property
    def _sink(self) -> Any:
        """Our sink. The vendored Brain types its executor as a narrower
        protocol, which does not know the session it belongs to."""
        return self.executor

    recording: Recording | None = None
    _recoveries = 0
    stops_on_refused_line = False  # _dispatch below stops or recovers on each line

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if isinstance(self.executor, WireSink):
            self._sink.stopping = self._stopping

    def frontmost_app(self) -> Any:
        """The client's last report (client.state); None in Private mode when
        another app is in front, or before the first report."""
        name = self._sink.s.state.get("frontmost_app")
        return name if isinstance(name, str) else None

    def notes_app(self) -> Any:
        """The target app when the session has one (input goes only there),
        else the app the client reports in front."""
        return self._sink.s.target_app or self.frontmost_app()

    def _note_focus_moved(self) -> None:
        # Kept on the session, not this brain: each task (and each Insert)
        # gets a new brain, and the client's report may predate any of them.
        super()._note_focus_moved()
        s = self._sink.s
        s.focus_moved_t = self._focus_moved_t
        s.focus_moved_serial = s.serial

    def client_focus(self) -> Any:
        """The focused element of the target app (the frontmost app without
        one) from the client's last client.state `ax_focus`: {role, title,
        context?}, where context is the title and text of the dialog around
        it. Untrusted app text, read only by the safety gate.

        None when the report may predate the last line that moved focus.
        `after_cmd` names the last command the client had run when it started
        reading focus; a focus-moving line with a later id makes the report
        stale however recently it arrived (a slow read reports old focus).
        A report without `after_cmd` counts only before any line moved focus.
        Also, a report counts only once it arrived FOCUS_REPORT_LAG_S after
        that line ran."""
        s = self._sink.s
        if getattr(s, "state_t", 0.0) < getattr(s, "focus_moved_t", 0.0) + FOCUS_REPORT_LAG_S:
            return None
        f = s.state.get("ax_focus")
        if not isinstance(f, dict):
            return None
        after = _cmd_serial(f.get("after_cmd"))
        if after < getattr(s, "focus_moved_serial", 0) or after > s.serial:
            # Older than the last focus move, or naming a command this
            # session never sent (c_999999999999): not a report to trust.
            return None
        role, title, context = (_clean_text(f.get(k)) for k in ("role", "title", "context"))
        if not role:
            return None
        el: dict[str, Any] = {"role": role[:64]}
        if title:
            el["title"] = title
        if context:
            el["dialog"] = context
        if f.get("is_password") is True:
            el["is_password"] = True
        if isinstance(f.get("subrole"), str):
            el["subrole"] = f["subrole"][:64]
        if f.get("native_focus") is True:
            el["native_focus"] = True
        if isinstance(token := f.get("native_focus_id"), str) and len(token) == 32:
            el["native_focus_id"] = token
        return el

    async def _dispatch(self, cmd: Any, timing: Any, frame: Any, assessment: Any = None, plan: Any = None) -> Any:
        if cmd.verb == "point" or self.refuses(cmd):
            # Not sent to the client: the pointer lane returns lines, and each
            # one comes back through this method (cmd id, gate, client ack).
            # Guide mode refuses acting lines before they get a command id.
            return await Brain._dispatch(self, cmd, timing, frame, assessment, plan)
        s = self._sink.s
        if (self.interrupted.is_set() or self.killswitch.stopped) and not self._releasing:
            self._not_run(cmd)
            if assessment:
                assessment.cancel()
            return
        if self.refuses_draw(cmd, timing, assessment):
            return  # over a limit or not drawable on this client: no command id, the run goes on
        if self.skips_past_stroke_limit(cmd, timing, assessment):
            return  # past this turn's mouse-drawing limit: no command id, the run goes on next turn
        if not s.local:
            self.executor.held.keys = list(s.state.get("held", []))
        s.serial += 1
        s.cmd_id = f"c_{s.serial:012d}"
        # Where the line will act, so the overlay can fly there while the gate
        # decides (feedback only: nothing is posted before the gate allows it,
        # and a denied or stopped line never reaches the client).
        preview = target(cmd, frame) if cmd.verb in MUTATING and cmd.verb != "copy" and s.mode != "guide" else None
        cmd_id = s.cmd_id
        if preview:
            await s.emit("computer.safety.started", cmd_id=cmd_id, target=preview, frame_seq=frame.seq)
        else:
            await s.emit("computer.safety.started", cmd_id=cmd_id)
        try:
            await super()._dispatch(cmd, timing, frame, assessment, plan)
        finally:
            if preview and s.sent_cmd_id != cmd_id:
                # It showed where it would act but never went out (blocked,
                # declined, stale target, repeat guard, stopped): the client
                # takes the overlay back instead of leaving it on that target.
                with suppress(Exception):
                    await s.emit("computer.safety.finished", cmd_id=cmd_id, withdrawn=True)
        timing.extra["cmd_id"] = s.cmd_id
        await self.report(timing)
        if timing.extra.get("repeat_skipped") or timing.extra.get("skipped"):
            # The repeat guard skipped it, or a stop landed while it was gated
            # and it was never sent: the stop or interrupt already in force
            # decides what happens next.
            return
        error = timing.extra.get("error")
        if error and cmd.verb in draw.ALL_DRAW_VERBS:
            # A drawing the client could not show (over a password field, too
            # many on screen, drawing paused): the model gets the feedback
            # line, nothing was acted on, the run goes on.
            return
        if error or timing.extra.get("verdict") == "deny":
            self._done_summary = None
            if error:
                # The line never ran and the client said why. Recorded on the run, because
                # this is the only place that knows: a line the client refused leaves no
                # other trace, and the ending is the one place the person can read it.
                # Recording changes nothing else - the verdict below still decides the
                # stop, and the status the run ends in is the same one it ended in before.
                self.refusals.append(f"{cmd.raw}: {error}")
            # A previous click may have succeeded. Its screen cannot verify the refused step.
            self._refused_turn = True
            self.interrupt("command rejected")
            if str(error).split(":")[0].strip() == "stale_target":
                if not await s.ring.wait_for(lambda f: f.seq > frame.seq, 5):
                    self.killswitch.trigger("no fresh frame")
            elif (hint := recoverable(error, s.mode)) and self._recoveries < MAX_RECOVERIES:
                # The client refused the line and posted nothing: tell the
                # planner why and let it try another way on the next turn.
                self._recoveries += 1
                self.feedback.append(f"{cmd.raw} did not run ({error.split(':')[0]}): {hint}")
            else:
                self.killswitch.trigger("command failed or denied")
        elif cmd.verb == "note":
            await s.publish_tasks()
        elif cmd.verb in MUTATING:
            self._recoveries = 0
            if self.recording is not None and timing.extra.get("verdict") in ("allow", "confirm"):
                hit = None
                if cmd.verb in COORD_VERBS:
                    x, y = ("x1", "y1") if cmd.verb == "drag" else ("x", "y")
                    hit = self._hit(cmd.args[x], cmd.args[y])
                self.recording.acknowledge(cmd, hit)

    async def report(self, timing: Any) -> Any:
        c = timing.clocks()
        await self._sink.s.emit(
            "clock.report",
            cmd_id=timing.extra["cmd_id"],
            obs=c["observation"],
            net=c["transport"],
            inf=c["inference"],
            line=c["line"],
            disp=c["dispatch"],
            app=c["app_response"],
            fb=c["feedback"],
        )

    async def report_updates(self) -> Any:
        """Re-send clocks that gained app response or feedback since."""
        for t in self.timings:
            if t.app_response_t is not None and t.extra.get("reported") != (
                t.app_response_t,
                t.feedback_t,
            ):
                await self.report(t)
                t.extra["reported"] = (t.app_response_t, t.feedback_t)

    async def _turn(self, turn: Any) -> Any:
        result = await super()._turn(turn)
        await self.report_updates()
        return result

    async def run(self, task: Any) -> Any:
        result = await super().run(task)
        await self.report_updates()
        return result

    def _frame_display(self, frame: Any) -> Any:
        """The display a frame came from, as the frame-space conversion needs it."""
        from types import SimpleNamespace

        wanted = (frame.meta or {}).get("display", 0)
        # The geometry arrives in session.create and lives on the session, not on
        # the brain: the brain reaches it through its sink, the same way every
        # other piece of client state here is reached.
        displays = getattr(getattr(getattr(self, "_sink", None), "s", None), "displays", None) or {}
        info = displays.get(wanted) or displays.get(0)
        if not isinstance(info, dict):
            return None
        width = info.get("width_pt")
        height = info.get("height_pt")
        if not isinstance(width, (int, float)) or not isinstance(height, (int, float)):
            return None
        return SimpleNamespace(width_pt=float(width), height_pt=float(height))

    async def raw(self, lines: Any) -> Any:
        frame = self.ring.newest()
        if not frame or not lines:
            raise ValueError("need a frame and at least one command")
        table = self.elements.for_frame(frame.width, frame.height) if self.elements else None
        commands = [parse_line(line, width=frame.width, height=frame.height, elements=table) for line in lines]
        # A model line is written in the frame it saw; this lane parses those lines
        # outside the engine adapter, so it converts them the same way the adapter
        # does, once, before anything is posted.
        display = self._frame_display(frame)
        if any(not isinstance(c, Command) or "\n" in line or "\r" in line for c, line in zip(commands, lines)):
            raise ValueError("invalid command batch")
        self.task = "Direct commands"
        try:
            for i, cmd in enumerate(commands, 1):
                cmd = scaled_command(cast(Command, cmd), frame, display)
                t = self.clock.now()
                await self._dispatch(cmd, ActionTiming(1, i, cmd.raw, frame.t, t, t, t, t), frame)
                last = self.timings[-1].extra
                if self.interrupted.is_set() or last["verdict"] == "deny" and not last.get("soft"):
                    break
        finally:
            # MCP act, Live act and Insert end here, and the caller then goes
            # back to Listening: never leave the mouse button down.
            await self._let_go_bounded("direct commands ended")
        return self.confirmed

    async def _release_after_stalled_move(self) -> None:
        """The move back stalled: send `release mouse` without waiting for
        its acknowledgement. The client runs lines in order, so the button
        goes up after the move, where it went down."""
        s = self._sink.s
        frame = self.ring.newest()
        if s.local or frame is None:
            return
        s.serial += 1
        s.cmd_id = f"c_{s.serial:012d}"
        item = dict(cmd_id=s.cmd_id, line="release mouse", seq=frame.seq, frame_seq=frame.seq, mode=s.mode)
        await s.emit("computer.commands", cmds=[item])
