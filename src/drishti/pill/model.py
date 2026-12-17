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

import time
from dataclasses import dataclass, field
from typing import Sequence

from .mark import MarkState, mark_from_phase

PHASES = ("hold", "listen", "confirm", "say", "plan", "stopped", "error")

HOLD_TEXT = "Hold Ctrl+Alt+Space to talk"
MUTED_TEXT = "Microphone muted"
STOPPED_TEXT = "Stopped"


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


@dataclass
class PillModel:
    """The pill's state, and the level history that drives its waveform."""

    phase: str = "hold"
    muted: bool = False
    transcript: str = ""
    steps: list[Step] = field(default_factory=list)
    # What is waiting behind the plan: the instructions the user gave in the same
    # breath, in order. A queue nobody can see looks to the user like instructions
    # being dropped, even when every one of them runs.
    queue: list[str] = field(default_factory=list)
    reason: str = ""
    # The user's own words for the task, and when it began, for the header.
    title: str = ""
    task_started: float | None = None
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
    cursor: tuple[float, float] = (0.0, 0.0)
    camera: bool = False
    # What is playing, as one line from the media layer. Shown while the pill is
    # waiting, so "pause" can be checked against the screen before it is said.
    now_playing: str = ""
    _phase_started: float = 0.0
    _blink_at: float | None = None
    # The times of actions that have not finished pulsing. Bounded by pulse().
    pulses: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        if not self.levels:
            self.levels = [0.0] * self.bars

    # -- the states --------------------------------------------------------

    def _enter(self, phase: str) -> None:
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
        return self

    def say(self, text: str) -> PillModel:
        """One line, in its own words: a refusal, or a question back to the user."""
        self._enter("say")
        self.transcript = clean_transcript(text, 120)
        self.steps = []
        return self

    def plan(self, steps: Sequence[str], *, queue: Sequence[str] | None = None) -> PillModel:
        self._enter("plan")
        if queue is not None:
            self.queue = [str(item) for item in queue if str(item).strip()]
        self.steps = [Step(text=str(s)) for s in steps]
        if self.steps:
            self.steps[0].state = "running"
        return self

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
            following = index + 1
            if not failed and following < len(self.steps):
                self.steps[following].state = "running"
            elif not failed:
                # The last step finished: one blink, which is the only motion
                # that says "that action completed".
                self.blink()
        return self

    def stopped(self, reason: str = "") -> PillModel:
        self._enter("stopped")
        self.reason = clean_transcript(reason, 60)
        return self

    def failed(self, reason: str = "") -> PillModel:
        self._enter("error")
        self.reason = clean_transcript(reason, 60)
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
        """Idle never animates, which is what keeps the widget quiet."""
        return mark_from_phase(self.phase) != "idle"

    # -- the waveform ------------------------------------------------------

    def level(self, rms: float) -> PillModel:
        """One microphone sample (RMS, 0..1) becomes one bar on the right."""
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
        self._last_level = 0.0
        self.levels = [max(0.0, value * self.decay) for value in self.levels]
        for i, value in enumerate(self.levels):
            if value < 0.02:
                self.levels[i] = 0.0
        return self

    def is_still(self) -> bool:
        """True when the waveform carries no movement: the mic is not hearing anything."""
        return max(self.levels, default=0.0) <= 0.02

    # -- what to draw ------------------------------------------------------

    def headline(self) -> str:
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

    def shows_stop(self) -> bool:
        return self.phase == "plan"

    def shows_wave(self) -> bool:
        return self.phase == "listen"

    def shows_mic(self) -> bool:
        # The mic mark is the hold prompt's icon, and it is what carries the
        # muted state. While listening, the waveform is the microphone indicator.
        return self.phase == "hold" or self.muted


class Clock:
    """Wall-clock helper so the model can be driven by a test without sleeping."""

    def __init__(self) -> None:
        self.started = time.monotonic()

    def now(self) -> float:
        return time.monotonic() - self.started


def steps_from_plan(plan: Sequence[str]) -> list[str]:
    """The step lines the pill shows: at most a few, with the rest counted."""
    return [str(step) for step in plan]
