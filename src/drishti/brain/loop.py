"""What a run is configured by, and the small rules it shares.

The loop itself was retired on 24 December and lives in `drishti.engine.loop`.
What stayed is what more than one caller needs: `BrainConfig` (what a run is
allowed to do), `RunResult` (how it ended), `Printer` (where its lines go),
`timing_table` (the table printed after a run), and the module-level rules a
command is judged by - `moves_focus`, `global_shortcut`, `same_app`. The module
is named for the loop it no longer contains; renaming it would churn every
import for no reader's benefit.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from typing import TextIO, Protocol

from drishti.act.events import HeldState, OSEvent
from drishti.act.executor import ExecResult
from drishti.clock import ActionTiming, SessionClock
from drishti.engine.commands import Command
from drishti.engine.safety import MODIFIER_KEYS
from drishti.killswitch import KillSwitch
from drishti.engine.token_budget import TASK_OUTPUT_TOKENS
from drishti.engine.types import Frame
from drishti.platforms import resolve_platform

DEICTIC = re.compile(r"\b(this|that|these|those|here|there|it)\b", re.I)
# How long a run or batch that ends on an error, a cancel or a closed
# connection waits for the move back and release that let go of the mouse.
LET_GO_TIMEOUT_S = 3.0
# The CLI input monitor's interrupt for a key the user pressed. While a
# terminal confirmation is open it is the user's answer, not a takeover.
# The Return (or keypad Enter) that closed the prompt can reach the monitor's
# callback a little late: for ANSWER_GRACE_S after the prompt closes only
# those keys are still the answer; any other key is a takeover.
ANSWER_KEY = "user key_down"
ANSWER_GRACE_S = 0.1
RETURN_KEYCODES = frozenset({0x0D}) if sys.platform == "win32" else frozenset({36, 76})
# The sink saw a stop after its last await before posting the line: the
# line was never sent (server/dispatch.py WireSink.execute).
STOPPED_BEFORE_SEND = "stopped_before_send"

# Roles that keep keyboard focus once clicked or pressed (Return there
# submits the field's form or does nothing; it presses no button).
# "field" and "combobox": the roles the Rust clients (Windows, Linux) report.
TEXT_ROLES = {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "field", "combobox"}


def moves_focus(cmd: Command) -> bool:
    """A line after which keyboard focus may be somewhere else: the client's
    last focus report no longer counts until a newer one arrives."""
    v, a = cmd.verb, cmd.args
    if v in ("el_focus", "el_type", "el_press", "click", "double", "drag", "open", "type"):
        return True
    if v in ("hold", "release"):
        # Any key but a lone modifier: arrows, Escape, letters with a held
        # Cmd (a shortcut may open a window) all may move focus.
        return a.get("key") == "all" or a.get("key") not in MODIFIER_KEYS
    # Every press but plain modifiers: arrows move through a list or a
    # dialog's buttons, Escape closes a sheet, Cmd+N opens a window.
    return v == "press" and not set(a["keys"]) <= MODIFIER_KEYS


@dataclass
class BrainConfig:
    max_turns: int = 6
    max_seconds: float = 120.0
    max_tokens: int = 600
    task_output_tokens: int = TASK_OUTPUT_TOKENS
    frames_per_turn: int = 1
    app_response_timeout_s: float = 1.5
    dry_run: bool = True
    verify_done: bool = True
    # The frame-change done check, in our engine: a done whose last action
    # changed nothing on screen is refused, and a screen the engine could not
    # read is unverified rather than a pass. This is the one switch for it.
    # `Config.done_needs_change` is where a person sets it and a session copies
    # it here; `verify_done` above is the vendored loop's own done check, which
    # asks the model for a verdict - a different mechanism, not a second name
    # for this one. It defaults on because a done the screen does not support
    # should not be a pass in a shipped build.
    done_needs_change: bool = True
    # The artifact lane (write a file rather than drive the screen) and where a
    # built file goes. Both are settings a person can change, and both were read
    # off this object as fields it did not have, so `direct_tools = false` was
    # ignored and every file landed in ~/Documents whatever the config said.
    direct_tools: bool = True
    artifact_dir: str = ""
    done_threshold: float = 0.5  # step_done below this: keep going, or report unverified
    # The model tier of our engine's done verdict. Off: a vision call per task is not
    # affordable on a free tier, where a run gets about two turns a minute, so the
    # element table answers first and the model is only asked when a table cannot
    # settle the claim. A missing field here would have been read off this object as
    # a silent default, which is what the guard test in test_done_needs_a_change
    # exists to stop.
    done_model_verdict: bool = False
    # The two bounds on a model call, in seconds. Declared here so the loop's own
    # object carries them and the adapter never reads a field that might not exist.
    model_call_timeout_s: float = 30.0
    model_first_token_s: float = 20.0
    # After a turn that acted but did not say done, ask step_done about the
    # whole task while the next planner turn starts; at or above this the task
    # ends verified and that turn's commands never run. None disables it.
    early_done_threshold: float | None = 0.8
    replan_check: bool | None = None  # default: on in live mode only
    replan_min_area: float = 0.02  # changes smaller than this share of the frame never trigger needs_replan
    show_events: bool = True
    # How the planner writes X Y: "auto" (the provider's convention), "pixels"
    # or "norm1000" (a 0-1000 grid, converted to the frame's pixels).
    coordinate_space: str = "auto"
    # The user's spoken language (ISO 639-1, "" = not set): a hint in the
    # planner prompt. Command words stay English whatever it is.
    language: str = ""
    # Guide mode: the teaching prompt, and every line outside GUIDE_VERBS is
    # refused here before the safety gate or the client sees it. A turn that
    # does not ask to inspect ends the run: the user acts next.
    guide: bool = False
    # The client's OS from session.create: macos, windows or linux. The
    # planner prompt names ctrl shortcuts instead of cmd off macOS.
    platform: str | None = None  # None: the brain's own OS (platforms.py)
    # The client draws every shape, the answer card and ink (capability
    # `draw`). Off: only point and the four v1 ink lines go out; other draw
    # lines are refused here with feedback.
    draw: bool = True
    # The client carries out element lines: `press #N`, `type #N`, `focus #N`
    # (capability `elements`). Off: the planner is not offered them and is not
    # told to prefer them, because a client that cannot act on a control refuses
    # the line and the task fails on our own gap where a coordinate click would
    # have worked. On by default so a caller that says nothing keeps the lane it
    # had; the session sets it from the client's own capability.
    elements_actionable: bool = True
    # The model sees its own drawings in the screenshots (the client lets
    # the drawing layer into capture). The prompt says which marks are its own.
    draw_visible: bool = False
    # The Drishti app client runs the lines: it can `open "Name"` (prompt.py).
    app_client: bool = False
    # Background mode: input goes to one app's pid, so global shortcuts
    # (Spotlight, Start, the app switcher) never reach the system. They are
    # refused here with feedback, and the rest of that turn is skipped: its
    # typing would land in the target app instead.
    background: bool = False
    # The planner is a small local model with nothing behind it: offline, or a
    # hosted provider with no key (local_llm.answers_alone). The prompt is then
    # the static compact one (brain.prompt.compact_system_prompt), measured on
    # `qwen2.5:1.5b` at 2,619 prompt tokens down to 319 with the compact element
    # list. A caller that says nothing keeps the full prompt, so a hosted turn
    # is never handed a prompt that names fewer verbs than it has.
    compact_prompt: bool = False
    runs_dir: str = ""  # where the served action journal is kept; "" = no journal
    # Where this machine keeps what it remembers (the work memory, beside the lessons
    # and the notes). "" is a brain with nowhere to keep one - a test, a bench - and
    # then nothing is remembered rather than the run failing over a file.
    data_dir: str = ""


# Shortcuts the system handles, not the app in front, per platform. Key names
# are the parsed ones: win and super are `cmd`, alt is `option`, ctrl is
# `control`. control+space is left out on purpose: in an editor it is the
# app's own completion shortcut.
GLOBAL_COMBOS = {
    "macos": [{"cmd", "space"}, {"cmd", "option", "space"}, {"cmd", "tab"}, {"cmd", "shift", "tab"}],
    "windows": [
        {"cmd"},
        {"cmd", "s"},
        {"cmd", "r"},
        {"cmd", "tab"},
        {"control", "escape"},
        {"option", "tab"},
        {"option", "shift", "tab"},
    ],
    "linux": [
        {"cmd"},
        {"cmd", "space"},
        {"cmd", "tab"},
        {"option", "tab"},
        {"option", "shift", "tab"},
        {"option", "f2"},
    ],
}


def global_shortcut(cmd: Command, platform: str | None = None) -> bool:
    """True for a `press` of a system-wide shortcut on this platform, such as
    cmd+space on macOS or win or alt+tab on Windows."""
    if cmd.verb != "press":
        return False
    keys = {k.removeprefix("right") if k.startswith("right") and k != "right" else k for k in cmd.args["keys"]}
    return keys in GLOBAL_COMBOS[resolve_platform(platform)]


def same_app(opened: str, front: str) -> bool:
    """Is `front` (the frontmost app's name) what `open "opened"` asked for?
    Loose: "Chrome" matches "Google Chrome"; a folder opens in Finder."""
    a = opened.strip().lower().removesuffix(".app").strip()
    b = front.strip().lower().removesuffix(".app").strip()
    return bool(a and b) and (a in b or b in a or b == "finder")


@dataclass
class RunResult:
    status: str  # done | asked | unverified | max_turns | timeout | stopped | stuck | error
    summary: str = ""
    turns: int = 0
    commands: int = 0
    timings: list[ActionTiming] = field(default_factory=list)
    error: str | None = None
    verified_p: float | None = None  # step_done probability when the model said done
    # Lines the client refused: what it said, so the ending can show it. A refusal that
    # comes back on the ack is the commonest way a person meets one, and it leaves no
    # other trace - nothing was posted, so the trace has no line for it.
    refusals: list[str] = field(default_factory=list)
    # status "error": the provider's name ("openai:gpt-6-luna") when the model
    # call itself failed (bad key, rate limit, network, a reply that could not
    # be read); "" for any other failure.
    failed_model: str = ""


class Printer:
    def __init__(self, clock: SessionClock, out: TextIO | None = None):
        self.clock = clock
        self.out = out or sys.stdout

    def __call__(self, msg: str) -> None:
        self.out.write(f"[{self.clock.now():7.3f}] {msg}\n")
        self.out.flush()

    def raw(self, msg: str) -> None:
        self.out.write(msg + "\n")
        self.out.flush()


def _mono_to_session(clock: SessionClock, mono: float | None) -> float | None:
    return None if mono is None else clock.from_mono(mono)


class FrameSource(Protocol):
    def latest(self, n: int = 1) -> list[Frame]: ...
    def newest(self) -> Frame | None: ...
    async def wait_first(self, timeout: float = 5) -> Frame | None: ...
    async def wait_change_after(self, t: float, timeout: float, client_t: float | None = None) -> Frame | None: ...


class CommandSink(Protocol):
    held: HeldState
    killswitch: KillSwitch

    async def execute(self, cmd: Command, frame: Frame | None) -> ExecResult: ...
    def release_all(self) -> list[OSEvent]: ...


def timing_table(timings: list[ActionTiming]) -> str:
    cols = ["observation", "transport", "inference", "line", "dispatch", "app_response", "feedback", "total"]
    short = ["obs", "net", "inf", "line", "disp", "app", "fb", "total"]
    head = f"{'#':>5}  {'command':<34}" + "".join(f"{s:>7}" for s in short)
    rows = [head, "-" * len(head)]
    for t in timings:
        c = t.clocks()
        cells = "".join(f"{'-' if c[k] is None else f'{c[k]:.0f}':>7}" for k in cols)
        cmd = t.command if len(t.command) <= 34 else t.command[:31] + "..."
        rows.append(f"{t.turn}.{t.index:<3}  {cmd:<34}{cells}")
    return "\n".join(rows)
