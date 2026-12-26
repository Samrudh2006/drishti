"""Our client: one session, one socket, every line answered.

This is the program a person launches. It opens the session the brain expects
(`session.create`), then keeps the two promises the protocol makes: every line
in `computer.commands` gets a result, and every confirmation gets an answer.
Without those the brain waits, and a task that waits forever is a task that
never finished.

What it can do is advertised, not assumed: the modes and capabilities it sends
are the ones it can actually carry out on the machine it is running on. A
console run on a box with no desktop offers dry-run and says so; the Windows
build offers drive and the drawing layer as they land.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import struct
import sys
import threading
import time
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence, cast

from . import routines as routine_store
from . import selection as selection_client
from . import trouble
from .deadline import Deadline, arm as arm_deadline_after
from .desktop import on_the_desktop
from .dispatch import Dispatcher
from drishti.engine import selectionwire
from drishti.engine.confirmtarget import CAPABILITY as CONFIRM_TARGET_CAPABILITY
from drishti.engine.confirmtarget import UNAVAILABLE as CONFIRM_UNAVAILABLE
from drishti.engine.confirmtarget import NoConfirmationWindow
from drishti.killswitch import KillSwitch
from .voiceout import RecordingSink, SoundDeviceSink, VoiceOut

CLIENT_NAME = "drishti-client/0.1"
# The bound on our own read of a confirmation, when the question does not carry
# one. The brain sends its countdown with every question; this is the floor under
# a question that arrived without it.
CONFIRM_ANSWER_S = 60.0
FRAME_HEADER = ">BdI"
FRAME_KIND = 1
AUDIO_KIND = 2
DONE_STATES = ("done", "stopped", "failed", "error", "planned")
# What counts as "that task is over" for the next sentence of a script. `unverified`
# belongs here and not in DONE_STATES: the run acted and nothing watched it, which is
# an ending for the person waiting to speak, but not a success a client should exit on.
FINISHED_STATES = (*DONE_STATES, "unverified")


def _click_point(line: str) -> tuple[int, int] | None:
    """The frame point a `click x y` line aimed at, or None for any other line."""
    parts = line.split()
    if len(parts) != 3 or parts[0] != "click":
        return None
    try:
        return int(float(parts[1])), int(float(parts[2]))
    except ValueError:
        return None


# How a session can end without anything being wrong. Every other way out of the
# pump loop means the run did not finish what it set out to do, and the exit code
# follows that distinction - not whether a session was ever established. A brain
# that dies mid-session leaves a session behind, and for a while that exited 0,
# so a dead window and a finished run were the same number.
# A close after the last task finished is an ending, not a death: the brain going
# away once there is nothing left to do must not read as a failure. The dead-brain
# check has to stay quiet on every good run, or nobody will trust it on a bad one.
CLEAN_ENDINGS = ("done", "time", "quit", "done (the brain closed the session after the last task finished)")

# Every ending the pump can record. A new one has to be added here on purpose:
# `tests/test_client_exit_code.py` reads this list against the assignments in
# this file, so a path that is added without deciding its exit code fails there
# rather than shipping as a success.
UNCLEAN_ENDINGS = (
    "closed",
    "the brain closed the session",
    "time (a command was still in flight)",
)


@dataclass
class ClientReport:
    """What the session did, for the person or for a test to read."""

    url: str = ""
    session: dict[str, Any] = field(default_factory=dict)
    commands: list[dict[str, Any]] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    tasks: list[dict[str, Any]] = field(default_factory=list)
    plans: list[dict[str, Any]] = field(default_factory=list)
    confirms: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    frames: int = 0
    # Why the live screen stopped, when it did. Empty means it never stopped.
    capture_error: str = ""
    # Blocks of speech the client sent for this run. A run that heard nothing says 0, and
    # a run where the microphone never opened says 0 too - which is why the report also
    # carries whether the device opened at all.
    audio_blocks: int = 0
    closed: str = ""
    # What the brain said it read, when it says it. None means it did not say, which
    # is not the same as zero and must never be reported as zero.
    elements: int | None = None
    # One entry per click: the point the line aimed at, and where the pointer was
    # afterwards. Windows only for the second half.
    clicks: list[dict[str, Any]] = field(default_factory=list)

    @property
    def refused(self) -> list[dict[str, Any]]:
        return [command for command in self.commands if not command.get("ok")]

    @property
    def done_titles(self) -> list[str]:
        return [str(task.get("title", "")) for task in self.tasks if str(task.get("state")) == "done"]

    @property
    def ended_cleanly(self) -> bool:
        """Whether the session ended the way the run intended, with nothing wrong in it.

        Read by the entry point for the exit code and by the window for whether to
        show the stopped sentence. A session that is still open when the report is
        read (nothing recorded yet) did not end cleanly: it has no ending. Neither
        did one that ended on time with an error in it - a model that could not be
        reached reports its error and then the deadline arrives, and the run is not
        a success because the clock ran out first.
        """
        return self.closed in CLEAN_ENDINGS and not self.errors

    @property
    def exit_code(self) -> int:
        """The one answer every entry point gives for this report.

        Three call sites used to decide this separately - the packaged client, the
        CLI's human report and the CLI's --json - and each decided something
        different. A refused command and a reported error are both a run that did
        not do what it set out to do, so both are non-zero, whichever surface asks.
        """
        return 0 if self.ended_cleanly and not self.refused else 1

    @property
    def stopped_early(self) -> bool:
        """Whether the session ended by the brain going away, rather than by us."""
        return self.closed.startswith("closed") or self.closed == "the brain closed the session"


# What each mode does, in words a person who never read our docs can act on. The
# refusal used to name the modes themselves, which is our vocabulary shown to someone
# who wants to know one thing: can this machine be controlled.
# Outcomes, not modes. Nothing is listed that a machine without an actor does not
# genuinely offer, and nothing is invented to make the list look complete.
PLAIN = {
    "dry-run": "show what it would do without touching anything",
    "drive": "act on this machine while you watch",
    "background": "act on this machine without taking it over",
    "guide": "show you where to click",
}


def _in_plain_words(modes: list[str]) -> str:
    said = [PLAIN.get(mode, mode) for mode in modes]
    if len(said) == 1:
        return said[0]
    return ", ".join(said[:-1]) + " or " + said[-1]


class Client:
    """A Drishti client for one session."""

    def __init__(
        self,
        url: str,
        *,
        mode: str = "dry-run",
        platform: str = "windows",
        dispatcher: Dispatcher | None = None,
        client_name: str = CLIENT_NAME,
        seconds: float | None = 30.0,
        utterance: str = "",
        then: Sequence[str] = (),
        exit_when_done: bool = False,
        display: tuple[int, int] = (1920, 1080),
        frames: str | Path | None = None,
        capture: Callable[[], tuple[bytes, int, int]] | None = None,
        capture_display: int = 0,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        drive_consent: bool | None = None,
        target_app: str = "",
        on_confirm: Callable[[dict[str, Any]], Any] | None = None,
        on_consent: Callable[[dict[str, Any]], Any] | None = None,
        auto_consent: bool = False,
        selection: Any = None,
        desktop_confirmations: bool = False,
        report_windows_focus: bool = False,
        voice: Any = None,
    ) -> None:
        self.url = url
        self.mode = mode
        # The reply's audio and the two words about it. A machine with no speaker
        # keeps a sink that plays nothing, so the queue and the stop are the same
        # on a runner as on a laptop.
        if voice is None:
            try:
                voice = VoiceOut(SoundDeviceSink())
            except Exception:  # noqa: BLE001 - no voice extra or no device is not a fault
                voice = VoiceOut(RecordingSink())
        self.voice = voice
        self.platform = platform
        from .. import driving as drive

        if dispatcher is None:
            from .dispatch import desktop_actor

            dispatcher = Dispatcher(
                actor=desktop_actor(sys.platform),
                mode=mode,
                beat_ms=drive.BEAT_MS,
                # The client carries element lines out itself: it presses the control at
                # the centre of the box the brain re-read, so the lane the prompt teaches
                # is one this client can actually run. `capabilities()` still says nothing
                # when there is no actor to press with.
                supports_elements=True,
            )
        self.dispatcher = dispatcher
        # The border that says the agent is driving, and the beat before each action.
        # Both belong to a client that will post input: a dry-run or inspection client
        # with no actor has nothing to announce, and a window opened for it is a border
        # nobody asked for. Off Windows, or with no display, the border is absent and
        # the client still drives: the person just is not told by a border.
        has_actor = getattr(dispatcher, "actor", None) is not None
        self.border = drive.open_border() if has_actor else None
        self.lamp = drive.lamp_for(self.border)
        if self.lamp is not None and getattr(dispatcher, "driving", None) is None:
            # Every real entry point builds its own dispatcher and hands it in, so
            # attaching the border only to the one built here would mean the border
            # never appears in the shipped client. A dispatcher that already has a
            # lamp keeps it.
            dispatcher.driving = self.lamp
        self.client_name = client_name
        self.seconds = seconds
        self.utterance = utterance
        # What to say after the utterance, in order, each one sent when the task the
        # one before it started has ended. This is a conversation and not a burst of
        # instructions: the second sentence is only a follow-up if the first has been
        # answered, so it waits for the answer instead of going out on a timer.
        self.then = [str(text) for text in then if str(text).strip()]
        self._cued: set[int] = set()  # task ids a sentence of the script was sent after
        # Where the report stood when the last sentence went out: the next sentence is
        # sent when what that one started has ended, or, for a sentence that was talk
        # rather than a task, when it has been answered.
        self._cue_tasks = 0
        self._cue_said = 0
        self.exit_when_done = exit_when_done
        # Only a desktop entry point provides a person to ask. Clients that run
        # unattended still refuse instead of becoming an approval mechanism.
        self.on_confirm = on_confirm
        # Where the "may I look at your screen" question is shown. None means this
        # client has no surface for it, and the brain is told so rather than answered
        # for: a client that cannot show the list cannot agree to it.
        self.on_consent = on_consent
        # A mode that carries nothing out answers the screen question itself, and sends
        # the reply: on_consent answers "could the question be shown", not "yes".
        self.auto_consent = auto_consent
        self.pending_consent: dict[str, Any] | None = None
        # What the prompt said about the input behind its answer, carried to the brain
        # with the reply. None when the answer came from a surface that cannot attest it.
        self.last_evidence: dict[str, Any] | None = None
        self.desktop_confirmations = desktop_confirmations and sys.platform == "win32"
        self._kill = KillSwitch()
        self._ask_task: asyncio.Task[None] | None = None
        self._ask_event: dict[str, Any] | None = None
        self._escape_task: asyncio.Task[None] | None = None
        self._monitor: Any = None
        self._approved_ask: dict[str, Any] | None = None
        if self.desktop_confirmations:
            self.dispatcher.stopped = lambda: self._kill.stopped
        # Where the selection comes from. Windows reads it through the accessibility
        # layer the client already uses; anywhere else, and in a test, the source is
        # whatever the caller injected, and a client with none says so rather than
        # pretending a replacement happened.
        if selection is not None:
            self.selection = selection
        elif sys.platform == "win32":
            self.selection = selection_client.WindowsSelection()
        else:
            self.selection = selection_client.NoSource()
        self.display = display
        # A picture to send as the screen when there is no capture backend: the
        # brain will not plan without a frame, and a box with no desktop still has
        # to be able to prove the session end to end.
        self.frames = Path(frames) if frames else None
        # The live screen: a grabber this client calls once a second, and which display
        # it reads (0 is the one under the pointer, the same as everywhere else).
        self._capture = capture
        self.capture_display = capture_display
        self.on_event = on_event
        # The brain refuses a drive session that does not carry consent, and it is
        # right to: only the app can grant it. Launching this client in drive mode
        # is that grant - a person (or a check) chose it - so it travels with the
        # session. A dry-run client says no, which is what the brain expects.
        self.drive_consent = (mode == "drive") if drive_consent is None else drive_consent
        # The one app this client limits its capture and input to, when it is told
        # to. The brain hands a scripted model input only in background mode with a
        # declared app, so without this a check that drives a scripted brain has
        # nothing to act on: it is offered commands it is not allowed to carry out.
        self.target_app = target_app
        self.report = ClientReport(url=url)
        # The routines this client has registered with the brain, as the brain reads
        # them. Empty until the session says it accepts a catalogue; what is kept on
        # disk is `client/routines.py`'s business, and a row the brain would refuse
        # never reaches this list.
        self.routines: list[dict[str, Any]] = []
        self._quit_requested = threading.Event()
        self._ws: Any = None
        self._seq = 0
        # What the panel does with the mode the session reports. Set by the entry point,
        # which is the only thing that holds both the client and the icon.
        self.on_mode: Callable[[str], None] | None = None
        # The session's own sentence when it refuses a mode. A press that changes nothing
        # and says nothing is the complaint, so this is not optional.
        self.on_refused: Callable[[str], None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._cmds = 0
        self._reported_app: str | None = None
        self.report_windows_focus = report_windows_focus and sys.platform == "win32"
        self._state_lock = asyncio.Lock()
        self._focus_report: dict[str, Any] | None = None
        self._focus_binding: dict[str, Any] | None = None
        self._focus_after_cmd = ""
        self._deadline_timer: Deadline | None = None
        # The element table this client pushes beside its frames. The reader is made once
        # (a walk is expensive and the session's cache wants the same object), the table
        # is compared against the last one so an unchanged tree costs one small message,
        # and the time of the last read keeps a 1 Hz frame loop from walking the tree
        # every second. A client that cannot act on elements never fills these in: the
        # brain would only be shown names it cannot press.
        self._elements_reader: Any = None
        # The picture the last frame() sent. The element push reads it when the tree
        # cannot answer, so the boxes describe the picture the model was shown rather
        # than one captured a moment later.
        self._last_frame_jpeg = b""
        # The client's own answer to "are these the same pixels as the last frame it
        # sent?", kept as the gate's memory. This is the only end that sees the screen
        # as it was captured, and the brain's staleness bound is a question about
        # exactly that fact, so the answer starts here rather than being inferred from
        # a frame's age (`capture/gate.py`, the same gate the brain's own capturer uses).
        self._pixel_gate: Any = None
        # The last thing the picture reader said it could not do. A canvas on a machine
        # with no tesseract would otherwise write the same sentence to the log once a
        # second; the sentence is worth reading once, and a change in it is worth reading.
        self._elements_note = ""
        self._elements_at = 0.0
        self._elements_signature = ""
        self._elements_table = ""
        self._elements_serial = 0

    # ------------------------------------------------------------- what we offer
    def modes(self) -> list[str]:
        """The modes this client can carry out, as the brain will be told."""
        offered = ["dry-run"]
        if getattr(self.dispatcher, "actor", None) is not None:
            offered.append("drive")
            if self.target_app and getattr(self.dispatcher, "posts_input", False):
                # Background is acting on one declared app without taking the screen;
                # it is only honest to offer it when there is such an app *and* a way to
                # post to it. A client that could only carry the line out with the real
                # pointer would be offering the promise and delivering the opposite.
                offered.append("background")
        return offered

    def _selection_source(self, *, replace: bool = False) -> selection_client.Source | None:
        """The source that answers one selection request, or None when this client has none.

        A read is a read of the focused control and a dry-run client can answer it. A
        replace writes into the person's field, so a client with no actor answers None
        here and `answer` refuses it in words instead of pretending it happened.
        """
        if isinstance(self.selection, selection_client.NoSource):
            return None
        if replace and getattr(self.dispatcher, "actor", None) is None:
            return None
        return cast(selection_client.Source, self.selection)

    def capabilities(self) -> list[str]:
        """What this client can do beyond acting: only what it really has."""
        offered: list[str] = []
        if self.on_confirm is None and self.mode != "dry-run":
            offered.append(CONFIRM_UNAVAILABLE)
        elif self.on_confirm is not None and self.desktop_confirmations:
            offered.append(CONFIRM_TARGET_CAPABILITY)
        if getattr(self.dispatcher, "drawings", None) is not None:
            offered.append("draw")
        # A capability says what this client can do here, not what its platform could do
        # with one more package installed, and a client with none advertises nothing so
        # the brain refuses a transform in words instead of asking a question nobody will
        # answer. Reading needs the accessibility reader, not an actor, so a dry-run
        # Windows client that has the extra offers it. Writing goes into the person's
        # field and needs an actor as well - the same rule `elements` follows. The list
        # is environment-dependent on purpose: a read this client cannot make is not a
        # capability, it is a failure the person would read as a bug.
        source = self._selection_source()
        if selection_client.readable(source):
            offered.append(selectionwire.CAPABILITY_READ)
            if getattr(self.dispatcher, "actor", None) is not None:
                offered.append(selectionwire.CAPABILITY_REPLACE)
        # `elements` is what makes the planner prefer `press #N` over coordinates, so it
        # is said only when the dispatcher would carry that line out: a lane this client
        # refuses is a task that fails on our own gap where a coordinate click would have
        # worked.
        if getattr(self.dispatcher, "actor", None) is not None and getattr(self.dispatcher, "supports_elements", False):
            offered.append("elements")
        # `routines` is a claim about this client's own file, not about the machine:
        # the brain only accepts a catalogue from a client that keeps one, and the
        # state folder is a file this client can always write. Without this the
        # session's catalogue is empty however many routines the person has kept, and
        # every "run <name>" answers "unknown routine" - the lane is open at both ends
        # and nothing crosses it.
        offered.append("routines")
        return offered

    # ------------------------------------------------------------------ running
    # A brain that is a second late is not a failed task, and a brain that never
    GRACE = 5.0  # seconds past the deadline a stuck command may still hold the client
    # Past that, the process ends whether or not the loop can run again. A wait_for
    # cannot interrupt a synchronous call: one injection call that never returns
    # blocks the thread, the loop never sees its own timeout, and the client is
    # still alive long after its time - which is what a CI runner saw.
    EXIT_MARGIN = 10.0
    EXIT_DEADLINE = 3

    # answers must not hang. Three attempts over about five seconds, then a message
    # that names the address; a retry that succeeds says so once, so a slow start is
    # visible in the log rather than silent.
    CONNECT_ATTEMPTS = 3
    CONNECT_BACKOFF = (0.25, 1.0)

    async def _connect(self, websockets: Any, timeout: float) -> Any:
        address = self.url
        last: Exception | None = None
        for attempt in range(self.CONNECT_ATTEMPTS):
            try:
                socket = await asyncio.wait_for(websockets.connect(address, max_size=8 << 20), timeout)
                if attempt:
                    print(
                        f"connected to the brain at {address} on attempt {attempt + 1} "
                        f"after {sum(self.CONNECT_BACKOFF[:attempt]):.2f} s",
                        flush=True,
                    )
                return socket
            except (OSError, asyncio.TimeoutError, ConnectionError) as exc:
                last = exc
                if attempt < len(self.CONNECT_BACKOFF):
                    await asyncio.sleep(self.CONNECT_BACKOFF[attempt])
        raise trouble.missing(address, self.CONNECT_ATTEMPTS, last) from last

    def _ask_permissions(self) -> None:
        """On macOS, ask for the panes the doctor reports, on the way in.

        The app used to open with every permission missing and say so only in
        `doctor`, which meant a person had to find System Settings themselves while
        the app sat there unable to see or type. The system prompts once per pane
        and remembers the answer, so this is not a nag, and it is not a blocker: a
        declined prompt leaves the app running with that row still MISSING.
        """
        if sys.platform != "darwin":
            return
        try:
            from drishti.act import perm

            perm.ask()
        except Exception:
            pass

    async def open(self, timeout: float = 10.0) -> dict[str, Any]:
        import websockets

        # The brain refuses a session whose mode the client did not offer, and it
        # is right to. Say which mode is missing here, before the socket opens.
        if self.mode == "background" and not self.target_app:
            # Background is acting on one declared app without taking the screen, so it
            # cannot mean anything until an app is named. Saying "this machine cannot do
            # that" here was false: the machine can drive, and the thing missing is the
            # app. The person reading this ran the exe; they need the one thing to add.
            raise trouble.Refused(
                "Background mode acts on one app and none was named. Add --target-app <app>, "
                "or run with --mode drive to act on the screen while you watch."
            )
        if self.mode not in self.modes():
            # The person reading this downloaded a zip and ran it. "background",
            # "dry-run" and "drive" are our names for modes, not facts they can act on;
            # the fact they need is whether this machine can be controlled at all.
            can = self.modes()
            if can == ["dry-run"]:
                raise trouble.Refused(
                    "this machine cannot be controlled by Drishti, so nothing here can be clicked: "
                    "it can only show what it would do. Run it on the Windows desktop you want it to act on."
                )
            raise trouble.Refused("Drishti cannot do that on this machine. It can " + _in_plain_words(can) + ".")
        self._ws = await self._connect(websockets, timeout)
        await self.send(
            "session.create",
            {
                "mode": self.mode,
                "modes": self.modes(),
                "client": self.client_name,
                "platform": self.platform,
                "capture": "screen",
                "capabilities": self.capabilities(),
                "drive_consent": self.drive_consent,
                **({"target_app": self.target_app} if self.target_app else {}),
                "displays": [
                    {"id": 1, "width_pt": self.display[0], "height_pt": self.display[1], "scale": 1, "origin": [0, 0]}
                ],
            },
        )
        try:
            event = await asyncio.wait_for(self._next(), timeout)
        except asyncio.TimeoutError as exc:
            # The socket is open and the brain has said nothing: the failure a person
            # meets when the brain is up but stuck, and the one that used to surface as
            # "TimeoutError: " with no address and no next step.
            raise trouble.silent(self.url, timeout) from exc
        except Exception as exc:
            from websockets.exceptions import ConnectionClosed

            if isinstance(exc, ConnectionClosed):
                raise trouble.closed_before_session(self.url) from exc
            raise
        if event is None:
            raise trouble.closed_before_session(self.url)
        if event.get("type") != "session.created":
            raise RuntimeError(f"the brain answered {event.get('type')!r} instead of a session")
        self.report.session = event.get("data") or {}
        if self.report.session.get("routines") is True:
            await self.register_routines()
        return self.report.session

    def disarm_deadline(self) -> None:
        """Take the watchdog off the clock, because this client is ending on purpose.

        The deadline timer's whole job is to kill the process when a command is still
        in flight past the session's end. A client that has closed has no command in
        flight, so leaving the timer armed leaves a thread whose only action is
        os._exit() waiting inside a process that has already finished: in the test
        suite that killed pytest itself, mid-run, with a Windows trap instead of a
        summary. Cancelling here is not a courtesy to the tests; it is what the timer
        means.
        """
        # The reference stays: `arm_deadline` answers with the timer this client was
        # armed with, and a client that is closing still owns the timer it had. What
        # matters is that it is cancelled, not that the attribute is empty.
        timer = self._deadline_timer
        if timer is not None:
            timer.cancel()

    def request_quit(self) -> None:
        """The setup page asked to quit. Let the pump unwind and stop its own brain."""
        self._quit_requested.set()

    async def close(self) -> None:
        # The watchdog goes first: everything below is cleanup that can fail, and a
        # client that fails while closing must not also leave a timer that exits the
        # process out from under whoever is reading the failure.
        self.disarm_deadline()
        await self._dismiss_ask()
        if self._monitor is not None:
            self._monitor.stop()
            self._monitor = None
        if self._escape_task is not None:
            with suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(self._escape_task, 1.0)
        # The border is the last thing to go: a person who looks up as the session
        # ends should see it leave rather than have it vanish mid-run.
        lamp = getattr(self, "lamp", None)
        if lamp is not None:
            lamp.off()
        border = getattr(self, "border", None)
        if border is not None:
            border.close()
        if self._ws is not None:
            await self._ws.close()
            self._ws = None

    async def send(self, kind: str, data: dict[str, Any]) -> None:
        """Say something to the brain, or say nothing when there is no brain to say it to.

        `close()` sets `_ws` to None, so anything that sends after a dropped connection -
        the frontmost-app state a Windows run reports, for one - was raising AttributeError
        on NoneType and losing the sentence the person needed. A client with no socket has
        nothing to send; the record in `report` is what the page reads.
        """
        if self._ws is None:
            return
        await self._ws.send(json.dumps({"type": kind, "data": data}))

    def consent_state(self) -> dict[str, Any]:
        """What the panel shows about the yes the first frame is waiting for."""
        asked = self.pending_consent
        if not asked:
            return {"needed": False, "lines": [], "consent_id": ""}
        return {
            "needed": True,
            "lines": [str(line) for line in asked.get("lines") or []],
            "consent_id": str(asked.get("consent_id") or ""),
        }

    async def answer_consent(self, approved: bool, *, consent_id: str | None = None) -> dict[str, Any]:
        """Send the person's answer to the question the brain asked.

        The question is cleared first, so a second press on the panel cannot answer a
        question that is already answered.
        """
        asked = self.pending_consent
        if not asked or (consent_id is not None and asked.get("consent_id") != consent_id):
            return {"answered": False}
        self.pending_consent = None
        await self.send("consent.reply", {"consent_id": asked.get("consent_id"), "approved": bool(approved)})
        return {"answered": True, "approved": bool(approved)}

    async def say(self, text: str) -> None:
        await self.send("input.text.append", {"text": text})

    async def set_mode(self, mode: str) -> None:
        """Ask the session for a mode. The session decides; the panel is told the answer.

        The mode belongs to the session - it is what decides whether a line is sent - so a
        press on a tab is a request, not a local change. The session validates it (an
        unavailable mode, or drive without consent, is refused) and emits the mode it is
        actually in, which is what the panel then paints.
        """
        await self.send("client.set_mode", {"mode": mode})

    # ------------------------------------------------------------------ routines
    async def register_routines(self) -> list[dict[str, Any]]:
        """Send the catalogue this machine keeps, so "run <name>" can mean something.

        The brain replaces the session's catalogue with this list and replays nothing
        else, so a client that never sends this leaves the lane open at both ends and
        empty in the middle. Rows the brain would refuse are left out and named here:
        a refused `routines.set` is an error, and an error closes the session, so one
        bad row in a hand-edited file must not be able to take the connection with it.
        """
        rows, complaints = routine_store.read_rows()
        for complaint in complaints:
            print(complaint, flush=True)
        self.routines = rows
        await self.send("routines.set", {"routines": rows})
        return rows

    async def keep_routine(self, plan: Any) -> str:
        """Keep a routine the brain offered. The name it took, or "" when nothing was kept.

        Saving is announced rather than asked: the plan holds no field value, no typed
        word and no coordinate, it cannot act until the person says "run <name>", and
        the line that says so also says where the file is. A person who does not want
        it deletes one entry; a person who is asked twice for every task ends up
        answering questions instead of working.
        """
        rows, name, fresh = routine_store.remember(plan)
        if not name:
            # A plan this client will not keep is said out loud: it is the brain and the
            # client disagreeing about the shape of a routine, and a silence there is a
            # lane that looks idle instead of broken.
            print("the brain offered a routine this client will not keep: it is not one it can register", flush=True)
            return ""
        self.routines = rows
        file = routine_store.write_rows(rows)
        if self.report.session.get("routines") is True:
            await self.send("routines.set", {"routines": rows})
        if fresh:
            print(
                f'Saved as a routine: say "run {name}" and it repeats without the model. Kept in {file}',
                flush=True,
            )
        return name

    async def task_action(self, action: str, task_id: int) -> None:
        """Re-run, dismiss or finish a task from the app's list.

        The three are one control surface and one sender. The brain handles them in one
        case, and until this existed the app could show the task list and do nothing
        with it: a list that reads the brain's state and cannot act on it is a control
        surface with no controls.
        """
        if action not in ("activate", "dismiss", "finish"):
            raise ValueError("unknown task action")
        await self.send(f"task.{action}", {"task_id": int(task_id)})

    async def frame(
        self,
        jpeg: bytes,
        *,
        width: int,
        height: int,
        captured: float | None = None,
        unchanged: bool | None = None,
    ) -> None:
        """Hand over one captured frame, in the protocol's own framing.

        `captured` is when the picture was taken, and it goes in the header and in the
        meta line as the same number. Stamping here instead made the header carry the
        send time, so a frame captured before a task but delivered after it could look
        newer than the task - and the brain had nothing else to order by.
        """
        import struct

        self._seq += 1
        stamp = time.time() if captured is None else float(captured)
        await self._ws.send(struct.pack(FRAME_HEADER, FRAME_KIND, stamp, self._seq) + jpeg)
        meta: dict[str, Any] = {
            "seq": self._seq,
            "width": width,
            "height": height,
            "display": 1,
            "captured": stamp,
            "windows": 1,
        }
        if unchanged is not None:
            # The client's own verdict on the pixels, sent with the frame it is about.
            # A brain that does not know the key ignores it; a brain that does may use
            # it as the one thing that can say "the screen has not moved since the
            # picture you were shown".
            meta["unchanged"] = bool(unchanged)
        await self.send("media.frame.meta", meta)
        # What is in front, which the brain needs to choose between typing into the
        # screen and building a file from it. Reported when it changes, not with
        # every frame: the brain treats a client.state as a fresh focus report, and
        # one per frame would keep telling it the focus had just moved.
        self._last_frame_jpeg = jpeg
        await self.elements(width, height)
        await self.state()
        self.report.frames += 1

    def _pixels_held(self, jpeg: bytes) -> bool:
        """Whether this picture is the screen the last one showed, by the client's gate.

        `True` only with room to spare: the score must be under half the gate's own
        threshold, because a score sitting near it is a change too small to call, and
        calling one of those "unchanged" would let a stale map pass a staleness check.
        A picture that cannot be decoded is not a match, so a client whose own read
        fails never claims the screen held still.

        The blind spot this buys, written here because it is the cost of the answer: the
        claim is about the moment this frame was grabbed. A dialog that appears and is
        dismissed between two grabs - a second at this cadence - is never in a picture,
        and a control whose pixels did not change but whose meaning did (a button that
        now submits a different form) is not something pixels can see.
        """
        from io import BytesIO

        from PIL import Image

        from drishti.capture.gate import SURE_BELOW, ChangeGate

        try:
            with Image.open(BytesIO(jpeg)) as image:
                image.load()
                if self._pixel_gate is None:
                    self._pixel_gate = ChangeGate()
                gate: Any = self._pixel_gate
                _keep, _changed, score = gate.check(image.convert("RGB"), time.monotonic())
        except Exception:  # a picture this client cannot read is not a match
            self._pixel_gate = None
            return False
        return bool(score < gate.threshold * SURE_BELOW)

    ELEMENTS_INTERVAL = 1.0
    ELEMENTS_READ_S = 1.0

    def _read_elements(self, reader: Any, width: int, height: int) -> tuple[list[Any], str]:
        """This frame's rows, and which readers made them. Runs off the event loop.

        The tree is read first and the picture only when the tree cannot answer -
        `structure/ocr_read.py` holds that rule and the reason for it. What this adds
        is the frame: the picture the model was just shown, and the display geometry
        the boxes have to be converted with, because a box in frame pixels and a click
        in screen pixels is the mistake this product has already paid for once.

        A reader that cannot run is a sentence, not an empty table: the caller sends
        the tree alone and the note goes to the client's log, where a person can find
        the command that installs the reader.
        """
        from types import SimpleNamespace

        from drishti.structure import ocr, ocr_read

        frame = SimpleNamespace(
            jpeg=self._last_frame_jpeg,
            width=width,
            height=height,
            meta={"display": 1},
        )
        display = SimpleNamespace(width_pt=self.display[0], height_pt=self.display[1])
        # This client is a second process and the brain's spoken language is not on the
        # wire, so the config file and the environment are where it reads the language to
        # read the screen in. Without them this path stays English, which is how a
        # Telugu-first product ended up unable to read a Telugu control name in a picture.
        # A `--stt-language` on the brain's command line is the one source that does not
        # reach this process; the brain's own reader has it.
        # THE APP THIS CLIENT WAS TOLD TO ACT IN, read as that app. Without it the read
        # answered about whatever window was in front: the v0.3.4 tag run gave the client
        # `--target-app drishti-click-probe`, the client opened its own first-run page in a
        # browser, and the session's table came back as a browser tab strip - row #1 was a
        # `tab` named `TabView` at (52,61,340,32). The plan pressed that instead of the
        # probe's button and the window counted nothing. A client bound to one app reads
        # that app, whatever the person is looking at.
        root = None
        find = getattr(reader, "window", None)
        if self.target_app and callable(find):
            try:
                root = find(title_contains=self.target_app)
            except Exception as exc:  # noqa: BLE001 - a window not found is not a crash
                root = None
                try:
                    from . import applog

                    applog.write(f"elements: no window for {self.target_app!r} ({type(exc).__name__}: {exc})")
                except Exception:
                    pass
        read = ocr_read.read_screen(
            reader,
            frame,
            root=root,
            display=display,
            platform=sys.platform,
            requested=ocr.configured_language(),
        )
        if read.note != self._elements_note:
            self._elements_note = read.note
            if read.note:
                try:
                    from . import applog

                    applog.write(f"elements: {read.note}")
                except Exception:
                    pass
        return read.elements, read.source or "tree"

    async def elements(self, width: int, height: int) -> None:
        """Send the target app's element table beside this frame, when we can act on one.

        The protocol has carried `ax.elements` since the beginning and only the Rust
        clients ever sent it: the Python client pushed a picture and nothing else, so a
        brain that is not on this machine - the case the wire exists for - had no way to
        learn a control's name and every line it wrote was a coordinate. This is the
        push, from the tree the same client reads before it acts.

        Four rules, each of them a way this stays honest:

        * only when `elements` is one of this client's capabilities. That capability is
          offered only when there is an actor to carry `press #N` out; a table from a
          client that cannot press is names the brain is told to use and cannot.
        * only with a declared target app. The brain accepts tables from a client bound
          to one app and refuses them otherwise (PROTOCOL.md, `server/session.py`), and a
          refusal here would be a table sent every second for nothing.
        * at most once a second, and `unchanged: true` when the tree is the same as the
          last one: a frame loop runs at 1 Hz and a walk of a real tree costs more than
          the frame does.
        * a reader that fails sends nothing at all. An empty table is a claim that the
          screen has no controls on it, which is the one thing this must never say when
          the truth is that the read did not happen.
        """
        if not self.target_app or "elements" not in self.capabilities():
            return
        now = time.monotonic()
        if now - self._elements_at < self.ELEMENTS_INTERVAL:
            return
        self._elements_at = now
        reader = self._elements_reader
        if reader is None:
            try:
                from drishti.structure.reader import make_reader

                if sys.platform not in ("win32", "linux") and not sys.platform.startswith("linux"):
                    return  # no reader for this desktop, so no table is claimed
                reader = make_reader(
                    "win32" if sys.platform == "win32" else "linux",
                    timeout_s=self.ELEMENTS_READ_S,
                )
            except Exception:
                return
            self._elements_reader = reader
        try:
            found, source = await asyncio.to_thread(self._read_elements, reader, width, height)
        except Exception:
            return
        if not found:
            return
        from types import SimpleNamespace

        from drishti.client.ax import actionable, table_payload

        payload = table_payload(
            actionable(found),
            frame=SimpleNamespace(width=width, height=height, meta={"display": 1}),
            display=SimpleNamespace(width_pt=self.display[0], height_pt=self.display[1]),
            frame_seq=self._seq,
            table_id=self._elements_table or "c0",
        )
        if not payload.get("elements"):
            # Every element was dropped by the frame's own bounds: a scale or an origin
            # is wrong, and an empty table would read as a screen with no controls.
            return
        signature = json.dumps(payload["elements"], sort_keys=True)
        if signature == self._elements_signature and self._elements_table:
            await self.send(
                "ax.elements",
                {"table": self._elements_table, "frame_seq": self._seq, "frame": [width, height], "unchanged": True},
            )
            return
        self._elements_serial += 1
        # The id names the readers that made this table, the way the brain's own ids do
        # (`uia-42`, `atspi-42`): "it clicked the wrong Save" has a different answer
        # depending on whether the table came from the app's tree or from a picture.
        self._elements_table = f"c{self._elements_serial}-{source}"
        self._elements_signature = signature
        payload["table"] = self._elements_table
        payload["frame"] = [width, height]
        await self.send("ax.elements", payload)

    async def audio(self, pcm: bytes, *, captured: float | None = None) -> None:
        """One block of speech, in the same envelope the brain already reads frames in.

        Kind 2 is audio: the brain has decoded it since push to talk existed, and the
        client had never sent one. The timestamp is when the block was captured, so a
        block that queues behind a screenshot is still ordered by when it was spoken.
        """
        import struct

        self._seq += 1
        stamp = time.time() if captured is None else float(captured)
        await self._ws.send(struct.pack(FRAME_HEADER, AUDIO_KIND, stamp, self._seq) + pcm)
        self.report.audio_blocks += 1

    async def audio_end(self) -> None:
        """The take is over: this is what makes the brain transcribe it.

        The wall-clock time is when the person stopped talking - the talk keys came up,
        or the voice gate closed the utterance. The brain times a spoken turn from it,
        so a block still queued on the way to the socket is part of the wait rather than
        something the clock hides.
        """
        await self.send("input.audio.end", {"seq": self._seq, "speech_end": time.time()})

    async def state(self, *, force: bool = False) -> None:
        """Report the actual foreground app and its focused control, never its value."""
        from .win_input import foreground_app
        from drishti.engine.confirmtarget import read_target

        async with self._state_lock:
            name = foreground_app()
            focus: dict[str, Any] | None = None
            binding: dict[str, Any] | None = None
            in_scope = not self.target_app or name.casefold() == self.target_app.casefold().removesuffix(".exe")
            if self.report_windows_focus and name and in_scope:
                target = await read_target(None)
                if target is not None and name == foreground_app():
                    focus = {"role": target.control.role, "title": target.control.name[:200], "native_focus": True}
                    if target.is_password:
                        focus["is_password"] = True
                    if target.text_field:
                        binding = target.binding(None)
                        previous = (self._focus_report or {}).get("native_focus_id")
                        focus["native_focus_id"] = (
                            previous if binding == self._focus_binding and previous else uuid.uuid4().hex
                        )
                    if self._focus_after_cmd:
                        focus["after_cmd"] = self._focus_after_cmd
            if not force and name == self._reported_app and focus == self._focus_report:
                return
            await self.send(
                "client.state",
                {
                    "frontmost_app": name or None,
                    **({"ax_focus": focus} if focus is not None else {}),
                },
            )
            self._reported_app, self._focus_report, self._focus_binding = name, focus, binding

    def arm_deadline(self) -> Deadline | None:
        """End the process at the deadline even if the loop cannot get there.

        `None` for `seconds` means there is no deadline: the client is the program a
        person installed, its face is an icon, and it is open until they close it. A
        watchdog armed for a deadline nobody set would end a session the person was
        still using, which is the defect this exists to not repeat.

        Armed once. The entry point arms it before the first thing that can raise
        and run() arms it again; the second call returns the timer already armed
        rather than starting a second one, so a client cannot end early on a
        deadline it did not mean.

        The pump's own bound is an asyncio wait_for, and a wait_for only takes
        effect when the loop runs. A synchronous command that never returns holds
        the thread, so the bound is a thread that exits instead.
        """

        def stop() -> None:
            # A windowed build has no console: sys.stdout and sys.stderr are None, so
            # flushing them raised AttributeError inside this thread and the exit below
            # never ran. The packaged client was still alive at 120 s with the watchdog
            # armed at 40 s because of that one line. The exit is in a finally so
            # nothing above it can stop it.
            try:
                print("the client reached its deadline with a command still in flight", flush=True)
                for stream in (sys.stdout, sys.stderr):
                    if stream is not None:
                        stream.flush()
            except Exception:
                pass
            finally:
                os._exit(self.EXIT_DEADLINE)

        if self.seconds is None:
            return None
        if self._deadline_timer is not None:
            return self._deadline_timer
        timer = arm_deadline_after(self.seconds + self.GRACE + self.EXIT_MARGIN, stop)
        self._deadline_timer = timer
        return timer

    def audio_threadsafe(self, pcm: bytes) -> None:
        """One block from the microphone's thread, onto the client's own loop.

        The microphone reads on its own thread and the socket belongs to the loop, so the
        block is handed across rather than awaited from the wrong thread. A block that
        arrives before the session is open is dropped, not queued: a take that started
        before the brain answered is a take nobody can transcribe.
        """
        loop = self._loop
        if loop is None or not pcm:
            return
        try:
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.audio(pcm)))
        except RuntimeError:  # the loop closed while a block was in flight
            pass

    def audio_end_threadsafe(self) -> None:
        """The take is over, from the microphone's thread."""
        loop = self._loop
        if loop is None:
            return
        try:
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.audio_end()))
        except RuntimeError:
            pass

    async def run(self) -> ClientReport:
        """Open, say the thing if there is one, and answer until the time is up."""
        self._ask_permissions()
        timer = self.arm_deadline()
        # The microphone's thread needs the loop this client runs on, and it has to be
        # the loop that owns the socket: one loop, one sender.
        self._loop = asyncio.get_running_loop()
        started = time.monotonic()
        frames: asyncio.Task[None] | None = None
        front: asyncio.Task[None] | None = None
        try:
            # Inside the try on purpose: open() can fail on all three of its paths, and
            # the deadline armed above must be cancelled on every one of them or a
            # process that hosts the client gets os._exit'd by a timer for a session
            # that never opened.
            if self.desktop_confirmations:
                self._start_desktop()
            await self.open()
            # Tell the brain what is in front before the first line. Background mode
            # types into one named app and asks this question before it acts, and until
            # now nothing in the client ever called state(), so the answer was always
            # "unknown" and every line was refused with a reason the model could not fix.
            if sys.platform == "win32":
                await self.state()
                front = asyncio.create_task(self._watch_front())
            if self.frames is not None:
                frames = asyncio.create_task(self._send_frames())
                await asyncio.sleep(0.2)  # the first frame before the words
            elif self._screen_grabber() is not None:
                frames = asyncio.create_task(self._capture_frames())
                await asyncio.sleep(0.2)  # the first frame before the words
            if self.utterance:
                await self._say(self.utterance)
            try:
                if self.seconds is None:
                    # No clock and no wait_for: the loop ends when the brain closes the
                    # session or when the person stops the client, and those are the two
                    # endings an installed program has.
                    await self._pump()
                else:
                    await asyncio.wait_for(self._pump(), self.seconds + self.GRACE)
            except asyncio.TimeoutError:
                # The pump checks the clock between events, so one command that
                # never returns would keep the process alive past its time - which
                # is what happened on a CI runner: the exe was still running when
                # the job was cancelled. The client always exits when its time is
                # up, and says that a command was still in flight.
                self.report.closed = "time (a command was still in flight)"
            self._check_the_close(started)
        finally:
            if frames is not None:
                frames.cancel()
            if front is not None:
                front.cancel()
            await self.close()
            if timer is not None:
                timer.cancel()
        return self.report

    def _check_the_close(self, started: float) -> None:
        """A brain that goes away before the last task finishes is a failure, not an ending.

        The ordinary endings are the clock and a finished task. A close after the last
        task reached done is ordinary too - the brain says what it did and hangs up - so
        it is recorded as done and the client exits 0. A close at any other time means
        the task did not finish, and the person is told so with a status a script reads.

        This is the failure the client used to call a success: report.session was set,
        the entry point only looked at that, and a brain that died mid-task exited 0.
        """
        closed = self.report.closed
        detail = ""
        if closed == "the brain closed the session":
            went_away = True
        elif closed.startswith("closed: "):
            went_away = True
            detail = closed[len("closed: ") :]
        else:
            went_away = False
        if not went_away:
            return
        if self._settled():
            self.report.closed = "done (the brain closed the session after the last task finished)"
            return
        raise trouble.died(self.url, time.monotonic() - started, detail)

    FRONT_INTERVAL = 1.0

    # How often the live screen goes to the brain, in seconds. One second is the
    # cadence the supplied-picture resend and the front watcher already use, and a
    # grab at 1024x768 is about 15 ms, so the session pays for one frame a second and
    # nothing else. The picture is capped and encoded with the same two numbers the
    # rest of the product captures with (`Config.max_edge` and `Config.jpeg_quality`),
    # written here rather than imported so a client does not build a config to take a
    # screenshot.
    CAPTURE_INTERVAL = 1.0
    # The last frame size printed, so a changing screen logs as it changes and a still
    # resent at 1 Hz does not.
    _last_printed_bytes = -1
    CAPTURE_MAX_EDGE = 1280
    CAPTURE_JPEG_QUALITY = 70

    async def _watch_front(self) -> None:
        """Keep telling the brain what is in front, while it changes.

        A person switching windows is the event this exists for: background mode acts
        in one named app, and the brain refuses a line whose app is not the one in
        front. `state()` already sends nothing when the answer has not changed, so the
        cost of asking once a second is one local call and no traffic.
        """
        while True:
            try:
                await self.state()
            except Exception:
                return  # a closed socket ends the watcher, not the session
            await asyncio.sleep(self.FRONT_INTERVAL)

    async def _send_frames(self) -> None:
        """Send the same picture as the screen, as a client with a camera would."""
        from io import BytesIO

        from PIL import Image

        if self.frames is None:
            return
        with Image.open(self.frames) as image:
            width, height = image.size
            buffer = BytesIO()
            image.convert("RGB").save(buffer, format="JPEG", quality=80)
        jpeg = buffer.getvalue()
        # The picture is made once, so its capture time is when it was made: resending it
        # must not invent a new one, or every resend would look like a fresh screen.
        captured = time.time()
        while True:
            await self.frame(jpeg, width=width, height=height, captured=captured)
            await asyncio.sleep(1.0)

    def _screen_grabber(self) -> Callable[[], tuple[bytes, int, int]] | None:
        """The screen this machine will hand over, or None when there is none to take.

        The client is where a desktop's screen is read. The Windows client grabs it in
        Rust (`clients/windows/src/win/grab.rs`) and the Rust Linux client does the same
        in `clients/linux/src/grab_x11.rs`, but the Python client a Linux package
        installs had no grabber at all: its only frame sender resends a picture passed
        in with `--frames`, so a person who typed an instruction into the installed app
        got "Drishti is not getting the screen" and nothing else. This is that grabber,
        built from the capture ladder the rest of the tree already uses.

        None is an answer, not a failure: a box with no desktop (a CI runner, a
        headless check) has nothing to take, and the brain's own sentence for that is
        the one a person should read.
        """
        if self._capture is not None:
            return self._capture
        if sys.platform == "win32":
            # The packaged Windows client captures in Rust. A second grabber in Python
            # would be a second answer to "what is on screen", which is the shape this
            # tree keeps removing.
            return None
        try:
            from drishti.capture.backends import make_backend
            from drishti.capture.displays import pick_display
            from drishti.capture.gate import encode_jpeg
        except Exception as exc:  # a build without Pillow or mss has no capture
            print(f"[drishti] no screen capture on this build: {exc}", flush=True)
            return None
        try:
            display = pick_display(self.capture_display)
            backend = make_backend("auto")
        except Exception as exc:  # Wayland without a portal, no DISPLAY, no X server
            print(f"[drishti] no screen capture on this machine: {exc}", flush=True)
            return None

        def grab() -> tuple[bytes, int, int]:
            from drishti.capture import vault

            image = backend.grab(display, self.CAPTURE_MAX_EDGE)
            # These pixels leave this machine for the brain and then for a model, so a
            # password manager's window is blacked out here, before the encoder. The
            # session's own capturer does this; a grab that skipped it would be a frame
            # the vault could leave by.
            image, note = vault.black_out_frame(image, display)
            if note:
                print(f"[drishti] password manager window: {'; '.join(note)}", flush=True)
            return encode_jpeg(image, self.CAPTURE_JPEG_QUALITY), image.width, image.height

        return grab

    async def _capture_frames(self) -> None:
        """Send the live screen, once a second, for as long as the session is open.

        The grab runs in a thread because it is a blocking call into X (or the portal),
        and a client that stalled its own loop for a screenshot would stop answering
        the brain it is feeding. One failure ends the loop with a sentence instead of a
        retry: a grabber that cannot work does not start working, and a loop that keeps
        failing buries the reason under its own noise.
        """
        grab = self._screen_grabber()
        if grab is None:
            return
        while True:
            try:
                jpeg, width, height = await asyncio.to_thread(grab)
            except Exception as exc:
                self.report.capture_error = f"{type(exc).__name__}: {exc}"
                print(f"[drishti] screen capture stopped: {type(exc).__name__}: {exc}", flush=True)
                return
            await self.frame(
                jpeg,
                width=width,
                height=height,
                captured=time.time(),
                unchanged=self._pixels_held(jpeg),
            )
            # The size is printed because "the screen is being sent" is a claim a person
            # can only check by watching the picture change: a still resent at 1 Hz and a
            # live grab read the same in a log that counts frames.
            #
            # Once, and then once a minute: measured on 20 December 2026, the client
            # printed one line a second forever and nothing else, so the only sign of
            # life a person got read as a debug trace. The first line now says what
            # connected and in which mode; after that the frames are a heartbeat.
            if self._seq == 1:
                print(
                    f"[drishti] connected to {self.url} | mode {self.mode} | "
                    f"screen {width}x{height} | the brain names the model it uses",
                    flush=True,
                )
            # A line per frame was a debug trace; a line only once a minute is a client
            # that cannot say whether it is still looking. So: the first frame, every
            # frame whose size differs from the last one printed, and a heartbeat once a
            # minute. A still resent at 1 Hz prints once, which is the truth about it; a
            # screen that changes prints as it changes, which is what a person watching
            # and a check counting frames both need.
            if self._seq == 1 or self._seq % 60 == 0 or len(jpeg) != self._last_printed_bytes:
                self._last_printed_bytes = len(jpeg)
                print(f"[drishti] frame {self._seq} {width}x{height} {len(jpeg)} bytes", flush=True)
            await asyncio.sleep(self.CAPTURE_INTERVAL)

    async def _pump(self) -> None:
        deadline = None if self.seconds is None else time.monotonic() + self.seconds
        while True:
            if self._quit_requested.is_set():
                self.report.closed = "quit"
                return
            if deadline is None:
                left = 1.0
            else:
                left = deadline - time.monotonic()
                if left <= 0:
                    self.report.closed = "time"
                    return
            try:
                event = await asyncio.wait_for(self._next(), min(left, 1.0))
            except asyncio.TimeoutError:
                if self.exit_when_done and self._settled():
                    self.report.closed = "done"
                    return
                continue
            except Exception as exc:  # the socket closed: say so rather than hang
                self.report.closed = f"closed: {type(exc).__name__}: {exc}"
                return
            if event is None:
                self.report.closed = "the brain closed the session"
                return
            await self._handle(event)
            await self.say_next()
            if self.exit_when_done and self._settled():
                # The brain marks the task finished as the last line goes out, and
                # the line after it can still be in flight. Give the socket a beat
                # before leaving, or the last command is never answered.
                seen = len(self.report.commands)
                try:
                    await asyncio.wait_for(self._drain(), 0.5)
                except asyncio.TimeoutError:
                    pass
                if len(self.report.commands) == seen:
                    self.report.closed = "done"
                    return

    async def _drain(self) -> None:
        """Handle whatever is already waiting, until the socket goes quiet."""
        while True:
            event = await asyncio.wait_for(self._next(), 0.25)
            if event is None:
                return
            await self._handle(event)

    def _voice_frame(self, message: bytes) -> None:
        """Media from the brain: the reply's audio, and the stop and start around it.

        A frame that is not one of ours is dropped rather than raised: the socket is
        the brain's, and a malformed block is not a reason to end a session.
        """
        try:
            kind, _stamp, _seq = struct.unpack_from(FRAME_HEADER, message)
        except struct.error:
            return
        self.voice.receive(kind, message[struct.calcsize(FRAME_HEADER) :])

    def _settled(self) -> bool:
        return bool(self.report.tasks) and str(self.report.tasks[-1].get("state")) in DONE_STATES

    async def _say(self, text: str) -> None:
        """Say one sentence of the script, and mark where the session stood."""
        self._cue_tasks = len(self.report.tasks)
        self._cue_said = len(self.report.said)
        await self.say(text)

    async def say_next(self) -> None:
        """Say the next sentence of a script, once the one before it has been answered.

        A run given one sentence never comes here. A run given several is a
        conversation: the second is sent when the task the first started has reached an
        end, because "and what did you just write?" asked while the first task is still
        planning is a different question. A sentence that was talk rather than a task
        creates no task to wait for, so it is answered instead - the reply is the cue.
        Each task cues at most one sentence, so several updates for one task do not spend
        the script on it.
        """
        if not self.then:
            return
        since = self.report.tasks[self._cue_tasks :]
        if since:
            newest = since[-1]
            if str(newest.get("state")) not in FINISHED_STATES:
                return
            key = int(newest.get("task_id", -1))
            if key in self._cued:
                return
            self._cued.add(key)
        elif len(self.report.said) <= self._cue_said:
            # No task yet and nothing said yet: either a task is about to be admitted
            # or a conversation is being answered. Both arrive within a beat, and the
            # next event decides which.
            return
        await self._say(self.then.pop(0))

    async def _next(self) -> dict[str, Any] | None:
        while True:
            message = await self._ws.recv()
            if isinstance(message, bytes):
                self._voice_frame(message)
                continue
            if not message:
                return None
            return dict(json.loads(message))

    def _start_desktop(self) -> None:
        from drishti.act.interrupt import UserInputMonitor
        from drishti.pill.win import has_input_desktop
        from .confirm import DesktopConfirmation

        if not has_input_desktop():
            return
        loop = asyncio.get_running_loop()

        def on_kill() -> None:
            loop.call_soon_threadsafe(self._escape)

        self._monitor = UserInputMonitor(self._kill, on_kill=on_kill)
        self._monitor.start()
        if self._monitor.error is None:
            self.on_confirm = DesktopConfirmation(self.mode, self._kill).ask

    def _escape(self) -> None:
        self._escape_task = asyncio.create_task(self._send_escape())

    async def _send_escape(self) -> None:
        # The shared kill flag is already set, before this message gets a turn on
        # the loop. Even an in-flight Yes cannot run a new command after that.
        self._approved_ask = None
        await self._dismiss_ask()
        if self._ws is not None:
            await self.send("computer.input.nack", {"scope": "escape", "cmd_ids": [], "released": []})

    async def _dismiss_ask(self) -> None:
        task, self._ask_task = self._ask_task, None
        self._ask_event = None
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task

    async def _reply_to_ask(self, event: dict[str, Any]) -> None:
        try:
            unavailable = False
            try:
                approved = await self._answered(event)
            except NoConfirmationWindow:
                approved, unavailable = False, True
            if approved and self.desktop_confirmations:
                # The same question ID cannot grant consent to a different dispatch.
                approved = all(isinstance(event.get(k), str) and event[k] for k in ("cmd_id", "line"))
                self._approved_ask = event if approved else None
            if not self._kill.stopped:
                # The evidence travels with the answer. Without it the brain has only
                # the word "yes", and a yes nothing attests is what row 30 of the audit
                # is about: a prompt that was shown, not a person who answered.
                await self.send(
                    "confirm.reply",
                    {
                        "confirm_id": event["confirm_id"],
                        "approved": approved,
                        "evidence": self.last_evidence,
                        **({"unavailable": True} if unavailable else {}),
                    },
                )
        finally:
            # One task owns one ID. A prior task cannot clear the next prompt.
            if self._ask_task is asyncio.current_task():
                self._ask_task = None
                self._ask_event = None

    async def _answered(self, asked: dict[str, Any]) -> bool:
        """The person's answer, with the bound owned by this read.

        The brain bounds the whole round trip, but a bound above a blocking read
        is not a bound on the read: when the wait expires up there, the read here
        stays alive, eats the keys typed for the next question, and keeps the
        client in the confirmation it was in. So the read is bounded here too, by
        the question's own countdown, and a wait that runs out cancels it - a
        question nobody answered is a no.
        """
        self.last_evidence = None
        if self.on_confirm is None:
            # Nobody to ask. A client with no prompt refuses; it does not approve.
            return False
        window = asked.get("countdown_s")
        try:
            timeout = float(window) if window is not None else CONFIRM_ANSWER_S
        except (TypeError, ValueError):
            timeout = CONFIRM_ANSWER_S
        if not math.isfinite(timeout) or timeout <= 0:
            timeout = CONFIRM_ANSWER_S
        timeout = min(timeout, CONFIRM_ANSWER_S)
        deadline = time.monotonic() + timeout
        try:
            answer = self.on_confirm({**asked, "deadline": deadline} if self.desktop_confirmations else asked)
            if asyncio.iscoroutine(answer) or isinstance(answer, asyncio.Future):
                answer = await asyncio.wait_for(answer, timeout)
            if isinstance(answer, dict):
                # The desktop prompt answers with its evidence; an older callable
                # answers with a bare bool, which carries none.
                self.last_evidence = answer.get("evidence")
                return answer.get("approved") is True and time.monotonic() < deadline
            return answer is True and time.monotonic() < deadline
        except NoConfirmationWindow:
            raise
        except Exception:
            return False

    async def _handle(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        data = event.get("data") or {}
        if self.on_event is not None:
            self.on_event(event)
        # Any message may carry the count of elements the brain read for this turn.
        # Read wherever it appears so the client does not depend on which message the
        # brain chose to put it in.
        if isinstance(data.get("elements"), int):
            self.report.elements = int(data["elements"])
        if kind == "mode":
            # The session's own answer to a press, and its mode at any other time it
            # chooses to say. The panel paints this and nothing else: a tab that showed
            # "Drive" over a session that is planning would be the claim this product
            # exists not to make.
            mode = data.get("mode")
            refused = data.get("refused")
            if isinstance(refused, str) and refused and self.on_refused is not None:
                self.on_refused(refused)
            elif isinstance(mode, str) and self.on_mode is not None:
                self.on_mode(mode)
        elif kind == "computer.commands":
            for cmd in data.get("cmds", []) or []:
                await self._carry(cmd)
        elif kind == "consent.request":
            asked = dict(data)
            key = asked.get("consent_id")
            if not isinstance(key, str) or not key:
                return
            if self.auto_consent:
                # Nothing is carried out in a dry run, so there is nothing to consent to.
                # The reply is sent here rather than left to a panel: `on_consent` answers
                # "could the question be shown", not "yes", and a client that returned
                # True without sending this reply left the brain waiting for an answer
                # nobody could give - measured on 20 December 2026 as a task that was
                # accepted and never appeared.
                print("[drishti] dry run: the screen is read and nothing is carried out", flush=True)
                await self.send("consent.reply", {"consent_id": key, "approved": True})
                return
            if self.on_consent is None:
                # Headless, or a surface that cannot show the list: the person was never
                # asked, and an answer this client invents would be a yes nobody gave.
                await self.send("consent.reply", {"consent_id": key, "approved": False, "unavailable": True})
                return
            self.pending_consent = asked
            # The reply is the person's, from the panel: nothing is answered here. A
            # surface that could not be shown says so at once rather than leaving the
            # brain waiting ten minutes for an answer nobody can give.
            if self.on_consent(asked) is False:
                self.pending_consent = None
                await self.send("consent.reply", {"consent_id": key, "approved": False, "unavailable": True})
        elif kind == "consent.closed":
            if self.pending_consent and self.pending_consent.get("consent_id") == data.get("consent_id"):
                self.pending_consent = None
        elif kind == "confirm.request":
            asked = dict(data)
            self.report.confirms.append(asked)
            key = asked.get("confirm_id")
            if not isinstance(key, str) or not key:
                return  # never send a reply that could resolve another question
            if self.desktop_confirmations and self.on_confirm is not None and not self._kill.stopped:
                if self._ask_task is None:
                    self._approved_ask = None
                    self._ask_event = asked
                    self._ask_task = asyncio.create_task(self._reply_to_ask(asked))
                elif self._ask_event is not None and key != self._ask_event["confirm_id"]:
                    # A second simultaneous question cannot borrow the first's Yes.
                    await self.send("confirm.reply", {"confirm_id": key, "approved": False})
            else:
                # Headless and unattended clients answer No immediately.
                await self._reply_to_ask(asked)
        elif kind in (selectionwire.READ, selectionwire.REPLACE):
            source = self._selection_source(replace=kind == selectionwire.REPLACE)
            # A selection is an accessibility read, and a replace writes into the
            # person's field. Both are desktop calls: they belong to the thread that
            # owns the apartment, and neither may hold this loop while it works.
            reply = await on_the_desktop(selection_client.answer, kind, dict(data), source)
            if reply is not None:
                await self.send(reply[0], reply[1])
        elif kind == "say":
            text = str(data.get("text", ""))
            self.report.said.append(text)
            print(text, flush=True)
        elif kind == "task.updated":
            self.report.tasks.append(
                {
                    "task_id": data.get("task_id"),
                    "state": data.get("state"),
                    "title": data.get("title", ""),
                }
            )
            routine = data.get("routine")
            if isinstance(routine, dict):
                # The brain offers a plan only for a successful, user-started task, and
                # only one it can replay without a field value or a coordinate in it.
                # Keeping it is what fills the catalogue the next session registers;
                # dropping it here is how the lane stayed dead with the brain sending
                # it and nothing on this side listening.
                await self.keep_routine(routine)
            if data.get("state") == "planned":
                # A first run through run.bat is a dry run, and a dry run ends
                # planned: it delivered a plan and was never allowed to act. Said
                # here, in the client, because the console of a .bat window is not
                # where a person looks. Not a mode that changes by itself: a screen
                # agent that starts acting without being asked is the surprise that
                # costs trust the first time it clicks the wrong thing.
                print(
                    "this was a dry run: it planned and did not act. "
                    "Say the same thing in drive mode to run it: drishti-client --mode drive",
                    flush=True,
                )
        elif kind == "computer.plan":
            self.report.plans.append(dict(data))
        elif kind == "computer.label.updated":
            if data.get("label") in ("Listening", "Paused", "Stopped", "Revoked"):
                self._approved_ask = None
            if self._ask_task is not None and data.get("label") in ("Paused", "Stopped", "Working", "Revoked"):
                await self._dismiss_ask()
            self.report.plans.append({"label": data.get("label", "")})
        elif kind == "error":
            self.report.errors.append(dict(data))

    async def _carry(self, cmd: dict[str, Any]) -> None:
        """Carry out one line and acknowledge it, whatever happens."""
        started = time.time()
        self._cmds += 1
        from .dispatch import Outcome

        approved = self._approved_ask
        reason = ""
        # This field is local state only; the wire cannot supply it to Dispatcher.
        cmd = {k: v for k, v in cmd.items() if k not in {"confirmed_target", "expected_text_focus"}}
        if self._kill.stopped:
            # Every refusal here is one a person reads, so each carries the next thing
            # they can do: start again, answer what is on screen, or answer the right
            # confirmation. A bare "Esc pressed twice" left them with a line that did
            # not run and no way to tell whether saying it again would work.
            reason = "stopped: Esc was pressed twice, so this line did not run"
        elif self._ask_task is not None:
            reason = "confirmation_pending: a confirmation is on screen and unanswered, so this line did not run"
        elif approved is not None:
            self._approved_ask = None
            if approved["cmd_id"] != cmd.get("cmd_id") or approved["line"] != cmd.get("line"):
                reason = "confirmation_mismatch: the confirmation you answered was for a different line, so this one did not run"
            elif "binding" in approved:
                cmd["confirmed_target"] = approved["binding"]
        elif "native_focus_id" in cmd:
            reported = (self._focus_report or {}).get("native_focus_id")
            if self._focus_binding is None or reported is None or cmd["native_focus_id"] != reported:
                reason = "stale_target: the focused text field changed before typing"
            else:
                cmd["expected_text_focus"] = self._focus_binding
        outcome = Outcome(False, error=reason) if reason else await self.dispatcher.run(cmd)
        entry = {
            "line": str(cmd.get("line", "")),
            "ok": outcome.ok,
            "did": outcome.did,
            "via": outcome.via,
            "error": outcome.error,
        }
        self.report.commands.append(entry)
        aimed = _click_point(str(entry["line"]))
        if aimed is not None:
            from .win_input import pointer

            self.report.clicks.append({"aimed": aimed, "landed": pointer(), "ok": outcome.ok})
        result: dict[str, Any] = {
            "cmd_id": cmd.get("cmd_id", str(self._cmds)),
            "ok": outcome.ok,
            "at": time.time(),
            # When this client began to carry the line out, on the same wall clock the
            # brain stamps a spoken turn with. The brain's own clock stops here.
            "started": started,
            "observed": outcome.observed,
        }
        if not outcome.ok and outcome.error:
            result["error"] = outcome.error
        if outcome.ok and self.report_windows_focus:
            verb = str(entry["line"]).partition(" ")[0]
            if verb in {"open", "press", "click", "double", "type", "focus"}:
                self._focus_after_cmd = str(result["cmd_id"])
                # The very next line may type. Send the result of the focus read
                # before acknowledging the line that moved it.
                await self.state(force=True)
        await self.send("computer.command.results", {"results": [result]})


def run_client(**kwargs: Any) -> ClientReport:
    """The client as a program: one event loop, one session, one report."""
    return asyncio.run(Client(**kwargs).run())
