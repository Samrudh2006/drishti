"""The always-on live session: one realtime model hears the user and watches
the screen; its function calls become Drishti line commands.

    mic PCM ──────────────┐
    screen frames (≤fps) ─┼─> LiveBackend (Gemini Live / OpenAI Realtime / Qwen)
                          │         │ tool calls          │ transcripts, audio
                          │         v                     v
                          │   act / find / check / say / task   -> client bubble, speaker
                          │     │      │      │            └─ delegate -> planner loop
                          │     │      │      └─ Decider (Decisions API)
                          │     │      └─ Resolver: AX tree -> grounding model
                          │     └─ Session.live_act -> safety gate -> computer.commands
"""

from __future__ import annotations

import array
import asyncio
import json
import math
import re
import sys
import time
from dataclasses import dataclass, field
from io import BytesIO
from typing import Any

from PIL import Image, ImageChops

from drishti import draw
from drishti.engine.commands import POINTER, VERB_ALIASES, Command, Rejected, parse_line
from drishti.decide.base import Question
from drishti.voice.turns import BargeIn
from drishti.engine.types import Frame, ToolSpec
from .base import LiveBackend, LiveEvent, Usage
from .resolve import Found, Resolver

# How much of a chunk of audio is measured for voice, and how thinly it is sampled.
VOICE_SCAN_BYTES = 4800  # the first 100 ms of PCM16LE
VOICE_SAMPLE_STRIDE = 4

# How wide the gray copy a frame comparison runs on is.
BOX_WIDTH = 160

# How many chunks of the client's audio can wait for the backend before new ones are
# dropped, and the slowest frame rate a backend is taken to have (one frame per 20 s).
AUDIO_QUEUE = 500
MIN_FPS = 0.05

LIVE_PROMPT = f"""You are Drishti, a voice and screen assistant on the user's {"Windows PC" if sys.platform == "win32" else "Mac"}. You hear the user live and see their screen as a video (about one frame per second; the newest frame is the current screen).

Act with tools as soon as the request is clear, even mid-sentence; harmless steps need no permission. Keep spoken replies to a few words and never read out coordinates.

Tools:
- act(lines): run Drishti command lines in order, one per item:
    click @"target"    double @"target"    move @"target"    scroll @"target" 0 5
    type "text"        press enter         press {"ctrl" if sys.platform == "win32" else "cmd"}+a       wait 300
  @"target" is a short description of a visible element ("search field", "Search button", "second result"); Drishti locates it. A ref from find (@t1) also works. Never write pixel coordinates.
  To fill a field: click @"the field", then type "text", then press enter if it should submit.
- find(target): check whether an element exists and where; returns a ref like t1.
- check(question): yes/no question about the current screen, answered by a fast verifier. Use it to confirm an outcome instead of guessing.
- say(text): show a short message on screen (for things the user must read).
- draw(lines): draw on the user's screen to show where, never acting, one line per item:
    circle @"target" 30    step 1 @"target" "Type here"    label @"target" "This one"    arrow 40 40 @"target"
    answer "a written answer with details"    clear
  @"target" becomes the target's centre. Drawings fade after a few seconds; Esc clears them.
- task(op, text): op "delegate" hands long or multi-app jobs to the planner (it works while you keep talking; you get a note when it ends), "add" notes a task for later, "status" lists tasks, "stop" stops the delegated job.

If a tool fails, fix it or tell the user in a few words. If the user corrects you, follow the correction. Spelled letters ("J E V") mean that exact word."""

TOOLS = [
    ToolSpec(
        "act",
        'Run Drishti command lines in order (click @"target", type "text", press KEY, scroll, wait). Use @"description" or a find ref instead of coordinates.',
        {
            "type": "object",
            "properties": {
                "lines": {"type": "array", "items": {"type": "string"}, "description": "One command per item."}
            },
            "required": ["lines"],
        },
    ),
    ToolSpec(
        "find",
        "Locate a visible UI element by description. Returns a ref (t1, t2...) for act, or found=false.",
        {"type": "object", "properties": {"target": {"type": "string"}}, "required": ["target"]},
    ),
    ToolSpec(
        "check",
        "Ask a fast verifier a yes/no question about the current screen, e.g. 'Does the result list show Jev?'.",
        {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]},
    ),
    ToolSpec(
        "say",
        "Show a short message to the user on screen.",
        {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    ),
    ToolSpec(
        "draw",
        'Draw on the user\'s screen to show where (circle, arrow, step badge, label, answer card, clear). Never acts. Use @"description" for a place.',
        {
            "type": "object",
            "properties": {
                "lines": {"type": "array", "items": {"type": "string"}, "description": "One draw line per item."}
            },
            "required": ["lines"],
        },
    ),
    ToolSpec(
        "task",
        "Task list and delegation. op: delegate (planner runs a long job in the background), add, status, stop.",
        {
            "type": "object",
            "properties": {
                "op": {"type": "string", "enum": ["delegate", "add", "status", "stop"]},
                "text": {"type": "string"},
            },
            "required": ["op"],
        },
    ),
]

_VERB = re.compile(r"^\s*(?:[-*•>]+\s*|\d+[.)]\s+|`+)?([A-Za-z_]+)\b")
REF = re.compile(r'(?:(?<=^)|(?<=[\s(,]))@(?:"([^"]+)"|\'([^\']+)\'|(t\d+)\b)')
# Lines whose @"target" / @tN become coordinates: pointer actions, and
# Guide's `point` (it shows a place, never acts), whose target is only the
# word right after it: `point "instruction"` is text and stays verbatim.
REF_VERBS = POINTER | {"point"}
RAW_TOLERANCE_PX = 16

# The tools that change the screen. A barge-in stops these; `find`, `check` and
# `say` only look or speak, so speech over them is not a reason to stop anything.
ACTING_TOOLS = frozenset({"act", "draw"})
# What the person is told when their own voice stopped an action. Short, because it
# lands on screen while they are still talking, and it names the way back.
BARGE_STOPPED = "Stopped. Say go ahead if you still want it."

# What counts as the person answering the stop's question, and what counts as them
# refusing it. Whole words, in the English and Telugu-English the user actually
# speaks; a sentence with a refusal in it is a refusal even if it also has a yes
# ("no, not that one").
GO_AHEAD_WORDS = frozenset(
    {
        "yes",
        "yeah",
        "yep",
        "ok",
        "okay",
        "sure",
        "continue",
        "proceed",
        "sare",
        "sarey",
        "chey",
        "cheyyi",
        "cheyandi",
        "avunu",
        "haan",
    }
)
GO_AHEAD_PHRASES = ("go ahead", "go on", "do it")
REFUSAL_WORDS = frozenset(
    {"no", "not", "dont", "don't", "stop", "cancel", "wait", "vaddu", "vadhu", "kadu", "ledu", "hurry"}
)


def go_ahead(text: str) -> bool:
    """Whether a transcript is the person letting a stopped action resume.

    Deliberately narrow: a word that refuses wins over a word that allows, and a
    sentence with neither is a new instruction rather than permission - the hold is
    about the stopped work, not about acting at all.
    """
    words = re.findall(r"[a-z']+", text.lower())
    if not words:
        return False
    if any(word in REFUSAL_WORDS for word in words):
        return False
    joined = " ".join(words)
    return any(word in GO_AHEAD_WORDS for word in words) or any(phrase in joined for phrase in GO_AHEAD_PHRASES)


@dataclass
class LiveMetrics:
    started_t: float = 0.0
    frames_sent: int = 0
    frames_skipped: int = 0
    crops_sent: int = 0
    audio_s: float = 0.0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    decisions: int = 0
    decision_tokens: int = 0
    interrupts: int = 0
    # Actions a person's own speech stopped, and the refusals that followed. This is
    # the record the run is judged by: a stop nobody wrote down is a stop that did
    # not happen.
    barge_stops: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    speech_events: list[tuple[float, bool]] = field(default_factory=list)
    # Chunks of our own voice that never reached the provider, because the gate
    # said they were ours. A stop that did not happen is worth counting too.
    echo_dropped: int = 0


def voiced(pcm: bytes, threshold: float = 0.01) -> bool:
    """Whether a chunk of PCM16LE carries a voice, by its energy.

    Cheap on purpose: the first 100 ms are plenty to tell speech from a quiet room,
    and every fourth sample is enough to measure it. Full scale is 32768.
    """
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2][:VOICE_SCAN_BYTES])
    if not samples:
        return False
    every_fourth = samples[::VOICE_SAMPLE_STRIDE]
    return math.sqrt(sum(value * value for value in every_fourth) / len(every_fourth)) / 32768 > threshold


def _to_16k(pcm: bytes) -> bytes:
    """24 kHz PCM16LE to 16 kHz, by linear interpolation.

    The gate only needs the shape of the waveform to line it up against what we
    played; this is not an audio path anybody listens to, so the cheap resampler
    is the right one.
    """
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    if not samples:
        return b""
    out = array.array("h")
    step = 1.5
    position = 0.0
    last = len(samples) - 1
    while position < last:
        i = int(position)
        frac = position - i
        value = samples[i] * (1.0 - frac) + samples[i + 1] * frac
        out.append(int(value))
        position += step
    return out.tobytes()


def diff_box(
    prev: Image.Image | None, cur: Image.Image, threshold: int = 24
) -> tuple[float, tuple[int, int, int, int] | None]:
    """How much of `cur` changed, and where, against `prev`.

    The comparison runs on a narrow gray copy (`BOX_WIDTH` wide), because the answer
    is a box for a person to see and a fraction for a decision, not a pixel diff. A
    first frame, or a frame of a different size, is all change.
    """
    if prev is None or prev.size != cur.size:
        return 1.0, (0, 0, cur.width, cur.height)
    width = BOX_WIDTH
    height = max(1, round(cur.height * width / cur.width))
    before = prev.convert("L").resize((width, height))
    after = cur.convert("L").resize((width, height))
    moved = ImageChops.difference(before, after).point(lambda level: 255 if level > threshold else 0)
    box = moved.getbbox()
    if box is None:
        return 0.0, None
    scale_x, scale_y = cur.width / width, cur.height / height
    # Back to the pixels of `cur`, and one pixel wider than the box itself, so a
    # single changed pixel is still a rectangle a person can see.
    full = (int(box[0] * scale_x), int(box[1] * scale_y), int(box[2] * scale_x) + 1, int(box[3] * scale_y) + 1)
    fraction = (box[2] - box[0]) * (box[3] - box[1]) / (width * height)
    return fraction, full


# The outcome words that mean a line did not run. They also appear inside text the
# user asked to type, so only the brain's own outcome is ever inspected, never the
# command.
_ACT_FAIL = ("denied", "error", "skipped", "busy", "refused")
# The outcomes that mean it did, and the pointer outcomes that mean it did not.
_ACT_OK = "ok"
_ACT_POINTER = "pointer "
_POINTER_DONE = frozenset({"done", "pressed"})
# A result that never came back at all.
_NO_RESULT = "no result"


def _escaped(text: str, i: int) -> bool:
    """Whether the character at `text[i]` is escaped: an odd run of backslashes
    before it.

    `quote()` writes a name that ends in a backslash as two backslashes and then the
    closing quote, which is not escaped, so counting the run is the only way to tell.
    """
    run = 0
    while i - run - 1 >= 0 and text[i - run - 1] == "\\":
        run += 1
    return run % 2 == 1


def _trailing_group(text: str) -> str | None:
    """The text inside the last balanced parenthesis group at the end of `text`.

    Parentheses inside double-quoted text - an element name, typed text - do not
    count, and an inner quote is backslash-escaped, so the quote test comes first.
    """
    if not text.endswith(")"):
        return None
    depth = 0
    quoted = False
    for i in range(len(text) - 1, -1, -1):
        char = text[i]
        if char == '"' and not _escaped(text, i):
            quoted = not quoted
        elif quoted:
            continue
        elif char == ")":
            depth += 1
        elif char == "(":
            depth -= 1
            if depth == 0:
                return text[i + 1 : -1]
    return None


def _is_outcome(outcome: str) -> bool:
    """Whether a trailing group is one the brain wrote, rather than text a person
    asked to type that happens to end in brackets."""
    return outcome.startswith((*_ACT_FAIL, _ACT_OK, _ACT_POINTER))


def _pointer_outcome(outcome: str) -> str:
    """The word after `pointer `, without the comma a reason may follow it with."""
    words = outcome.split()
    return words[1].rstrip(",") if len(words) > 1 else ""


def act_failed(status: str) -> bool:
    """True when one `act` result says that line did not run.

    A result is either a bare outcome (`busy: ...`, `denied: ...`) or the command
    plus the outcome the brain appends (`type "busy" (ok)`, `click 1 2 (denied: risk
    1.00 (not confirmed))`). Anything unreadable fails closed: a batch that cannot
    tell whether a step ran must not carry on as if it had.
    """
    text = (status or "").strip()
    if not text or text == _NO_RESULT:
        return True
    outcome = _trailing_group(text)
    if outcome is None or not _is_outcome(outcome):
        # No outcome group the brain wrote, or one that cannot be read: the only
        # thing left to trust is the literal "(ok)" ending, which a quoted element
        # name such as button "Send (ok)" can also produce - so it is checked last.
        return not text.endswith("(ok)")
    if outcome.startswith(_ACT_OK):
        return False
    if outcome.startswith(_ACT_POINTER):
        return _pointer_outcome(outcome) not in _POINTER_DONE
    return True


class LiveAgent:
    def __init__(
        self,
        session: Any,
        backend: LiveBackend,
        resolver: Resolver,
        decider: Any,
        *,
        crop_below: float = 0.3,
        keepalive_s: float = 60.0,
        idle_gap_s: float = 3.0,
        busy_hold_s: float = 4.0,
        speak: bool = False,
        voice: Any = None,
    ):
        self.s = session
        self.backend = backend
        self.resolver = resolver
        self.decider = decider
        # The gate that answers "is this a person?" (voice/echo.py). None means
        # nobody is answering, and the energy rule stands - which is the behaviour
        # every existing caller keeps.
        self.voice = voice
        # Barge-in, decided by a state machine with its own tests (voice/turns.py).
        # A cough is not an instruction, and the sentence it interrupted is not
        # restarted: the protocol has no stop or flush message and the client has no
        # speech of its own, so "resume" here means the turn carries on, never that
        # the words are spoken again.
        self.turns = BargeIn(cancel=self._stop_speech, resume=self._speech_may_carry_on)
        self._speech_stopped = False
        # A change smaller than this share of the frame is sent as a crop, for a
        # backend that bills every image separately.
        self.crop_below = crop_below
        self.keepalive_s = keepalive_s
        # Frame pacing: the backend's own maximum rate while the user speaks or the
        # agent acts, one frame per `idle_gap_s` while neither is happening.
        self.idle_gap_s = idle_gap_s
        self.busy_hold_s = busy_hold_s
        # Spoken replies are opt-in: the model's voice reaches the client only when it
        # asked for it (live.start speak: true). Transcripts always do.
        self.speak = speak
        # Two marks that make a frame urgent: the user's voice, and a tool call.
        self.last_voice_t = -1e9
        self.last_tool_t = -1e9
        self.trace: list[dict[str, Any]] = []
        self.metrics = LiveMetrics()
        self.refs: dict[str, Found] = {}
        self.tasks: set[asyncio.Task[Any]] = set()
        self._tool_tasks: dict[str, asyncio.Task[Any]] = {}
        self._cancelled_calls: set[str] = set()
        # Which tool each call is, so a stop can tell an action from a lookup.
        self._call_names: dict[str, str] = {}
        self._call_args: dict[str, dict[str, Any]] = {}
        # The calls this agent stopped because the person spoke, as opposed to the
        # ones the provider cancelled. The first kind is answered, the second is not.
        self._barge_cancelled: set[str] = set()
        # Set when speech stopped an action; an acting call is refused until the
        # person says something new, which is the go-ahead.
        self.barge_hold = False
        self.barge_at: float | None = None
        # The lines of the batch the speech stopped. An identical call while the
        # hold stands is that work trying to resume; a different one is a new
        # instruction, which the person's new words already carry.
        self.barge_stopped_lines: tuple[str, ...] = ()
        self.loops: list[asyncio.Task[Any]] = []
        self.audio_q: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=AUDIO_QUEUE)
        self.act_lock = asyncio.Lock()
        self.last_act_t: float | None = None
        self.agent_text = ""
        self.user_text = ""
        self.closed = False
        # Which handler reads which event kind; see _on_event.
        self._event_handlers = {
            "tool_call": self._on_tool_call,
            "tool_cancel": self._on_tool_cancel,
            "transcript_in": self._on_transcript_in,
            "transcript_out": self._on_transcript_out,
            "audio_out": self._on_audio_out,
            "activity": self._on_activity,
            "interrupted": self._on_interrupted,
            "turn_complete": self._on_turn_complete,
            "usage": self._on_usage,
            "error": self._on_error,
        }
        # Which handler answers which tool name; see _tool.
        self._tools = {
            "act": self.tool_act,
            "find": self.tool_find,
            "check": self.tool_check,
            "say": self.tool_say,
            "task": self.tool_task,
            "draw": self.tool_draw,
        }

    # ---------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        await self.backend.connect(LIVE_PROMPT, TOOLS)
        self.metrics.started_t = self.s.clock.now()
        self.loops = [
            asyncio.create_task(self._events()),
            asyncio.create_task(self._frames()),
            asyncio.create_task(self._audio()),
        ]

    async def close(self) -> None:
        self.closed = True
        # The tools are waited for, not only cancelled. `cancel_tools` hands them back
        # "so a caller can wait until they have let go", and this caller never did: a tool
        # mid-write outlived the close, so the session said stopped while work was still
        # going. A cancelled coroutine has only been *asked* to stop; it is done when its
        # finally blocks have run, which is exactly when a half-written file is finished
        # or abandoned.
        cancelled = self.cancel_tools()
        # A provider disconnect initiates shutdown from the event loop task itself.
        others = [t for t in self.loops if t is not asyncio.current_task()]
        for t in others:
            t.cancel()
        await asyncio.gather(*cancelled, *others, return_exceptions=True)
        await self.backend.close()

    def cancel_tools(self) -> list[asyncio.Task[Any]]:
        """Cancel the running tool calls and return them, so a caller can wait until
        they have let go of the session.

        The calling task is left alone: `task stop` is itself a tool, and it has to
        finish Session.stop and send its reply."""
        caller = asyncio.current_task()
        cancelled = [task for task in list(self.tasks) if task is not caller and not task.done()]
        for task in cancelled:
            task.cancel()
        return cancelled

    def _is_our_own_voice(self, pcm: bytes) -> bool:
        """Does the gate say the microphone is hearing us, not a person?

        The microphone arrives at 24 kHz and the gate works at 16 kHz, so the
        chunk is resampled first. Anything the gate is not sure about - silence,
        a person, no verdict - is left alone: the safe failure here is a stop
        that should not have happened, and it is the one being fixed.
        """
        try:
            # The gate answers in words, and the annotation is the contract:
            # self.voice is typed Any on this class, so without it mypy cannot see
            # what heard() returns and this function's bool is unproven.
            verdict: str = self.voice.heard(_to_16k(pcm), now=self.s.clock.now())
        except Exception:
            # A gate that breaks must not silence the microphone.
            return False
        return verdict == "self"

    def feed_audio(self, pcm: bytes) -> None:
        """Client mic PCM16 24 kHz. Never blocks the receive loop: a full queue drops
        the chunk rather than waiting for the sender."""
        try:
            self.audio_q.put_nowait(pcm)
        except asyncio.QueueFull:
            pass

    # ------------------------------------------------------------------- pumps
    async def _audio(self) -> None:
        while True:
            pcm = await self.audio_q.get()
            if pcm is None:
                return
            self.metrics.audio_s += len(pcm) / 2 / 24000
            if self.voice is not None and self._is_our_own_voice(pcm):
                # Our own speech coming back through the microphone is not the
                # user talking. The provider's voice detector would call it one,
                # and the provider's detector is what stops an action, so the
                # chunk is replaced by silence of the same length: the stream's
                # clock keeps running and nothing in the room is mistaken for a
                # person.
                self.metrics.echo_dropped += 1
                await self.backend.send_audio(b"\x00" * len(pcm), 24000)
                continue
            if voiced(pcm):
                self.last_voice_t = self.s.clock.now()
            await self.backend.send_audio(pcm, 24000)

    def frame_gap(self) -> float:
        """Seconds between frames right now (see __init__): the backend's own rate
        while the user speaks, a tool runs or a tool call is still going, and no faster
        than one frame per `idle_gap_s` when none of that is true."""
        now = self.s.clock.now()
        speaking = now - self.last_voice_t < 1.0
        working = now - self.last_tool_t < self.busy_hold_s or bool(self.tasks)
        fastest = 1.0 / max(MIN_FPS, self.backend.max_fps)
        if speaking or working:
            return fastest
        return max(fastest, self.idle_gap_s)

    async def _frames(self) -> None:
        """Change-gated frames at <= the backend's fps (paced by activity);
        crops of small changes for backends that bill each image separately."""
        ring = self.s.ring
        last_seq, last_sent, prev = 0, -1e9, None
        while True:
            f = await ring.wait_for(lambda f, after=last_seq: f.seq > after, timeout=5)
            if f is None:
                f = ring.newest()
                idle = getattr(self.backend, "idle_s", 0.0)
                if f is not None and prev is not None and idle > self.keepalive_s:
                    await self.backend.send_frame(f)  # keeps the 120 s idle timer away
                continue
            # Wait out the gap, but wake early when the user starts talking.
            while (wait := self.frame_gap() - (time.monotonic() - last_sent)) > 0:
                await asyncio.sleep(min(wait, 0.1))
            f = ring.newest()
            last_seq = f.seq
            try:
                with Image.open(BytesIO(f.jpeg)) as im:
                    img = im.convert("RGB")
            except Exception:
                continue
            frac, box = diff_box(prev, img)
            if box is None:
                self.metrics.frames_skipped += 1
                continue
            send, note = f, ""
            if self.backend.prefers_crops and prev is not None and frac < self.crop_below:
                send, note = self._crop(f, img, box)
                self.metrics.crops_sent += 1
            if await self.backend.send_frame(send, note):
                self.metrics.frames_sent += 1
                last_sent = time.monotonic()
                prev = img

    def _crop(self, f: Frame, img: Image.Image, box: Any) -> tuple[Frame, str]:
        x0, y0, x1, y1 = box
        pad = 24
        x0, y0 = max(0, x0 - pad), max(0, y0 - pad)
        x1, y1 = min(img.width, x1 + pad), min(img.height, y1 + pad)
        buf = BytesIO()
        img.crop((x0, y0, x1, y1)).save(buf, "JPEG", quality=75)
        note = f"Screen update: only the region x={x0} y={y0} w={x1 - x0} h={y1 - y0} of the {img.width}x{img.height} screen changed; this image is that region."
        return Frame(
            buf.getvalue(), x1 - x0, y1 - y0, f.t, seq=f.seq, meta=dict(f.meta, crop=[x0, y0, x1 - x0, y1 - y0])
        ), note

    async def _events(self) -> None:
        async for ev in self.backend.events():
            try:
                await self._on_event(ev)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.metrics.errors.append(f"{type(exc).__name__}: {exc}"[:200])
            if ev.kind == "closed":
                if self.s.live is self:
                    await self.s.live_stop(disconnected=True)
                return

    async def _on_event(self, ev: LiveEvent) -> None:
        """One event from the backend, handed to the handler for its kind. A kind
        nothing handles here - `closed`, which the pump reads itself - is ignored."""
        handler = self._event_handlers.get(ev.kind)
        if handler is not None:
            await handler(ev)

    async def _on_tool_call(self, ev: LiveEvent) -> None:
        task = asyncio.create_task(self._tool(ev))
        self.tasks.add(task)
        if ev.call_id:
            self._tool_tasks[ev.call_id] = task
            self._call_names[ev.call_id] = ev.name
            self._call_args[ev.call_id] = ev.args
        # A named callback, not a lambda: mypy cannot infer the lambda's type here, and
        # the gate runs strict, so the annotation is the fix rather than an ignore.
        call_id = ev.call_id

        def _finished(done: asyncio.Task[Any]) -> None:
            self._tool_done(done, call_id)

        task.add_done_callback(_finished)

    def _tool_done(self, task: asyncio.Task[Any], call_id: str | None) -> None:
        """A tool call has finished: forget it, and forget that it was cancelled."""
        self.tasks.discard(task)
        if not call_id:
            return
        self._cancelled_calls.discard(call_id)
        self._barge_cancelled.discard(call_id)
        self._call_names.pop(call_id, None)
        self._call_args.pop(call_id, None)
        if self._tool_tasks.get(call_id) is task:
            self._tool_tasks.pop(call_id, None)

    async def _on_tool_cancel(self, ev: LiveEvent) -> None:
        for call_id in ev.args.get("ids") or ():
            key = str(call_id)
            task = self._tool_tasks.get(key)
            if task is not None and not task.done():
                self._cancelled_calls.add(key)
                task.cancel()

    async def _on_transcript_in(self, ev: LiveEvent) -> None:
        self.user_text = self.user_text + ev.text if not ev.final else ev.text
        self.trace.append({"t": round(self.s.clock.now(), 3), "user": self.user_text[-200:]})
        if ev.final:
            verdict = self.turns.user_stops_speaking(ev.text, at_ms=self._now_ms())
            if verdict == "resume":
                # Noise, or too short to be an instruction. Nothing is planned from
                # it and nothing is restarted; the hold the stop put in place stays,
                # because the person has not answered it.
                self.trace.append({"t": round(self.s.clock.now(), 3), "barge": "no instruction"})
            elif verdict == "act" and self.barge_hold and go_ahead(ev.text):
                # The person answered the question the stop put to them. Those words
                # are the confirmation an action needs before it may run again.
                self.barge_hold = False
                self.barge_stopped_lines = ()
                self.trace.append({"t": round(self.s.clock.now(), 3), "barge_hold": "released by the person"})
        await self.s.emit("live.transcript", role="user", text=self.user_text[-400:], final=ev.final)

    async def _on_transcript_out(self, ev: LiveEvent) -> None:
        self.agent_text += ev.text
        await self.s.emit("live.transcript", role="agent", text=self.agent_text[-400:], final=False)

    async def _on_audio_out(self, ev: LiveEvent) -> None:
        if not self.speak or self._speech_stopped:
            # Stopped: nothing more is played, and the gate is not fed either -
            # feeding it audio the room never hears would make it compare the
            # microphone against a voice nobody heard.
            return
        if not self.turns.turn.speaking():
            self.turns.assistant_starts_speaking(at_ms=self._now_ms(), text=self.agent_text)
            # A reply begins: the client may speak again, whatever stopped the last one.
            await self.s.emit_media(5, b"")
        # This is what the room is about to hear, so it is what the gate
        # compares the microphone against. Fed before the emit, because the
        # echo can start arriving before this coroutine resumes.
        if self.voice is not None:
            self.voice.played(ev.audio, now=self.s.clock.now())
        await self.s.emit_media(3, ev.audio)

    def _now_ms(self) -> int:
        return int(self.s.clock.now() * 1000)

    def _stop_speech(self) -> None:
        """Stop the voice in flight: nothing more is forwarded to the client."""
        self._speech_stopped = True
        # And the client is told, because it holds the audio that has not been heard
        # yet. Without this the brain went quiet while the client kept playing what
        # it had already been given, which is a reply that cannot be talked over.
        try:
            asyncio.get_running_loop().create_task(self.s.emit_media(4, b""))
        except RuntimeError:
            pass  # no loop: nothing is playing either
        cancel = getattr(self.backend, "cancel", None)
        if not callable(cancel):
            return
        try:
            result = cancel()
        except Exception:
            return
        if asyncio.iscoroutine(result):
            try:
                asyncio.get_running_loop().create_task(result)
            except RuntimeError:
                result.close()

    def _speech_may_carry_on(self, text: str = "") -> None:
        """A false interruption: the voice may play again.

        The text is what the assistant had been saying when it was cut in on. It is
        not re-spoken - there is no way to - so it is only recorded here.
        """
        self._speech_stopped = False
        self.trace.append(
            {"t": round(self.s.clock.now(), 3), "barge": "resumed, nothing restarted", "words": text[-120:]}
        )

    async def _on_activity(self, ev: LiveEvent) -> None:
        self.metrics.speech_events.append((self.s.clock.now(), ev.active))
        self.trace.append({"t": round(self.s.clock.now(), 3), "vad": "start" if ev.active else "end"})
        if ev.active:
            self.user_text = ""
            await self._stop_for_speech()
            if self.turns.user_starts_speaking(at_ms=self._now_ms()):
                self.turns.cancel_speech()
        await self.s.emit("live.activity", who="user", active=ev.active)

    async def _stop_for_speech(self) -> None:
        """Speech starting is a stop, and it is ours to carry out.

        The provider's toolCallCancellation cannot be the mechanism: measured on
        gemini-4-live, a barge-in produced one in 1 of 6 sessions, and in the other
        five the action would have run on. So every acting call still in flight is
        cancelled here, the stop is recorded, and the person is told; the next
        acting call is refused until they have said something new.

        A call that has already reached the client cannot be recalled - the first
        command of a batch is dispatched about 2 ms after the call arrives - so the
        stop lands on the rest of the batch and on everything after it.
        """
        running = [
            call_id
            for call_id, task in self._tool_tasks.items()
            if not task.done() and self._call_names.get(call_id) in ACTING_TOOLS
        ]
        if not running:
            return
        at = self.s.clock.now()
        for call_id in running:
            self._barge_cancelled.add(call_id)
            self._tool_tasks[call_id].cancel()
        self.barge_hold = True
        self.barge_at = at
        self.barge_stopped_lines = tuple(str(line) for line in (self._call_args.get(running[0], {}).get("lines") or ()))
        for call_id in running:
            self.metrics.barge_stops.append(
                {"t": at, "call": call_id, "tool": self._call_names.get(call_id, ""), "why": "speech"}
            )
        self.trace.append({"t": round(at, 3), "barge": [self._call_names.get(c, "") for c in running]})
        await self.s.emit("say", text=BARGE_STOPPED)

    async def _on_interrupted(self, ev: LiveEvent) -> None:
        # Discard the partial reply before either turn_complete or the next reply arrives.
        self.agent_text = ""
        self.metrics.interrupts += 1
        await self.s.emit("live.activity", who="agent", active=False, interrupted=True)

    async def _on_turn_complete(self, ev: LiveEvent) -> None:
        if self.agent_text.strip():
            self.trace.append({"t": round(self.s.clock.now(), 3), "agent": self.agent_text[-200:]})
            await self.s.emit("live.transcript", role="agent", text=self.agent_text[-400:], final=True)
        self.agent_text = ""

    async def _on_usage(self, ev: LiveEvent) -> None:
        if ev.usage:
            self.metrics.usage.add(ev.usage)

    async def _on_error(self, ev: LiveEvent) -> None:
        self.metrics.errors.append(ev.text[:200])

    # ------------------------------------------------------------------- tools
    async def _tool(self, ev: LiveEvent) -> None:
        """Run one tool call the brain asked for, record what it cost, and reply with
        whatever the handler answered."""
        started = self.s.clock.now()
        self.last_tool_t = started
        if ev.name in ACTING_TOOLS and self.barge_hold:
            if self._is_resume(ev):
                result = await self._refuse_held(ev)
            else:
                # A different action is a new instruction, and the person's new
                # words carry it; the hold was for the work they stopped.
                self.barge_hold = False
                self.barge_stopped_lines = ()
                result = await self._call_tool(ev)
        else:
            result = await self._call_tool(ev)
        finished = self.s.clock.now()
        self.last_tool_t = finished
        self.metrics.tool_calls.append(
            {"t": started, "done_t": finished, "name": ev.name, "args": ev.args, "ok": bool(result.get("ok", True))}
        )
        self.trace.append(
            {
                "t": round(started, 3),
                "ms": round((finished - started) * 1000),
                "tool": ev.name,
                "args": ev.args,
                "result": result,
            }
        )
        await self._reply(ev, result)

    def _is_resume(self, ev: LiveEvent) -> bool:
        """Whether this acting call is the work the speech stopped, trying to run again."""
        lines = tuple(str(line) for line in (ev.args.get("lines") or ()))
        if not lines or not self.barge_stopped_lines:
            return True  # nothing to compare: it is the stopped work until proven otherwise
        return lines == self.barge_stopped_lines

    async def _refuse_held(self, ev: LiveEvent) -> dict[str, Any]:
        """Refuse an action that would resume work the person's speech stopped.

        The refusal is what the brain reads, so it says what happened and what the
        way back is; it is recorded here, where it happens, rather than inferred
        later from a missing result.
        """
        at = self.s.clock.now()
        self.metrics.barge_stops.append(
            {"t": at, "call": ev.call_id, "tool": ev.name, "why": "held", "args": ev.args}
        )
        self.trace.append({"t": round(at, 3), "held": ev.name, "args": ev.args})
        return {
            "ok": False,
            "error": "held: you started speaking while I was acting, so nothing ran. "
            "Wait for their go-ahead, then call act again.",
        }

    async def _call_tool(self, ev: LiveEvent) -> dict[str, Any]:
        """The handler's answer, or the failure that stands in for it.

        A cancel the user asked for is passed on untouched; one they did not ask for is
        answered first, so the brain hears that the line was stopped rather than losing
        the call. Bad arguments and any other error become a refusal it can read."""
        handler = self._tools.get(ev.name)
        if handler is None:
            return {"ok": False, "error": f"unknown tool {ev.name}"}
        try:
            return await handler(**ev.args)
        except asyncio.CancelledError:
            if ev.call_id in self._cancelled_calls:
                self._cancelled_calls.discard(ev.call_id)
                raise
            if ev.call_id in self._barge_cancelled:
                # Ours, not the provider's: the brain is owed an answer, so it hears
                # that the line was stopped rather than losing the call.
                self._barge_cancelled.discard(ev.call_id)
                await self._reply(ev, {"ok": False, "error": "stopped: the user started speaking"})
                raise
            await self._reply(ev, {"ok": False, "error": "stopped by the user"})
            raise
        except TypeError as exc:
            return {"ok": False, "error": f"bad arguments: {exc}"[:200]}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}

    async def _reply(self, ev: LiveEvent, result: dict[str, Any]) -> None:
        """Hand the answer back to the backend; a backend that refuses to take it is
        recorded rather than raised, because the turn has to go on."""
        try:
            await self.backend.send_tool_result(ev.call_id, ev.name, result)
        except Exception as exc:
            self.metrics.errors.append(f"tool reply: {exc}"[:200])

    def _ref(self, found: Found) -> str:
        """Keep `found` under the next free ref name (t1, t2, ...) and return that name."""
        key = f"t{len(self.refs) + 1}"
        self.refs[key] = found
        return key

    async def tool_find(self, target: str = "") -> dict[str, Any]:
        """Look for an element and, when it is there, circle it and hand back a ref."""
        found = await self.resolver.find(target, wait_s=0.6)
        if found is None:
            return {"ok": True, "found": False, "target": target}
        await self.s.emit(
            "ink.draw",
            shape="circle",
            params={"x": found.x - 14, "y": found.y - 14, "w": 28, "h": 28},
            color="#4285ff",
            ttl_ms=900,
        )
        return {"ok": True, "found": True, "ref": self._ref(found), "label": found.label, "via": found.via}


    async def _resolve_targets(self, line: str, verb: str, target_at: int) -> tuple[str | None, str | None]:
        """`line` with every @-target replaced by the element's coordinates."""
        parts: list[str] = []
        position = 0
        for match in REF.finditer(line):
            if verb == "point" and match.start() != target_at:
                continue
            parts.append(line[position : match.start()])
            description = match.group(1) or match.group(2)
            found = self.refs.get(match.group(3)) if not description else await self.resolver.find(description)
            if found is None:
                return None, f"could not find {description!r} on screen" if description else f"unknown ref {match.group(3)}"
            if description:
                self._ref(found)
            parts.append(f"{found.x} {found.y}")
            position = match.end()
        parts.append(line[position:])
        return "".join(parts), None

    async def _resolve_line(self, line: str) -> tuple[str | None, str | None]:
        """Replace @"target" / @tN with coordinates. Returns (line, error)."""
        matched = _VERB.match(line)
        verb = VERB_ALIASES.get(matched.group(1).lower(), matched.group(1).lower()) if matched else ""
        resolved = line
        if verb in REF_VERBS and REF.search(resolved):
            target_at = len(line) - len(line[matched.end() :].lstrip()) if matched is not None else 0
            # A separate name for the returned line: the target may not resolve, and
            # assigning None back into `resolved` would make the strict gate refuse it.
            resolved_line, resolve_error = await self._resolve_targets(resolved, verb, target_at)
            if resolve_error:
                return None, resolve_error
            if resolved_line is not None:
                resolved = resolved_line
        frame = self.s.ring.newest()
        parsed = parse_line(
            resolved, width=frame.width if frame else None, height=frame.height if frame else None
        )
        if isinstance(parsed, Rejected):
            return None, f"bad line {line!r}: {parsed.reason}"
        if parsed is None:
            return None, f"not a command: {line!r}"
        if parsed.verb in POINTER and not self._points_at_a_target(parsed):
            return None, f'{line!r}: use @"description" or a find ref, not raw coordinates'
        return resolved, None

    def _points_at_a_target(self, command: Command) -> bool:
        """Whether a pointer command lands on something the agent has a ref for, which
        is what keeps raw pixel coordinates out of the brain's hands."""
        if command.verb == "drag":
            points = [(command.args["x1"], command.args["y1"]), (command.args["x2"], command.args["y2"])]
        else:
            points = [(command.args["x"], command.args["y"])]
        return all(
            any(abs(found.x - x) <= RAW_TOLERANCE_PX and abs(found.y - y) <= RAW_TOLERANCE_PX for found in self.refs.values())
            for x, y in points
        )

    async def tool_act(self, lines: list[str] | str | None = None) -> dict[str, Any]:
        """Run command lines in order, stopping at the first one that did not run."""
        if isinstance(lines, str):
            lines = [line for line in lines.splitlines() if line.strip()]
        if not lines:
            return {"ok": False, "error": "no lines"}
        done: list[str] = []
        async with self.act_lock:
            # One turn for the whole batch: a typed request, an instant command or a
            # delegated task cannot start between two lines (while the next target is
            # looked up) and act in the middle.
            with self.s.live_turn() as held:
                if not held:
                    return {
                        "ok": False,
                        "done": done,
                        "error": "busy: another action is running (task stop to cancel it)",
                    }
                for line in lines[:12]:
                    resolved, error = await self._resolve_line(line.strip())
                    if error:
                        return {"ok": False, "done": done, "error": error}
                    out = await self.s.live_act([resolved])
                    status = out[-1] if out else "no result"
                    done.append(status)
                    self.last_act_t = self.s.clock.now()
                    if act_failed(status):
                        return {"ok": False, "done": done, "error": status}
        return {"ok": True, "done": done}

    async def tool_draw(self, lines: list[str] | str | None = None) -> dict[str, Any]:
        """Draw lines only (draw.py), through the same path as act: the brain's draw
        limits, the client's checks. @"target" becomes its centre."""
        if isinstance(lines, str):
            lines = [line for line in lines.splitlines() if line.strip()]
        if not lines:
            return {"ok": False, "error": "no lines"}
        frame = self.s.ring.newest()
        ready: list[str] = []
        for line in lines[:12]:
            line = line.strip()
            while match := REF.search(line):
                description = match.group(1) or match.group(2)
                found = await self.resolver.find(description) if description else self.refs.get(match.group(3))
                if found is None:
                    return {"ok": False, "error": f"could not find {description or match.group(3)!r} on screen"}
                if description:
                    self._ref(found)
                line = line[: match.start()] + f"{found.x} {found.y}" + line[match.end() :]
            parsed = parse_line(
                line, width=frame.width if frame else None, height=frame.height if frame else None
            )
            if not isinstance(parsed, Command) or parsed.verb not in draw.ALL_DRAW_VERBS:
                reason = parsed.reason if isinstance(parsed, Rejected) else "not a draw line"
                return {"ok": False, "error": f"{line!r}: {reason}"}
            ready.append(parsed.raw)
        async with self.act_lock:
            out = await self.s.live_act(ready)
        return {"ok": not any("denied" in o or "error" in o or "not drawn" in o for o in out), "done": out}

    async def tool_check(self, question: str = "") -> dict[str, Any]:
        """A yes/no question about the screen, answered by the fast verifier."""
        if self.last_act_t is not None:
            # Look at a frame taken after the last action, not the one before it.
            await self.s.ring.wait_for(lambda f: f.t > self.last_act_t + 0.15, timeout=1.2)
        frame = self.s.ring.newest()
        if frame is None:
            return {"ok": False, "error": "no screen frame"}
        asked = Question(name="check", kind="predicate", instructions=question or "Is the task done?")
        answers = await asyncio.wait_for(self.decider.decide([asked], images=[frame]), 8)
        self.metrics.decisions += 1
        probability = answers[0].probability if answers else None
        if probability is None:
            return {"ok": False, "error": "no answer"}
        return {"ok": True, "answer": "yes" if probability >= 0.5 else "no", "probability": round(probability, 2)}

    async def tool_say(self, text: str = "") -> dict[str, Any]:
        """Show a short message on screen, cut to the length a card holds."""
        await self.s.emit("say", text=text[:300])
        return {"ok": True}

    async def tool_task(self, op: str = "status", text: str = "") -> dict[str, Any]:
        """The task tool: delegate a long job, add a note, stop the delegated job, or
        list what is recent."""
        s = self.s
        if op == "delegate":
            if not text.strip():
                return {"ok": False, "error": "delegate needs text"}
            try:
                # The live model wrote this text: never a user task for memory.
                task = await s.start(text, user=False)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            watcher = asyncio.create_task(self._watch_delegate(task["task_id"]))
            self.tasks.add(watcher)
            watcher.add_done_callback(self.tasks.discard)
            return {
                "ok": True,
                "task_id": task["task_id"],
                "state": task["state"],
                "note": "the planner is working; you will get a note when it ends",
            }
        if op == "add":
            task = s.tasks.add(text)
            await s.publish_tasks()
            return {"ok": True, "task_id": task.id}
        if op == "stop":
            await s.stop()
            return {"ok": True}
        return {"ok": True, "tasks": [s.describe(t) for t in s.tasks.recent(8)]}

    async def _watch_delegate(self, task_id: int) -> None:
        """Wait for the delegated job to end and tell the model, in one line, what it
        ended as."""
        job = self.s.job
        if job is not None:
            await asyncio.gather(job, return_exceptions=True)
        described = self.s.describe(self.s.tasks.get(task_id))
        note = (described.get("notes") or [""])[-1]
        await self.backend.send_text(
            f"[Drishti note] Delegated task #{task_id} ended ({described['state']}): {note}"[:500]
        )

    # ----------------------------------------------------------------- report
    def summary(self) -> dict[str, Any]:
        m = self.metrics
        mins = max(1e-6, (self.s.clock.now() - m.started_t) / 60)
        return {
            "provider": self.backend.name,
            "frames_sent": m.frames_sent,
            "frames_per_min": round(m.frames_sent / mins, 1),
            "crops_sent": m.crops_sent,
            "audio_s": round(m.audio_s, 1),
            "tool_calls": len(m.tool_calls),
            "usage": json.loads(json.dumps(m.usage.__dict__)),
            "cost_usd": round(m.usage.cost(self.backend.model), 5),
            "resolver": dict(self.resolver.stats),
            "decisions": m.decisions,
            "interrupts": m.interrupts,
            "errors": m.errors[-5:],
        }
