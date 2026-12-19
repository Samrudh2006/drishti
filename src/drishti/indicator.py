"""The floating listening indicator.

Skydive's most recognisable surface is not the clicks, it is the small thing on
screen that tells you it is listening, thinking or acting. The vendored engine
draws one on macOS only, so this is ours for Windows: a borderless always-on-top
strip that follows the brain's state.

The state machine is pure and tested. The window needs tkinter and a display; if
either is missing it degrades to a log line instead of failing the session.
"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

STATES = ("idle", "listening", "thinking", "acting", "downloading", "stopped", "error", "no-model")

_LABELS = {
    "idle": "ready",
    "listening": "listening",
    "thinking": "thinking",
    "acting": "working",
    "downloading": "downloading the speech model",
    "stopped": "stopped",
    "error": "error",
    # The face of a fresh install. Not an error: the icon says what is missing and a
    # press opens setup (pill.face decides which face and what a press means).
    "no-model": "no model yet",
}

_COLORS = {
    "idle": "#3a3f47",
    "listening": "#2f8f5b",
    "thinking": "#2f6fbf",
    "acting": "#b7791f",
    # Marigold, the same live colour the mark takes while it works: a download is
    # something happening, not a fault.
    "downloading": "#b7791f",
    "stopped": "#8b3a3a",
    "error": "#8b3a3a",
    # Amber, not red: a missing model is something to do, not something broken.
    "no-model": "#b7791f",
}


@dataclass
class IndicatorState:
    """What the indicator is showing, and why."""

    state: str = "idle"
    detail: str = ""
    since: float = field(default_factory=time.monotonic)
    history: list[tuple[str, str]] = field(default_factory=list)

    @property
    def label(self) -> str:
        text = _LABELS.get(self.state, self.state)
        return f"{text}: {self.detail}" if self.detail else text

    @property
    def color(self) -> str:
        return _COLORS.get(self.state, "#3a3f47")


class Indicator:
    """Feed it engine events; it decides what to show."""

    def __init__(self, on_change: Callable[[IndicatorState], None] | None = None) -> None:
        self.history: list[tuple[str, str]] = []
        self.state = IndicatorState(history=self.history)
        self.mode = "dry-run"
        self._on_change = on_change
        self._on_close: Callable[[], None] | None = None
        self._on_mode: Callable[[str], None] | None = None
        # Where the eye's spot is kept. The surface that has an eye is the pill, and
        # build() points this at it; the other surfaces have nothing to place.
        self._on_place: Callable[[Any], None] | None = None
        # Whether the stderr fallback says which face it would have worn. It lives here as
        # well as on PillIndicator because build() sets it on whichever surface it returns,
        # and the note is worth a line only when the run has a log file to land in.
        self._notes = False

    def close(self) -> None:
        close, self._on_close = self._on_close, None
        self._on_change = None
        self._on_mode = None
        if close is not None:
            close()

    def set_mode(self, mode: str) -> None:
        """The run's mode, for the surface that shows it.

        The pill says which mode a run is in, so it has to be told the one the
        session is actually in rather than defaulting to a guess: a panel that
        says "Dry run" over a session that is clicking is the kind of claim this
        product exists not to make.
        """
        self.mode = mode
        if self._on_mode is not None:
            self._on_mode(mode)

    def remember_place(self, folder: Any) -> None:
        """Keep the eye's spot in the client's state folder, and take the saved one.

        The folder is the caller's: the client already has one for its markers and its
        logs. A surface with no eye to place ignores this, which is why it is a callback
        rather than a method on every surface.
        """
        if self._on_place is not None:
            self._on_place(folder)

    def _set(self, state: str, detail: str = "") -> IndicatorState:
        requested = state
        if state not in STATES:
            state = "error"
            detail = detail or f"unknown state {requested!r}"
        if state == self.state.state and detail == self.state.detail:
            return self.state
        self.history.append((self.state.state, self.state.detail))
        self.state = IndicatorState(state=state, detail=detail, history=self.history)
        if self._on_change is not None:
            self._on_change(self.state)
        return self.state

    # ---------------------------------------------------------- engine events
    def feed(self, kind: str, **fields: object) -> IndicatorState:
        """Map one brain event to a state. Unknown events change nothing."""
        text = str(fields.get("text") or fields.get("summary") or fields.get("reason") or "")
        if kind in ("live.start", "session.created"):
            return self._set("idle")
        if kind in ("live.state", "client.state"):
            mode = str(fields.get("state") or fields.get("status") or "")
            if mode in ("listening", "hearing"):
                return self._set("listening")
            if mode in ("thinking", "planning"):
                return self._set("thinking")
            if mode in ("acting", "working"):
                return self._set("acting")
            if mode in ("stopped", "paused"):
                return self._set("stopped")
            return self._set("idle")
        if kind in ("input.audio.end", "live.transcript"):
            return self._set("thinking", text[:60])
        if kind in ("computer.commands", "computer.command.results"):
            return self._set("acting", text[:60])
        if kind in ("model.downloading", "model.fetching"):
            return self._set("downloading", text[:60] or "the speech model")
        if kind == "task.updated":
            status = str(fields.get("status") or "")
            if status == "active":
                return self._set("acting", text[:60])
            if status == "done":
                return self._set("idle")
            if status == "queued":
                return self._set("thinking", "queued")
            return self.state
        if kind == "task.unverified":
            # A third answer, not a failure: the line ran and nothing proves the
            # effect. The pill draws it as its own state, and the log line says it
            # in the same words the panel uses.
            return self._set("unverified", text[:60])
        if kind == "error":
            return self._set("error", text[:80])
        if kind in ("live.stop", "session.closed"):
            return self._set("stopped")
        if kind == "say":
            return self._set("acting", text[:60])
        return self.state


class TkIndicator:
    """A borderless always-on-top strip, bottom centre. One line of text."""

    def __init__(self, width: int = 320, height: int = 44, corner: str = "bottom-centre") -> None:
        self.width = width
        self.height = height
        self.corner = corner
        self._root: Any = None
        self._label: Any = None
        self._frame: Any = None
        # What the overlay ended up as: None when it does not apply here, and a result
        # with `ok` false when the window could not be made click-through or kept out of
        # capture. The log line says which; this keeps it for a check.
        self.overlay: Any = None

    def available(self) -> bool:
        try:
            import tkinter  # noqa: F401
        except Exception:
            return False
        if sys.platform.startswith("linux") and not (sys.platform and __import__("os").environ.get("DISPLAY")):
            return False
        return True

    def open(self) -> bool:  # pragma: no cover - needs a display
        if not self.available():
            return False
        import tkinter as tk

        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        try:
            root.attributes("-alpha", 0.92)
        except Exception:
            pass
        screen_w = root.winfo_screenwidth()
        screen_h = root.winfo_screenheight()
        x = (screen_w - self.width) // 2
        y = screen_h - self.height - 72 if self.corner.startswith("bottom") else 60
        root.geometry(f"{self.width}x{self.height}+{x}+{y}")
        frame = tk.Frame(root, bg="#3a3f47")
        frame.pack(fill="both", expand=True)
        label = tk.Label(frame, text="ready", fg="#f2f4f7", bg="#3a3f47", font=("Segoe UI", 11))
        label.pack(expand=True)
        self._root, self._frame, self._label = root, frame, label
        # Windows: click-through, never focus, and out of every capture path, so
        # the model never sees its own status text in the frame.
        try:
            from .client.overlay import failure_note, prepare_tk_window

            applied = prepare_tk_window(root)
            self.overlay = applied
            note = failure_note(applied, "indicator")
            if note and sys.platform == "win32":
                print(f"[drishti] {note}", file=sys.stderr, flush=True)
        except Exception as exc:
            print(f"[drishti] indicator: the overlay could not be applied ({exc})", file=sys.stderr, flush=True)
        return True

    def show(self, state: IndicatorState) -> None:  # pragma: no cover - needs a display
        if self._root is None:
            return
        self._label.config(text=state.label, bg=state.color)
        self._frame.config(bg=state.color)
        self._root.update_idletasks()

    def close(self) -> None:  # pragma: no cover - needs a display
        if self._root is not None:
            self._root.destroy()
            self._root = None


class PillPainter:
    """The one thing that puts a pill on screen: open the window, paint a model.

    Both the indicator command and the talk loop use this, so there is a single
    painter rather than one per entry point. It is deliberately small: the window
    is the pill's own layered window and the picture is the pill's own render, so
    this class owns neither of them.
    """

    def __init__(self) -> None:
        self._window: Any = None
        self._theme: Any = None

    def available(self) -> bool:
        try:
            from .pill.win import PillWindow

            return sys.platform == "win32" and PillWindow is not None
        except Exception:
            return False

    def open(self) -> bool:  # pragma: no cover - needs Windows
        if not self.available():
            return False
        from .pill.theme import PillTheme
        from .pill.win import open_pill

        window = open_pill(PillTheme())
        if window is None:
            return False
        self._window = window
        self._theme = PillTheme()
        return True

    def paint(self, model: Any) -> None:  # pragma: no cover - needs Windows
        from .pill.draw import panel_geometry, render

        if self._window is not None and self._theme is not None:
            # The geometry goes with the frame: a press is answered from the rows this
            # frame was drawn with, not from a second set of numbers.
            self._window.show(render(model, self._theme), panel_geometry(model, self._theme))

    def close(self) -> None:  # pragma: no cover - needs Windows
        window, self._window = self._window, None
        if window is not None:
            window.close()


class PillIndicator:
    """The listening pill from `drishti.pill`, driven by the same engine states.

    This is the surface the user actually looks at: the mark, the live waveform,
    the "Got it." line and the plan. It never takes focus and never appears in
    its own capture (see `drishti.pill.win`).
    """

    # Sixty frames a second while something is actually moving: the eye's sweep,
    # the ring's breath, a blink. A resting eye is not polled at all - the clock
    # sleeps until the next blink is due (`pill.eye.next_frame_at`) - so this is the
    # ceiling on an animated panel's cost, not its resting cost.
    FRAME_SECONDS = 1.0 / 60
    # A sleeping clock is woken by the next state change rather than by a timer, so
    # this only bounds the wait for a blink.
    SLEEP_MAX = 3600.0
    # How long a stopped clock gets to finish the frame it is in before `close()` decides
    # not to close the window underneath it. A frame is one paint, so this is generous.
    CLOCK_JOIN_SECONDS = 2.0

    def __init__(self) -> None:
        self._window: Any = None
        # What a press on the panel means: the gear opens setup, a mode tab asks for that
        # mode. The window knows where the rows are; these know what they do.
        self._on_setup: Callable[[], None] | None = None
        self._on_mode_click: Callable[[str], None] | None = None
        # What a press on one of the question's two answers does, when this surface
        # is the one asking it. The confirmation window paints its own question, so
        # this stays None there and the press is taken by `client.confirm` instead.
        self._on_answer: Callable[[bool], None] | None = None
        self._on_dismiss: Callable[[], None] | None = None
        self._model: Any = None
        self._theme: Any = None
        self._pulses: list[float] = []
        self._clock: Any = None
        self._stopping = threading.Event()
        self._stop_event: threading.Event | None = None
        # The clock sleeps on this between frames; a state change sets it so the
        # next frame is drawn for the new state rather than up to a blink later.
        self._wake = threading.Event()
        # One painter at a time: the clock thread and the thread delivering engine
        # states both paint the same window, and two threads inside one layered
        # window's buffer is a torn frame, not a race worth having.
        self._lock = threading.Lock()
        self._mode = "dry-run"
        # Where the eye's own spot is kept, when the client has told us where its state
        # folder is. None until then: a surface that invents a folder writes in the wrong
        # place on a machine with a real profile.
        self._place: Path | None = None
        # Whether a face with no window to draw it is worth a line on stderr. It is
        # worth one when the run has a log file to land in, because then the line is
        # the only evidence there is; on a console run the client already prints the
        # sentences a person reads, and a face line among them reads as output.
        self._notes = False

    def set_mode(self, mode: str) -> None:
        """The run's mode: the panel says which one it is, and it is the real one."""
        self._mode = mode
        if self._model is not None:
            self._model.set_mode(mode)
            self._paint()

    def available(self) -> bool:
        try:
            from .pill.win import PillWindow

            return sys.platform == "win32" and PillWindow is not None
        except Exception:
            return False

    def open(self) -> bool:  # pragma: no cover - needs Windows
        if not self.available():
            return False
        from .pill.model import PillModel
        from .pill.theme import PillTheme
        from .pill.win import open_pill

        # Interactive: the panel is the way into the product, so it takes the press.
        window = open_pill(PillTheme(), interactive=True)
        if window is None:
            return False
        window.on_click = self._clicked
        window.on_key = self._keyed
        window.on_dismiss = self._dismissed
        self._window = window
        self._model = PillModel()
        self._theme = PillTheme()
        if self._place is not None:
            # The eye comes back where the person left it, not at the default.
            window.set_place(self._place)
        self._paint()
        return True

    def remember_place(self, folder: Any) -> None:
        """Keep the eye's spot in the client's own state folder, and take the saved one.

        The folder is the caller's, because the client already has one for its markers
        and its logs; the surface does not invent a second place to write. Called before
        or after `open()`: a window that is already on screen takes the spot now.
        """
        from .pill import face

        self._place = face.store(Path(folder))
        if self._window is not None:
            self._window.set_place(self._place)

    def refuse(self, reason: str) -> None:
        """The session refused a mode: say why under the eye, in the session's words."""
        if self._model is not None:
            self._model.refused_note(reason)
            self._paint()

    def route(
        self,
        *,
        open_setup: Callable[[], None] | None = None,
        on_mode: Callable[[str], None] | None = None,
        on_dismiss: Callable[[], None] | None = None,
    ) -> None:
        """Where the panel's own presses go, once the things they open exist."""
        if open_setup is not None:
            self._on_setup = open_setup
        if on_mode is not None:
            self._on_mode_click = on_mode
        if on_dismiss is not None:
            self._on_dismiss = on_dismiss

    def dismiss(self) -> None:
        """Take the panel off the screen. Esc, Alt+F4 and the hotkey all end here."""
        if self._window is not None:
            self._window.hide()

    def _dismissed(self) -> None:  # pragma: no cover - needs Windows
        if self._on_dismiss is not None:
            self._on_dismiss()

    def _clicked(self, target: str) -> None:  # pragma: no cover - needs Windows
        """A press landed on `target`, from `pill.hit`.

        The surface's only targets are the two answers to a question, and those are
        taken by the confirmation window that paints them (`client.confirm`), not
        here. A press on the resting surface is nothing: the eye is not a control.
        """
        if target == "yes" and self._on_answer is not None:
            self._on_answer(True)
            return
        if target == "no" and self._on_answer is not None:
            self._on_answer(False)
            return
        if target == "mode" and self._on_mode_click is not None:
            # The next mode, in the order the client runs them in. The client owns
            # what a mode means and whether it may change now; this only asks.
            from .pill.model import MODES

            index = MODES.index(self._mode) if self._mode in MODES else 0
            self._on_mode_click(MODES[(index + 1) % len(MODES)])

    def _keyed(self, keycode: int) -> None:  # pragma: no cover - needs Windows
        """Keys the panel answers: 1, 2, 3 choose a mode; the arrows move along them."""
        from .pill.model import MODES

        index = MODES.index(self._mode) if self._mode in MODES else 0
        wanted: int | None = None
        if 0x31 <= keycode <= 0x33:  # 1, 2, 3
            wanted = keycode - 0x31
        elif keycode == 0x27:  # right
            wanted = min(index + 1, len(MODES) - 1)
        elif keycode == 0x25:  # left
            wanted = max(index - 1, 0)
        if wanted is not None and self._on_mode_click is not None:
            self._on_mode_click(MODES[wanted])

    def _paint(self, at: float | None = None) -> None:  # pragma: no cover - needs Windows
        from .pill.draw import render

        if self._window is None or self._model is None:
            return
        with self._lock:
            # The pulses live on the indicator, not on the model, because a model
            # is built per state and an action's pulse has to outlive the state
            # change that reported it.
            now = time.monotonic() if at is None else at
            window = self._theme.pulse_seconds * 4
            self._pulses = [when for when in self._pulses if when > now - window][-4:]
            self._model.pulses = tuple(self._pulses)
            self._window.show(render(self._model, self._theme, at=now))

    def _next_frame(self, model: Any, now: float) -> float | None:
        """When the panel could next differ, or None when nothing will change.

        The eye owns this answer (`pill.eye.next_frame_at`): an active eye asks for
        the next frame immediately, a blink asks for one when it is due, a task's
        own clock asks for one on the next second, and a stopped eye asks for
        nothing at all - which is what stops the clock instead of polling it.
        """
        from .pill.eye import next_frame_at

        return next_frame_at(model, now, self._theme)

    def _animate(self, stop: threading.Event) -> None:  # pragma: no cover - needs a window
        """Repaint only while the picture is changing, and stop when it stops.

        Driven by what the panel actually draws, never by the window being open and
        never by a timer: between two blinks the clock sleeps until the exact moment
        the next frame is due, so a resting Drishti costs nothing to leave on screen
        and a moving one is drawn at the frame rate instead of a second late.

        `stop` belongs to this clock rather than to the indicator: a clock that is
        being replaced has to be able to end, and a flag shared with the next one
        would be cleared under it and leave two threads painting.
        """
        while not stop.is_set():
            self._wake.clear()
            model = self._model
            if model is None:
                return
            now = time.monotonic()
            due = self._next_frame(model, now)
            if due is None:
                return
            if self._window is None:
                return
            if due > now:
                self._wake.wait(min(due - now, self.SLEEP_MAX))
                continue
            self._paint(now)
            self._wake.wait(self.FRAME_SECONDS)

    def _start_clock(self) -> None:  # pragma: no cover - needs a window
        thread = self._clock
        if thread is not None and thread.is_alive():
            return
        stop = threading.Event()
        self._stop_event = stop
        self._clock = threading.Thread(target=self._animate, args=(stop,), name="pill-clock", daemon=True)
        self._clock.start()

    def _stop_clock(self) -> bool:  # pragma: no cover - needs a window
        """Stop the clock and wait for it. True when it has ended.

        Setting the flag tells the thread to stop; it does not mean it has. It can be
        mid-frame, inside a paint to the window, and a `show()` on an HWND that `close()`
        has already destroyed is a Win32 assertion - a native breakpoint in a thread that
        is entering or leaving, with no Python error to read. So the clock is joined
        before its reference is dropped, and the caller is told whether it ended.
        """
        stop, self._stop_event = self._stop_event, None
        thread, self._clock = self._clock, None
        if stop is not None:
            stop.set()
        self._wake.set()
        if thread is None:
            return True
        if thread is threading.current_thread():
            return False
        thread.join(self.CLOCK_JOIN_SECONDS)
        return not thread.is_alive()

    def show(self, state: IndicatorState) -> None:  # pragma: no cover - needs Windows
        """Repaint for one engine state: the pill, or the log line when headless."""
        from .pill.model import PillModel

        model = PillModel()
        if state.state == "listening":
            model.listening()
        elif state.state == "thinking":
            model.heard(state.detail or "\u2026")
        elif state.state == "acting":
            model.plan([state.detail] if state.detail else ["working"])
        elif state.state == "downloading":
            model.downloading(state.detail or "the speech model")
        elif state.state == "unverified":
            model.plan([state.detail or "the line"])
            model.steps[-1].state = "done"
            model.steps[-1].unverified = True
        elif state.state == "stopped":
            model.stopped(state.detail)
        elif state.state == "error":
            model.failed(state.detail)
        model.set_mode(self._mode)
        self._model = model
        if state.state == "acting":
            # One pulse per action: the catchlight lifts and settles once, so a
            # press is visible as a press rather than as a state that changed.
            self._pulses.append(time.monotonic())
        elif state.state in ("idle", "stopped", "error"):
            # Nothing is working any more, so nothing pulses: the pulses belong to
            # actions of a run that is still going, and an idle mark is still.
            self._pulses = []
        if self._window is None:
            if self._notes:
                print(f"[drishti] {state.label}", file=sys.stderr, flush=True)
            return
        self._paint()
        self._wake.set()
        if self._next_frame(model, time.monotonic()) is not None:
            self._start_clock()
        else:
            self._stop_clock()

    def feed_level(self, rms: float) -> None:  # pragma: no cover - needs Windows
        """One microphone sample: the waveform moves only when the mic hears something."""
        if self._model is not None and self._model.phase == "listen":
            self._model.level(rms)
            self._paint()

    def close(self) -> None:  # pragma: no cover - needs Windows
        ended = self._stop_clock()
        # The window is closed under the paint lock, so a frame that is being drawn
        # finishes first. If the clock outlived its join the window is left open and the
        # line says so: a live painter on a destroyed HWND is the crash, and a window
        # that outlives the process by a moment costs nothing.
        with self._lock:
            if self._window is None:
                return
            if not ended:
                print(
                    "[drishti] the pill's clock did not stop; leaving its window open rather than "
                    "closing it under a live paint",
                    file=sys.stderr,
                    flush=True,
                )
                return
            self._window.close()
            self._window = None


def build(
    on_change: Callable[[IndicatorState], None] | None = None,
    gui: bool = True,
    notes: bool = False,
) -> Indicator:
    """An Indicator wired to a window when one can be opened, otherwise to stderr.

    `notes` is whether the stderr fallback says which face it would have worn. The
    caller decides: a run with a log file wants the line, and a console run that is
    already printing sentences does not.
    """
    indicator = Indicator()
    indicator._notes = notes
    if gui:
        pill = PillIndicator()
        if pill.open():
            indicator._on_change = pill.show
            indicator._on_close = pill.close
            indicator._on_mode = pill.set_mode
            indicator._on_place = pill.remember_place
            return indicator
        window = TkIndicator()
        if window.open():
            indicator._on_change = window.show
            indicator._on_close = window.close
            return indicator

    def _log(state: IndicatorState) -> None:
        if notes:
            print(f"[drishti] {state.label}", file=sys.stderr, flush=True)

    indicator._on_change = on_change or _log
    return indicator
