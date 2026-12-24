"""Per-run bridge from the streaming planner to an acknowledging client."""

import base64
import sys
import math
from io import BytesIO
from collections.abc import Callable
from typing import Any

from PIL import Image
from drishti import endings
from drishti.act.backend import DryRunBackend
from drishti.act.executor import Executor, ExecResult
from drishti.brain.loop import STOPPED_BEFORE_SEND
from drishti.engine.limits import ACTION_LIMIT_ERROR, session_action_rate
from drishti.engine.commands import (
    COORD_VERBS,
    ELEMENT_REF_VERBS,
    GUIDE_VERBS,
    MUTATING,
)
from drishti.engine import confirmwire
from drishti.engine.safety import MODIFIER_KEYS, SafetyGate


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
            or session.state.get("frontmost_app") or ""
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
        # The engine's stop check (the session sets it): asked again after the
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
        if stale(cmd, frame, s.ring.newest(), s.clock.now()):
            return ExecResult(cmd, error="stale_target: the screen changed between the read and the line, so it was not sent")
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
                return ExecResult(cmd, error="no_element_table: this client sent no control list, so a numbered line cannot run")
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
        if not reply or reply.get("ok") is not True:
            return ExecResult(cmd, error=(reply or {}).get("error") or "no acknowledgement")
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
