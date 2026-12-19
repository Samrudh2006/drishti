"""What the pill is showing, as data.

The widget has five states, in the order the user meets them:

* `hold`   - "Hold Ctrl+Alt+Space to talk", with the mic mark (crossed out when
             the mic is muted).
* `listen` - the same prompt is gone and the live waveform moves with the real
             microphone level. On silence it sits still at the floor, which is
             how the user sees a dead mic rather than a dead assistant.
* `confirm`- "Got it. <what it heard>". The most important line in the whole UI:
             a wrong transcript has to be visible before it acts, not after.
* `plan`   - the steps it is about to run, then which one is running, and a stop
             control.
* `stopped`/`error` - it stopped, and why.

Everything here is data and arithmetic, so it is tested without a screen.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Sequence

from .mark import MarkState, mark_from_phase

PHASES = ("hold", "listen", "confirm", "say", "plan", "stopped", "error")

# How long a microphone sample counts as the current reading. See `level_now`.
LEVEL_FRESH = 0.35

# How long a line the eye said stays on screen before it starts to go, and how
# long the going takes. A transcript is worth reading and then worth clearing; a
# failure is not on a timer at all (see `caption_holds`).
CAPTION_SECONDS = 6.0
CAPTION_FADE = 0.6
# How long a finished task keeps its card before the surface collapses back to the
# eye. Long enough to read the steps it ran, short enough that the surface is the
# eye again by the time the person looks up.
DONE_SECONDS = 8.0

HOLD_TEXT = "Hold Ctrl+Alt+Space to talk"
MUTED_TEXT = "Microphone muted"
STOPPED_TEXT = "Stopped"

# The panel's rows, in the user's words. The header says which state the pill is
# in as one short word, so a person can read the panel without reading a
# sentence; the voice row says what it is saying or what to say; the mode row
# says what a run is allowed to do to the machine.
STATE_WORDS: dict[str, str] = {
    "hold": "Ready",
    "listen": "Listening",
    "confirm": "Heard you",
    "say": "Your turn",
    "plan": "Working",
    "stopped": "Stopped",
    "error": "Something went wrong",
    "fetch": "Downloading",
}

# The modes are the run's own, not a label for one: the client takes
# `--mode dry-run|background|drive` and the brain carries the same three plus
# guide. The row shows the one this run is actually in.
MODES = ("dry-run", "background", "drive")

MODE_NAMES: dict[str, str] = {
    "dry-run": "Dry run",
    "background": "Background",
    "drive": "Drive",
    "guide": "Guide",
}

# One line under the mode row: what the active mode means for the person, in
# the plainest sentence that is still true. These are the run's own rules - a
# dry run changes nothing, background types inside the app in front without
# taking the pointer, and drive moves the pointer itself.
MODE_NOTES: dict[str, str] = {
    "dry-run": "It shows the plan and changes nothing. Your screen stays as it is.",
    "background": "Keys reach only the app in front. Your pointer stays yours.",
    "drive": "It moves the pointer and presses keys itself. Keep off the mouse.",
    "guide": "It points and draws. You do the clicking.",
}

# The hotkey, as the key badge shows it: the same three keys `HOLD_TEXT` names.
KEY_CAPS = ("Ctrl", "Alt", "Space")

VOICE_PROMPT = "Tell Drishti what to do"


# The row's word for a line whose effect nothing could vouch for. One word, and the
# same small type the measured times use.
UNVERIFIED_WORD = "unverified"


def step_time(step: "Step", now: float) -> str:
    """The time on a step row: how long it took, or how long until it acts.

    A step that has not run has no time and says nothing, because a countdown on
    a step nobody has reached yet is a promise about the future. The running
    step shows the time left when the feed knows it is about to act, and how
    long it has been running when it does not: both are measured, neither is a
    spinner.
    """
    if step.state == "done" and step.unverified:
        # A word where a measured number would be: the time is known, the effect is
        # not, and the row says the true one.
        return UNVERIFIED_WORD
    if step.state == "done" and step.took is not None:
        return f"{step.took:.1f} s"
    if step.state == "running":
        if step.due_at is not None:
            return f"in {max(0, int(round(step.due_at - now)))} s"
        if step.started is not None:
            return f"{max(0.0, now - step.started):.1f} s"
    return ""


def clean_transcript(text: str, limit: int = 96) -> str:
    """One line, no runs of whitespace, cut with an ellipsis if it is too long."""
    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1].rstrip() + "\u2026"


@dataclass
class Step:
    text: str
    state: str = "pending"  # pending | running | done | failed
    # Recorded timings, from the one source the pill has (the feed): when the step
    # began, how long it took, when it is due to act (for the countdown), and why
    # it stopped if it did. The pill never makes these up.
    started: float | None = None
    took: float | None = None
    due_at: float | None = None
    reason: str = ""
    # One line under the row about how it ran, when how it ran is the fact a person
    # needs: Background mode's answer to "did that take my mouse". It is not a failure
    # reason and it is not a timing - it is the one claim the mode makes, per step, and
    # the row says it in the same dim type the reasons use.
    note: str = ""
    # The line ran and its mark says so, but nothing proves it did what it said:
    # the engine's own change check saw no change, or could not run. It is not a
    # failure, so it does not take the failed mark; the row says the word where a
    # measured time would go, which is the whole distinction.
    unverified: bool = False


@dataclass
class PillModel:
    """The pill's state, and the level history that drives its waveform."""

    phase: str = "hold"
    muted: bool = False
    transcript: str = ""
    question: str = ""
    answer_by: float = 0.0
    steps: list[Step] = field(default_factory=list)
    # What is waiting behind the plan: the instructions the user gave in the same
    # breath, in order. A queue nobody can see looks to the user like instructions
    # being dropped, even when every one of them runs.
    queue: list[str] = field(default_factory=list)
    reason: str = ""
    # The user's own words for the task, and when it began, for the header.
    title: str = ""
    task_started: float | None = None
    # When a step failed and the run stopped. The card's clock freezes here: a
    # stopped run has no time still running into it.
    stopped_at: float | None = None
    # Which mode this run is in: the panel says so, and it is the run's own
    # mode rather than a guess, because it decides whether anything is clicked.
    mode: str = "dry-run"
    # The session's own words when it refused a mode. Empty otherwise: a note that
    # outlives its refusal would keep telling a person about a press they have moved on from.
    refused: str = ""
    levels: list[float] = field(default_factory=list)
    bars: int = 28
    # A level below this is treated as silence, so a quiet room's hiss does not
    # make the waveform twitch and hide a dead microphone.
    floor: float = 0.06
    # How fast a bar falls when the sound stops: the waveform must settle to
    # still, not hang in the air.
    decay: float = 0.55
    # Full scale for the level: RMS above this counts as a loud voice.
    full_scale: float = 0.25
    _last_level: float = 0.0
    # When the last real microphone sample arrived. The eye's ring breathes on a
    # level only while it is fresh: a sample from four seconds ago is not the
    # microphone's reading any more, and an eye pulsing on it would be showing
    # motion that nothing is producing.
    level_at: float = 0.0
    cursor: tuple[float, float] = (0.0, 0.0)
    camera: bool = False
    # What is playing, as one line from the media layer. Shown while the pill is
    # waiting, so "pause" can be checked against the screen before it is said.
    now_playing: str = ""
    # The line under the eye: what it heard, what it said, or why it stopped. It is
    # the only text on a surface with no task to show, and `caption_holds` says
    # whether it is on a timer (a transcript) or not (an ending).
    caption: str = ""
    caption_at: float = 0.0
    caption_holds: bool = False
    # When the last step finished, so the surface knows how long it has been
    # showing a finished task. None while anything is still running.
    done_at: float | None = None
    _phase_started: float = 0.0
    _blink_at: float | None = None
    # The times of actions that have not finished pulsing. Bounded by pulse().
    pulses: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        if not self.levels:
            self.levels = [0.0] * self.bars

    # -- the states --------------------------------------------------------

    def _enter(self, phase: str) -> None:
        self.question = ""
        self.caption = ""
        self.caption_holds = False
        if phase != self.phase:
            self.phase = phase
            self._phase_started = time.monotonic()

    def hold(self, *, muted: bool | None = None) -> PillModel:
        self._enter("hold")
        self.transcript = ""
        self.steps = []
        self.queue = []
        self.reason = ""
        if muted is not None:
            self.muted = muted
        return self

    def listening(self) -> PillModel:
        self._enter("listen")
        self.transcript = ""
        self.reason = ""
        self.steps = []
        self.queue = []
        return self

    def downloading(self, what: str) -> PillModel:
        """The speech model is being fetched: something is working, and it is not the task.

        A person who is not listening still needs to see that the wait is a download
        and not a hang, so this is a state rather than a spinner: the mark moves
        because something is happening, and the line says what.
        """
        self._enter("fetch")
        self.transcript = clean_transcript(f"Downloading {what}, 186 MB", 60)
        self.steps = []
        self.queue = []
        self.reason = ""
        return self

    def heard(self, transcript: str) -> PillModel:
        """The user let go: show what was heard, before anything is done with it."""
        self._enter("confirm")
        self.transcript = clean_transcript(transcript)
        self.said(self.transcript)
        return self

    def said(self, line: str, *, holds: bool = False, at: float | None = None) -> PillModel:
        """One line under the eye, and how long it stays.

        `holds` is the whole difference between a transcript and an ending. A
        transcript is worth reading and then worth clearing, so it fades; a failure
        or a question stays until the next state, because the one thing this
        surface may never do is go quiet while something is wrong.
        """
        self.caption = clean_transcript(line, 160)
        self.caption_at = time.monotonic() if at is None else float(at)
        self.caption_holds = bool(holds)
        return self

    def caption_now(self, now: float | None = None) -> tuple[str, float]:
        """The line under the eye and its opacity: what it says, and how far it has faded.

        A held line never fades. A spoken one is at full strength for
        `CAPTION_SECONDS` and then goes over `CAPTION_FADE`, which is the only
        timed thing on this surface apart from the eye itself.
        """
        # The eye stays the same resting mark. A held word below it tells the
        # person that the microphone is off, without making colour the signal.
        resting = (MUTED_TEXT, 1.0) if self.muted and self.phase in ("hold", "listen") else ("", 0.0)
        if not self.caption:
            return resting
        if self.caption_holds:
            return (self.caption, 1.0)
        at = time.monotonic() if now is None else float(now)
        age = max(0.0, at - self.caption_at)
        if age <= CAPTION_SECONDS:
            return (self.caption, 1.0)
        if age >= CAPTION_SECONDS + CAPTION_FADE:
            return resting
        return (self.caption, 1.0 - (age - CAPTION_SECONDS) / CAPTION_FADE)

    def ask(self, question: str, answer_by: float) -> PillModel:
        """A safety decision, distinct from confirming what the mic heard."""
        self._enter("confirm")
        self.question = question
        self.answer_by = answer_by
        self.said(question, holds=True)
        return self

    def answer_seconds(self, now: float) -> int:
        return max(0, math.ceil(self.answer_by - now))

    def say(self, text: str) -> PillModel:
        """One line, in its own words: a refusal, or a question back to the user.

        It holds: it is waiting for the person, and a question that fades is a
        question they have to be watching for.
        """
        self._enter("say")
        self.transcript = clean_transcript(text, 120)
        self.steps = []
        self.said(self.transcript, holds=True)
        return self

    def plan(self, steps: Sequence[str], *, queue: Sequence[str] | None = None) -> PillModel:
        if self.phase != "plan":
            # A task that starts now starts its clock now. Only the feed's `_begin` set
            # this, so a pill driven through the model - which is the path the window
            # itself uses - drew "0:00" on every frame: the window repainted and the
            # picture never changed, and the clock looked stopped while a task ran.
            self.task_started = time.monotonic()
        self._enter("plan")
        self.done_at = None
        if queue is not None:
            self.queue = [str(item) for item in queue if str(item).strip()]
        self.steps = [Step(text=str(s)) for s in steps]
        if self.steps:
            self.steps[0].state = "running"
        return self

    def is_stopped(self) -> bool:
        """Whether the run has stopped: a step failed, so nothing after it runs."""
        return self.phase == "plan" and self.worst() == "failed"

    def worst(self) -> str:
        """The header follows the worst outcome in the list: failed, running, or done."""
        states = {step.state for step in self.steps}
        if "failed" in states:
            return "failed"
        if states and states <= {"done"}:
            return "done"
        return "running"

    def step_done(self, index: int, *, failed: bool = False) -> PillModel:
        if 0 <= index < len(self.steps):
            self.steps[index].state = "failed" if failed else "done"
            if failed and self.stopped_at is None:
                self.stopped_at = time.monotonic()
            following = index + 1
            if not failed and following < len(self.steps):
                self.steps[following].state = "running"
            elif not failed:
                # The last step finished: one blink, which is the only motion that
                # says "that action completed", and the moment the surface starts
                # counting towards collapsing back to the eye.
                self.done_at = time.monotonic()
                self.blink()
        return self

    def stopped(self, reason: str = "") -> PillModel:
        self._enter("stopped")
        self.reason = clean_transcript(reason, 60)
        # An ending is not on a timer: it stays until the next state, so a person
        # who looked away for ten seconds still finds out what happened.
        self.said(self.reason or STOPPED_TEXT, holds=True)
        return self

    def failed(self, reason: str = "") -> PillModel:
        self._enter("error")
        self.reason = clean_transcript(reason, 60)
        self.said(self.reason or STATE_WORDS["error"], holds=True)
        return self

    def set_now_playing(self, line: str) -> PillModel:
        """The media line, or an empty string when nothing is playing."""
        self.now_playing = clean_transcript(line, 64) if line.strip() else ""
        return self

    def set_camera(self, on: bool) -> PillModel:
        """The camera is on: the pill says so, for as long as it is true."""
        self.camera = bool(on)
        return self

    def set_muted(self, muted: bool) -> PillModel:
        self.muted = muted
        return self

    # -- the panel's rows --------------------------------------------------

    def state_word(self) -> str:
        """The header's one word for the state the pill is in.

        A refused step stops the run, so the header says "Stopped" while the card
        says "Stopped: <name>": the header word and the card's title are the same
        claim, and a run that offers Stop while it says Stopped is saying two.
        """
        if self.question:
            return "Waiting for you"
        if self.is_stopped():
            return "Stopped"
        return STATE_WORDS.get(self.phase, STATE_WORDS["hold"])

    def set_mode(self, mode: str) -> PillModel:
        """The run's mode, as the client and the brain know it."""
        if mode not in MODES:
            # A mode the product does not have falls back to the safe one rather than
            # inventing a fourth name.
            mode = "dry-run"
        self.mode = mode
        self.refused = ""
        return self

    def mode_name(self) -> str:
        """The active mode's name, as the segmented row draws it."""
        return MODE_NAMES.get(self.mode, MODE_NAMES["dry-run"])

    def refused_note(self, reason: str) -> PillModel:
        """The session refused a mode: the surface says why, in the session's words.

        This surface has no note row, so the sentence goes where anything the run
        says goes: the line under the eye. It is a transcript, not an ending, so it
        fades - the footer's mode word already says which mode the run is really in.
        """
        self.refused = reason
        if reason:
            self.said(reason)
        return self

    def mode_note(self) -> str:
        """What the active mode means for the person, in one line.

        A refusal takes the line: when the session will not change mode it says why, in
        its own words, and that sentence is more use than the note for the mode the run is
        still in. Cleared by the next mode that is accepted.
        """
        if self.question:
            return "Nothing runs until you choose Yes."
        if self.refused:
            return self.refused
        return MODE_NOTES.get(self.mode, MODE_NOTES["dry-run"])

    def voice_line(self) -> str:
        """The line the run would say if this surface had a voice row.

        The eye surface paints the caption instead, but the model still answers the
        question: the confirmation writer and the tests ask it what was said.
        """
        if self.question:
            return self.question
        if self.phase == "listen":
            return ""
        if self.phase == "confirm":
            return f"\u201c{self.transcript}\u201d" if self.transcript else VOICE_PROMPT
        if self.phase in ("say", "fetch"):
            return self.transcript or VOICE_PROMPT
        if self.phase == "stopped":
            return self.reason or STOPPED_TEXT
        if self.phase == "error":
            return self.reason or STATE_WORDS["error"]
        return MUTED_TEXT if self.muted else VOICE_PROMPT

    def voice_is_prompt(self) -> bool:
        """Whether the voice row is the invitation rather than something it said."""
        return self.voice_line() in (VOICE_PROMPT, MUTED_TEXT)

    def has_task(self) -> bool:
        """Whether the surface has a task to show: a plan, or a run that stopped."""
        return self.phase == "plan" or bool(self.steps)

    def shows_task(self, now: float | None = None) -> bool:
        """Whether the card is on screen: a task in flight, or a finished one still readable.

        A finished task keeps its card for `DONE_SECONDS` and then the surface
        collapses back to the eye, because a card that stays is a surface that
        covers someone's work to say nothing new. A run that stopped keeps its card:
        an ending is not on a timer.
        """
        if not self.has_task():
            return False
        if self.phase == "plan" and self.worst() == "done" and self.done_at is not None:
            at = time.monotonic() if now is None else float(now)
            return (at - self.done_at) < DONE_SECONDS
        return True

    def elapsed_at(self, now: float) -> float:
        """The run's own clock, frozen at the moment it stopped."""
        started = self.task_started
        if started is None:
            return 0.0
        return max(0.0, (self.stopped_at or now) - started)

    def task_line(self) -> str:
        """The task's own name for the Now card.

        A run with no name of its own used to say "Stopped: Working", which is two
        claims that contradict each other: the title was the word "Working" and the
        state word was prefixed onto it. With no name, the card says the one true
        thing, which is the state.
        """
        stopped = self.phase == "plan" and self.worst() == "failed"
        if not self.title:
            return "Stopped" if stopped else "Working"
        return f"Stopped: {self.title}" if stopped else self.title

    # -- the living mark ---------------------------------------------------

    def set_cursor(self, dx: float, dy: float) -> PillModel:
        """Where the pointer is, as -1..1 across the screen, so the mark can look at it."""
        self.cursor = (max(-1.0, min(1.0, float(dx))), max(-1.0, min(1.0, float(dy))))
        return self

    def blink(self, at: float | None = None) -> PillModel:
        """One blink, now: used when an action completes."""
        self._blink_at = time.monotonic() if at is None else float(at)
        return self

    def pulse(self, at: float | None = None) -> PillModel:
        """One action happened, now: the catchlight lifts and settles once.

        Bounded to four, so a burst of steps cannot leave the mark pulsing long
        after the work stopped, and kept in order so two actions inside one frame
        give two pulses rather than one.
        """
        when = time.monotonic() if at is None else float(at)
        self.pulses = tuple([*self.pulses, when][-4:])
        return self

    def mark(self, t: float | None = None) -> MarkState:
        """The mark for this state, at this moment. Pure in (phase, t, cursor)."""
        now = time.monotonic() if t is None else float(t)
        return MarkState(
            phase=mark_from_phase(self.phase),
            t=max(0.0, now - self._phase_started),
            cursor=self.cursor,
            blink_at=self._blink_at,
            pulses=self.pulses,
            now=now,
        )

    def mark_animates(self) -> bool:
        """Whether the frame clock has anything to do on this state.

        It asks the mark rather than re-deriving the answer from the phase name,
        so the two cannot disagree: a state whose picture is still - idle, stopped
        or error - stops the clock.
        """
        return self.mark().animates()

    # -- the waveform ------------------------------------------------------

    def level(self, rms: float) -> PillModel:
        """One microphone sample (RMS, 0..1) becomes one bar on the right."""
        self.level_at = time.monotonic()
        value = max(0.0, float(rms))
        if value < self.floor:
            value = 0.0
        else:
            value = min(1.0, (value - self.floor) / max(1e-6, self.full_scale - self.floor))
        if value < self._last_level:
            # Falling: ease down, so the bar does not flicker on every frame.
            value = max(value, self._last_level * self.decay)
        self._last_level = value
        self.levels.append(value)
        if len(self.levels) > self.bars:
            del self.levels[: len(self.levels) - self.bars]
        return self

    def silent(self) -> PillModel:
        """No microphone data at all this tick: let every bar fall."""
        self.level_at = 0.0
        self._last_level = 0.0
        self.levels = [max(0.0, value * self.decay) for value in self.levels]
        for i, value in enumerate(self.levels):
            if value < 0.02:
                self.levels[i] = 0.0
        return self

    def is_still(self) -> bool:
        """True when the waveform carries no movement: the mic is not hearing anything."""
        return max(self.levels, default=0.0) <= 0.02

    def level_now(self, now: float) -> float:
        """The microphone's level at `now`, or 0 when the last sample is stale.

        The eye's ring breathes on this and nothing else. A level that stopped
        arriving is not a level, so the ring goes still rather than pulsing on
        the last number it happened to see.
        """
        if not self.level_at or not self.levels or now - self.level_at > LEVEL_FRESH:
            return 0.0
        return float(self.levels[-1])

    def eye(self, now: float | None = None, theme: Any = None) -> Any:
        """The living mark's frame for this state, at `now`. See `pill.eye`."""
        from .eye import pose

        return pose(self, time.monotonic() if now is None else float(now), theme)

    # -- what to draw ------------------------------------------------------

    def headline(self) -> str:
        if self.question:
            return self.question
        if self.phase == "hold":
            return MUTED_TEXT if self.muted else HOLD_TEXT
        if self.phase == "listen":
            return MUTED_TEXT if self.muted else "Listening\u2026"
        if self.phase == "confirm":
            return f"Got it. {self.transcript}"
        if self.phase == "say":
            return self.transcript
        if self.phase == "plan":
            running = next((s for s in self.steps if s.state == "running"), None)
            if running is not None:
                return running.text
            pending = next((s for s in self.steps if s.state == "pending"), None)
            return pending.text if pending is not None else "Done"
        if self.phase == "stopped":
            return STOPPED_TEXT
        if self.phase == "fetch":
            # A download says what it is downloading. Without this branch the pill
            # fell through to the error text and told the person "Something went
            # wrong" while it was working, which the Windows capture caught.
            return self.transcript
        return self.reason or "Something went wrong"

    def detail(self) -> str:
        """The second line: a step list, or why it stopped."""
        if self.phase == "plan":
            done = sum(1 for step in self.steps if step.state == "done")
            if any(step.state == "running" for step in self.steps):
                return f"step {done + 1} of {len(self.steps)}"
            return f"{done} of {len(self.steps)} done"
        if self.phase == "stopped" and self.reason:
            return self.reason
        # The error headline already carries the reason; repeating it underneath was
        # the same sentence twice, stacked. The detail line is for something else, and
        # when there is nothing else it stays empty.
        if self.phase == "error":
            return ""
        if self.phase == "listen" and self.muted:
            return "unmute to speak"
        if self.phase in ("hold", "confirm") and self.now_playing:
            return self.now_playing
        return ""


@dataclass(frozen=True)
class PanelState:
    """One row of the panel's state table, as data the code can build.

    `docs/PILL.md` prints the same nine rows for a reader, in the order a person
    meets them. Two of them share a phase and are told apart by something else:
    **Muted** is `hold` with the microphone off, and **Heard** is `confirm` with a
    transcript rather than a safety question (**Permission**). Naming them here is
    what makes them states rather than prose: `model()` builds each one, so a test
    can render it and read its header word instead of trusting the table.
    """

    name: str
    phase: str
    muted: bool = False
    question: bool = False

    def model(self, at: float | None = None) -> PillModel:
        """A pill in this state, built the way the product builds it."""
        now = time.monotonic() if at is None else float(at)
        if self.phase == "hold":
            return PillModel().hold(muted=self.muted)
        if self.phase == "listen":
            listening = PillModel().listening()
            for level in (0.08, 0.14, 0.22, 0.16, 0.11):
                listening.level(level)
            listening.level_at = now
            return listening.set_muted(self.muted)
        if self.phase == "confirm":
            if self.question:
                return PillModel().ask("Run this? open chrome and clear the downloads folder", now + 20)
            return PillModel().heard("open chrome and search the railway timetable")
        if self.phase == "say":
            return PillModel().say("I cannot see a Chrome window.")
        if self.phase == "plan":
            plan = PillModel().heard("search the railway timetable").plan(
                ["open Chrome", "focus the address bar", "type the search", "press Enter"]
            )
            plan.title = "search the railway timetable"
            plan.steps[0].state, plan.steps[0].took = "done", 0.9
            plan.steps[1].state, plan.steps[1].started = "running", now - 1.2
            return plan
        if self.phase == "stopped":
            return PillModel().stopped("you stopped it")
        return PillModel().failed("the browser would not start")


# The nine states the panel shows, in the order the user meets them. The doc's
# table is these rows; `tests/test_pill_states.py` parses it and holds the two to
# each other, so a state the doc names but nothing here can build is a failing
# test rather than a row nobody reads.
STATES: tuple[PanelState, ...] = (
    PanelState("Ready", "hold"),
    PanelState("Muted", "hold", muted=True),
    PanelState("Listening", "listen"),
    PanelState("Heard", "confirm"),
    PanelState("Permission", "confirm", question=True),
    PanelState("Your turn", "say"),
    PanelState("Working", "plan"),
    PanelState("Stopped", "stopped"),
    PanelState("Error", "error"),
)


class Clock:
    """Wall-clock helper so the model can be driven by a test without sleeping."""

    def __init__(self) -> None:
        self.started = time.monotonic()

    def now(self) -> float:
        return time.monotonic() - self.started


def steps_from_plan(plan: Sequence[str]) -> list[str]:
    """The step lines the pill shows: at most a few, with the rest counted."""
    return [str(step) for step in plan]
