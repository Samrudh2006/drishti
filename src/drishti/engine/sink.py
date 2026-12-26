"""Our side of the wire: turning one command into a client message and its ack.

The client is the thing that touches the screen, so this is where a mistake is
most visible: a click posted at the wrong point, a stale line sent anyway, a
copy of nothing, a refusal read as a success. Every one of those is a decision
here, and each has a test against the vendored answer.

Where the vendored sink and this one differ is only in what they are called and
in which module they ask for the six small decisions: `bridge` answers those,
so the arithmetic that a person can see on screen lives in one place.
"""

from __future__ import annotations

import asyncio
import sys
import time

import math
from pathlib import Path
from typing import Any, Callable

from drishti import readback
from drishti.act.backend import DryRunBackend
from drishti.act.executor import ExecResult, Executor
from drishti.brain.loop import NO_ACKNOWLEDGEMENT, STOPPED_BEFORE_SEND
from drishti.engine.loop import TYPING_VERBS
from drishti.engine.limits import ACTION_LIMIT_ERROR, session_action_rate
from drishti.engine.commands import API_VERBS, ELEMENT_REF_VERBS, GUIDE_VERBS, MUTATING, POINTER

from . import appperms, bridge, controlguard, tiers
from .journal import Journal
from .undo import typing_evidence

__all__ = ["CLIPBOARD_NOTICE", "ClientSink", "reaches_client"]

CLIPBOARD_NOTICE = "I copied a picture to your clipboard. It replaced what you had copied before."
ACK_TIMEOUT_S = 30


# How long to wait for a field to catch up with the keystrokes just posted, and how
# often to look. A field updates after the input is posted, not during: one read
# straight after SendInput returns the old contents and would call a correct line a
# failure. Long enough for a busy app, short enough not to stall a turn.
TYPED_BACK_WAIT_S = 0.6
TYPED_BACK_INTERVAL_S = 0.05


async def _read_typed_back(expected: str) -> str | None:
    """What the focused field holds after a local typing line, or None when unread.

    A match ends the wait. Otherwise use the final reading: an earlier mismatch
    does not prove that the text failed to land if the field is unreadable now.
    """
    from drishti.engine.textcheck import normalise
    from drishti.structure.uia_win import focused_value

    want = normalise(expected)
    end = time.monotonic() + TYPED_BACK_WAIT_S
    while True:
        try:
            held = focused_value()
        except Exception:
            held = None
        if (held is not None and want and want in normalise(held)) or time.monotonic() >= end:
            return held
        await asyncio.sleep(TYPED_BACK_INTERVAL_S)


def reaches_client(session: Any) -> bool | None:
    """Whether a line emitted now can reach the client, or None when we cannot tell.

    `Session.emit` sends only when a websocket is attached and otherwise returns
    as if it had sent. That is the swallow this exists to close: with no client,
    a line is dropped and the task goes on as though the user had seen it.
    """
    if not hasattr(session, "ws"):
        return None  # a session that does not expose it: behave as before
    return session.ws is not None


class ClientSink(Executor):
    """Posts commands to the client and reports what came back."""

    def __init__(self, session: Any, scripted: bool = False, marker: Any = None) -> None:
        super().__init__(DryRunBackend(), session.clock)
        self.s = session
        self.rate = session_action_rate(session)
        # Where the mark is shown, when there is one. Injected so the sink keeps
        # knowing nothing about windows, and so a test can watch what it drew.
        self.marker = marker
        # A scripted planner's lines never leave dry-run.
        self.scripted = scripted
        self.clipboard_said = False
        # The brain's stop check: asked again after the last await, before a line
        # is posted, because a stop can land while the label is going out.
        self.stopping: Any = lambda: False
        # Where a line is written down, when this is the engine that has no hook of its
        # own for it. See `_journal`.
        self.journal = self._journal()

    def _journal(self) -> Callable[[dict[str, Any]], None] | None:
        """The action journal, for the engine that does not write one itself.

        Our own engine hands every action to the journal from its loop, where the
        outcome and the frames on either side of the line are in hand. The vendored
        loop has no such hook, and a packaged build always runs it, so without this the
        one record of what the agent did would be missing from every shipped install.

        Off when our engine is the one running, so a line is never written twice, and off
        when the session has nowhere to keep it. A folder that cannot be read is not a
        reason to refuse the work: the journal is a record of the work, not a condition
        of it.
        """
        from .select import VENDORED, engine_from_env, resolve

        if resolve(engine_from_env()) != VENDORED:
            return None
        cfg = getattr(self.s, "cfg", None)
        folder = str(getattr(cfg, "runs_dir", "") or "").strip()
        if not folder:
            return None
        try:
            return Journal(Path(folder) / "journal.jsonl").record_from
        except OSError:
            return None

    def _record(self, cmd: Any, frame: Any, result: Any) -> None:
        """One line for the line that went out, with what undo will need on it.

        The sink can say what was sent and what the client answered it; it cannot say
        what the screen held before or after, because it sees one frame and no settle.
        Those stay empty rather than being filled with the same frame twice: a click that
        changed nothing and a click that opened a window would then read alike, and undo
        would pass over a click that really did something.
        """
        if self.journal is None:
            return
        # A planned line is written down, and written down as planned. Dropping it left a
        # dry run with an empty journal - a run the person cannot read afterwards, which
        # is the opposite of what the file is for - and recording it as sent would present
        # a script as the real thing. `planned` and `sent: false` are both in the record,
        # so nothing has to be inferred from the absence of a line.
        planned = bool(getattr(result, "planned", False))
        verb = str(cmd.verb)
        typed = str(cmd.args.get("text") or "") if verb in ("type", "el_type") else ""
        shown = getattr(result, "shown", None)
        action: dict[str, Any] = {"verb": verb, "frame_seq": int(getattr(frame, "seq", 0) or 0)}
        if verb in ("type", "el_type"):
            action.update(typing_evidence(typed, shown if isinstance(shown, str) else None))
        observed = getattr(result, "observed", None)
        detail = f"planned {verb}, not sent" if planned else f"sent {verb}"
        state = None
        if verb in TYPING_VERBS and isinstance(observed, dict):
            state = observed.get("read_back")
            for key in ("read_back", "before_retry_read_back"):
                if key in observed:
                    action[key] = observed[key]
        if not planned and state == readback.UNREADABLE:
            detail = readback.TYPING_UNREADABLE
        if not planned and state == readback.DIFFERS:
            detail = "the field does not show the text that was typed into it"
        self.journal(
            dict(
                line=str(cmd.raw or verb),
                before="",
                after="",
                sent=not planned,
                verified=not planned
                and (
                    state == readback.MATCH
                    or (state is None and bool(typed) and isinstance(shown, str) and typed in shown)
                ),
                detail=detail,
                action=action,
                planned=planned,
            )
        )

    @staticmethod
    def _typed_witness(cmd: Any, result: ExecResult) -> str:
        """What the application said about a typed line, in words, or "".

        The field's value is the one effect a line can be held to without a picture: the
        client reports it in `observed.text` and says whether it matched in
        `observed.read_back`. A match is the application's own answer, and it is what the
        vendored loop's done gate needs - it reads an ExecResult, which had no witness field
        at all, so the gate there could never see this.
        """
        if str(getattr(cmd, "verb", "")) not in TYPING_VERBS:
            return ""
        args = getattr(cmd, "args", None)
        typed = str(args.get("text") or "") if isinstance(args, dict) else ""
        if not typed:
            return ""
        observed = getattr(result, "observed", None)
        state = observed.get("read_back") if isinstance(observed, dict) else None
        if state == readback.MATCH:
            return "the field shows the text"
        shown = getattr(result, "shown", None)
        if state is None and isinstance(shown, str) and typed in shown:
            return "the field shows the text"
        return ""

    @staticmethod
    def _with_witness(cmd: Any, result: ExecResult) -> ExecResult:
        """Carry what the application said about the effect onto the result the loop reads.

        One place, so the wiring cannot be present at one return and missing at the other:
        the local path and the wire path both end here, and the loop that reads this result
        is the vendored one, which has no other way to learn the field agreed.
        """
        result.witness = ClientSink._typed_witness(cmd, result)
        return result

    @staticmethod
    def _owned_by_pending(session: Any, pending: Any) -> bool:
        """Whether the line being sent belongs to the task whose plan is waiting.

        A plan preview gates the task that owns the plan and nothing else: another
        task's approved lines are not its business. `line_task` is the id of the
        task whose line this is; when nobody says, the line is treated as the
        pending task's own, which is the safe side (refuse, never act early).
        This is written before the scheduler that runs several tasks at once
        exists, because that scheduler makes the state real by design, and a rule
        added after it would be a retrofit across the sink and the plan slot.
        """
        owner = getattr(session, "line_task", None)
        return owner is None or owner == pending[0]

    def _action_list(self, frame: Any) -> Any:
        """The list the line is checked against: cached while young, re-read when not.

        The session owns the bound, because it owns the reader and the cache. A session
        that does not offer one (a harness, or a stub in a test) keeps the old answer:
        the newest table the store holds, and no re-read.
        """
        s = self.s
        ask = getattr(s, "list_for_action", None)
        if ask is not None:
            return ask(frame.width, frame.height)
        from drishti.elements import ActionList

        store = getattr(s, "elements", None)
        return ActionList(store.for_frame(frame.width, frame.height) if store is not None else None)

    def _control_moved(self, cmd: Any, frame: Any) -> ExecResult | None:
        """The refusal when the control a line names is not the control it named.

        The line was written against a list that came with a frame. Before it goes out,
        the control is read again from the newest list and compared on the identity a
        person would use: its role and name, where it sits, whether it is greyed out,
        the dialog around it and the window it is in. A session with no element store
        (a harness, or a client that never sent a table) cannot re-read anything, and
        the line goes out as it did before - the client still resolves #N itself and
        refuses a stale one with `stale_target`.

        The newest list is only a re-read while it is young. Past three seconds the
        session reads the window again before the comparison (`list_for_action`), and
        the comparison is against that read - so a control that moved while the list sat
        still is refused, not pressed. When that read cannot happen at all, there is
        nothing to compare with and the line is refused: an old list is not a second
        opinion, and acting on one is the mistake this whole check exists to stop.
        """
        s = self.s
        element = cmd.args.get("element")
        store = getattr(s, "elements", None)
        if not isinstance(element, dict) or store is None or frame is None:
            return None
        answer = self._action_list(frame)
        if getattr(answer, "unread", False):
            # The screen was not read, so we do not know what was on it. "I could not find
            # Save" would be a claim about a screen nobody read: the sentence names the
            # screen, and names the line that did not run.
            from drishti.engine.unread_screen import for_unread

            written = str(getattr(cmd, "as_written", "") or getattr(cmd, "raw", ""))
            return ExecResult(cmd, error=for_unread(written))
        if getattr(answer, "refusal", ""):
            return ExecResult(cmd, error=str(answer.refusal))
        state = getattr(s, "state", None)
        front = state.get("frontmost_app") if isinstance(state, dict) else None
        app = getattr(s, "target_app", None) or (front if isinstance(front, str) else None)
        windows = (getattr(frame, "meta", None) or {}).get("windows")
        before = controlguard.read(element, int(cmd.args.get("el", 0) or 0), app=app, windows=windows)
        fresh = getattr(answer, "table", None)
        # A list read again just now is compared in full. One the line itself was
        # written from has not been re-read at all, and `recheck` says so rather than
        # pretending the same read is a second opinion.
        table_id = None if getattr(answer, "reread", False) else cmd.args.get("table")
        verdict = controlguard.recheck(before, fresh, table_id=table_id, app=app, windows=windows)
        if verdict.ok:
            # Which guard checked this line, for the outcome and the log: a control read
            # again at the moment of the action is a different fact from a control
            # compared with the list the model was shown, and an element line is allowed
            # past the frame-age bound precisely because this read happened.
            checked = (
                "checked against a read taken now, because the list was past its bound"
                if getattr(answer, "reread", False)
                else "checked against the list the model was shown"
            )
            if isinstance(getattr(cmd, "args", None), dict):
                cmd.args["_control_check"] = checked
            return None
        return ExecResult(cmd, error=f"control_changed ({verdict.state}): {verdict.sentence}")

    def _app_of(self) -> str:
        """The app this line lands in, the way the gate names it."""
        s = self.s
        state = getattr(s, "state", None)
        front = state.get("frontmost_app") if isinstance(state, dict) else None
        return str(getattr(s, "target_app", None) or (front if isinstance(front, str) else "") or "")

    def _tier_refusal(self, cmd: Any) -> str:
        """The refusal an app's own permission level puts in front of this line.

        The gate asks these questions upstream, with the person in front of them. This is
        the second line: a session whose app is set to read only refuses the acting line
        here, before it reaches the client, so no caller can skip the level by not asking
        the gate.
        """
        perms = getattr(self.s, "app_permissions", None)
        if perms is None:
            return ""
        app = self._app_of()
        if perms.level(app) != appperms.READ_ONLY:
            return ""
        tier, why = tiers.of(cmd, platform=getattr(self.s, "platform", None))
        if not tiers.acts(cmd.verb):
            return ""  # showing and reading are what read only still allows
        return f"app_read_only: {tiers.denial(tier, app, why)}"

    def _plan_changed(self, cmd: Any) -> str:
        """The refusal for a line the plan a person approved does not contain."""
        approved = getattr(self.s, "approved_plan", None)
        if approved is None or cmd.verb not in MUTATING:
            return ""
        why = approved.check(cmd.raw)
        if not why:
            approved.took(cmd.raw)
            return ""
        refusals = getattr(self.s, "plan_refusals", None)
        if isinstance(refusals, list):
            refusals.append({"line": cmd.raw, "task": getattr(self.s, "line_task", None)})
        return f"plan_changed: {why}"

    async def _serve(self, cmd: Any) -> ExecResult:
        """Carry out a line a provider owns, and answer with what it observed.

        The line never reaches the client: a provider is a program on this machine doing
        what an API does, and a screen agent clicking through the same work at one frame
        a second is the thing this route exists to avoid. A provider that is not wired
        here is a refusal that names it, not a quiet fall-through to the screen.
        """
        from drishti import providers

        topic = {"sheet": "google_sheets", "doc": "google_docs"}.get(cmd.verb, "")
        provider = providers.for_topic(topic) if topic else None
        if provider is None:
            return ExecResult(cmd, error=f"no provider is wired for {cmd.verb} in this build")
        request = dict(cmd.args)
        if cmd.verb == "sheet":
            request["rows"] = [
                [cell for cell in line.split("\t")] for line in str(cmd.args.get("text", "")).splitlines()
            ]
        answer = provider.serve(request)
        result = ExecResult(cmd, posted_t=None)
        if not answer.ok:
            result.error = f"provider_refused: {answer.said}"
            return result
        result.observed = dict(answer.data)
        result.observed["did"] = answer.said
        return result

    async def execute(self, cmd: Any, frame: Any) -> ExecResult:
        s = self.s
        if getattr(s, "spoken", None) is not None and cmd.verb not in ("say", "note"):
            # The first command of a spoken turn: the model (or the instant lane) has
            # produced it. `planning` ends here, before the per-line gate is paid for, so
            # the gate is a bar of its own rather than part of the model's time.
            s.spoken.mark("planned")
        if self.scripted and not s.scripted_ok(s.mode):
            return ExecResult(cmd, error="dry_run_only: this run is a dry run, so nothing was posted")
        pending = getattr(s, "pending_plan", None)
        if pending is not None and cmd.verb in MUTATING and self._owned_by_pending(s, pending):
            # A plan is on screen waiting for a go. Nothing acts until the user
            # says so, whatever the client claims it will do with the line.
            # Recorded, because a refusal is an outcome: the task this line
            # belongs to must not end as done with the line never sent.
            refusals = getattr(s, "plan_refusals", None)
            if isinstance(refusals, list):
                refusals.append({"line": cmd.raw, "task": pending[0] if pending else None})
            return ExecResult(cmd, error="plan_not_approved: the plan is waiting for a go")
        if cmd.verb in MUTATING:
            # Two refusals that are the session's, not the gate's: the app's own level,
            # and the plan the person approved. Both are checked here as well as upstream
            # because this is the last place before the line leaves for the client.
            changed = self._plan_changed(cmd)
            if changed:
                return ExecResult(cmd, error=changed)
            forbidden = self._tier_refusal(cmd)
            if forbidden:
                return ExecResult(cmd, error=forbidden)
        if s.mode == "guide" and cmd.verb not in GUIDE_VERBS:
            # The brain refuses these first; this holds even if a caller skips it. The
            # sentence is the one a person reads, so it says what the mode does not do
            # and how to leave it.
            return ExecResult(cmd, error="guide_mode: Guide mode shows and does not act, so the line was not sent")

        if cmd.verb == "say":
            if reaches_client(s) is False:
                # The line has nowhere to go: `emit` would drop it and report
                # nothing, and the task would end with an empty screen and no
                # error anywhere. Same shape as the direct tools swallow: a say
                # that did not reach the client is an error with a reason.
                return ExecResult(cmd, error="no_client: the line cannot be shown, because no client is connected")
            await s.emit("say", text=cmd.args["text"])
        if cmd.verb == "task":
            await s.publish_tasks()
        if s.local:
            if s.mode != "dry-run" and not self.rate.take(cmd, s.clock.now()):
                return ExecResult(cmd, error=ACTION_LIMIT_ERROR)
            # Input runs here, in the brain: nothing to withdraw from a client.
            s.sent_cmd_id = s.cmd_id
            local: ExecResult = await super().execute(cmd, frame)
            if s.mode == "dry-run":
                # A dry run never posts input, here or at the client.
                local.planned = True
            if cmd.verb in TYPING_VERBS and local.error is None and not local.planned:
                # Local input is posted by this process, so nothing else will ever say
                # what the field holds. Read it here, the same way a client does, and
                # the adapter's typing rule judges the line by it: shows the text,
                # verified; read and does not show it, a failure; nothing read, sent
                # and unverified. This is the probe, not a wider definition of done.
                local.shown = await _read_typed_back(str(cmd.args.get("text") or ""))
                if local.shown is None:
                    local.observed.update(readback.typing_observation(None))
            if cmd.verb == "scroll" and local.error is None:
                s.last_scroll = (s.clock.now(), cmd.args["dx"], cmd.args["dy"])
            if local.error is None:
                self._record(cmd, frame, local)
                local = self._with_witness(cmd, local)
            return local

        if cmd.verb in API_VERBS:
            return await self._serve(cmd)

        s.validate_mode(s.mode)
        if bridge.is_stale(cmd, frame, s.ring.newest(), s.clock.now()):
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

        if self.marker is not None and cmd.verb in POINTER:
            # Before the click, at the point the click itself uses. A mark that
            # cannot be placed draws nothing rather than a plausible guess.
            self.marker.flash(bridge.aim_point(cmd, frame))
        item: dict[str, Any] = dict(cmd_id=s.cmd_id, line=cmd.raw, seq=frame.seq, frame_seq=frame.seq, mode=s.mode)
        if cmd.verb == "type" and (focus_id := cmd.args.get("_native_focus_id")):
            item["native_focus_id"] = focus_id
        if point := bridge.aim_point(cmd, frame):
            item["target"] = point
        if cmd.verb == "copy":
            # Cut from the frame the model looked at, so it is exactly what it
            # asked for and nothing the client did not send.
            image = bridge.crop_png(frame, cmd.args)
            if image is None:
                return ExecResult(cmd, error="bad_command: nothing to copy in that region")
            item["image"] = image
        if cmd.verb in ELEMENT_REF_VERBS:
            if cmd.args.get("table") is None:
                return ExecResult(
                    cmd, error="no_element_table: this client sent no control list, so a numbered line cannot run"
                )
            refused = self._control_moved(cmd, frame)
            if refused is not None:
                # The control the line names is not the control that is there now.
                # Recorded as a refusal with its reason: the run must not end as done
                # with the line never sent, and the person must be able to read why.
                return refused
            # The client resolves #N in this table and re-reads the element. The box
            # travels with it: a client that can act on a control does it at the centre
            # of the box the brain just re-read, so the coordinates it clicks are the
            # ones this line was checked against rather than a second, later reading of
            # the same tree that could have moved.
            element = cmd.args.get("element")
            item["element"] = dict(
                element if isinstance(element, dict) else {},
                table=cmd.args["table"],
                n=cmd.args["el"],
            )
            if cmd.args.get("ax_only"):
                # The line took the gate's fast path: no click or keys at the
                # element's centre if accessibility focus fails.
                item["ax_only"] = True

        decided = s.clock.now()
        await s.label("Working")
        if self.stopping():
            return ExecResult(cmd, error=STOPPED_BEFORE_SEND)
        if s.mode != "dry-run" and not self.rate.take(cmd, s.clock.now()):
            return ExecResult(cmd, error=ACTION_LIMIT_ERROR)
        # The panel shows the line that is about to go out as the step running now, and
        # the client's answer as what became of it. Read through `getattr` because the
        # sink also runs against sessions that have no panel.
        pill = getattr(s, "pill", None)
        painter = getattr(s, "paint", None)
        if pill is not None:
            pill.command(cmd.raw)
            if callable(painter):
                painter()
        s.sent_cmd_id = s.cmd_id
        if getattr(s, "spoken", None) is not None:
            # The line is about to go out. `dispatch` (the gate, the rate limit, the
            # label) ends here and the wire starts.
            s.spoken.mark("sent")
        reply = await s.request(s.cmd_id, "computer.commands", ACK_TIMEOUT_S, cmds=[item])
        if getattr(s, "spoken", None) is not None:
            started = (reply or {}).get("started")
            if isinstance(started, (int, float)) and not isinstance(started, bool):
                # The client's own stamp, on the wall clock both ends share: the moment it
                # began to carry the line out. The turn is complete at the first one.
                s.spoken.mark("executed", float(started))
                s._spoken_finish()
        if reply is None:
            # Posted, and nothing came back: the client's answer timed out or the socket
            # went away under it. The line may have run, and nothing here can tell, so
            # this is its own outcome rather than a failure. Calling it a failure is how
            # one order becomes two: every branch that handles a failed line - a replan,
            # a repair, a retry - sends it again.
            if pill is not None:
                pill.result(False)
                if callable(painter):
                    painter()
            return ExecResult(cmd, error=NO_ACKNOWLEDGEMENT)
        ok = reply.get("ok") is True
        if pill is not None:
            pill.result(ok)
            if callable(painter):
                painter()
        if not ok:
            return ExecResult(cmd, error=reply.get("error") or "refused by the app")

        posted = getattr(s, "posted_lines", None)
        if isinstance(posted, list):
            posted.append(cmd.raw)
        if cmd.verb in MUTATING:
            acked = s.clock.now()
            s.acted.append((acked, cmd.verb, cmd.raw))
            s.action_times.append(
                dict(
                    line=cmd.raw,
                    frame_t=frame.t,
                    decided_t=decided,
                    posted_t=bridge.session_time(reply.get("at"), s.ring.newest()),
                    acked_t=acked,
                )
            )
        if cmd.verb == "copy" and s.mode != "dry-run" and not self.clipboard_said:
            # The picture replaced whatever the user had copied: say so, once.
            self.clipboard_said = True
            await s.emit("say", text=CLIPBOARD_NOTICE)
        if cmd.verb == "scroll":  # "again" / "a little more" repeat it
            s.last_scroll = (s.clock.now(), cmd.args["dx"], cmd.args["dy"])

        at = reply.get("at")
        client_t = (
            float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and math.isfinite(at) else None
        )
        result = ExecResult(cmd, posted_t=s.clock.now(), posted_client_t=client_t)
        # The client's own observation of the field, when it made one. It travels in
        # the same reply as the ack and used to be thrown away here, which left the
        # loop with the ack and nothing else: a typed line could never be more than
        # "sent", however plainly the field showed the text.
        observed = reply.get("observed")
        if isinstance(observed, dict):
            result.observed = observed
            if pill is not None:
                # The row says how the line reached the app, in the client's own report:
                # "no pointer moved" or "took the mouse: ...". It is the mode's promise
                # checked per step, and it is read while the person is still watching.
                from drishti.act.background import short_honest

                said = (
                    readback.TYPING_UNREADABLE
                    if cmd.verb in TYPING_VERBS and observed.get("read_back") == readback.UNREADABLE
                    else short_honest(observed)
                )
                if said:
                    pill.note(said)
                    if callable(painter):
                        painter()
            held = observed.get("text")
            if isinstance(held, str):
                result.shown = held
        if s.mode == "dry-run":
            # The client answered ok for a line it only planned: an acknowledgement
            # of a plan is not an effect, so the caller may not count it.
            result.planned = True
        check = cmd.args.get("_control_check") if isinstance(getattr(cmd, "args", None), dict) else None
        if isinstance(check, str) and check:
            # Carried on the result, not only in the trace: the adapter's sentence for an
            # element line says which read the control was checked against.
            result.observed = {**result.observed, "control_check": check}
        self._record(cmd, frame, result)
        return self._with_witness(cmd, result)
