"""Our own core loop: capture, gate, decide, act, verify - and stop.

The vendored loop is one large object that owns a session, a queue, a model, a
client and a printer. Ours is a small loop over four injected pieces, so each part
can be replaced or tested alone:

    capture  -> frames
    gate     -> whether a frame is worth a decision (engine.gate)
    decide   -> a list of typed decisions for a frame and a task
    execute  -> one outcome per decision, verified

What the loop owns is the part that is easy to get wrong: the budget, the stop
conditions, the refusal accounting, and the trace. It stops on `done`, on a refusal
that cannot be retried, on the step budget, or when the user interrupts; and it never
reports a step as done because a decision was produced - only because the executor
verified it.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, Protocol, Sequence

from .decide import Decision, Refusal
from .gate import ChangeCheck, Frame, needs_decision
from .repair import Repairs
from .settle import FLOOR_MS, INTERVAL_MS, SETTLE_CAP_MS, Settled, settle, settled_after

from drishti.brain import returnrule

from . import naming

# How long a claim is re-checked after the work was sent, before the run ends unverified.
# A page that has just been asked for has not arrived yet, and one extra read is not
# enough: measured on a real desktop the open line reached the sink twice because the
# second verdict was taken before the page had loaded. Six seconds is a few reads at the
# client's one-a-second capture and still inside what a person will wait for a screen.
VERIFY_WINDOW_S = 6.0

MAX_STEPS = 40
MAX_REFUSALS = 3


class ModelTimeout(Exception):
    """The model did not answer inside the bound, so the task ends with a reason.

    Raised by the one place that reads a provider stream, caught by the loop, and
    turned into an ending a person can read. It carries the sentence rather than a
    code: a task that ends because nothing came back has to say so in words the
    person watching the pill can act on.
    """

    def __init__(self, sentence: str, *, waited: float, which: str) -> None:
        super().__init__(sentence)
        self.sentence = sentence
        self.waited = waited
        self.which = which


class ModelFailed(Exception):
    """The model call itself failed: a bad key, a refused request, no network.

    Separate from ModelTimeout because the two are different facts for the person
    reading the ending: nothing came back in time, or the call could not be made at
    all. It carries the model's own name, because "Task failed" with no model named
    leaves someone checking three providers by hand.
    """

    def __init__(self, sentence: str, *, model: str) -> None:
        super().__init__(sentence)
        self.sentence = sentence
        self.model = model


class Capture(Protocol):
    def newest(self) -> Frame | None: ...


@dataclass(frozen=True)
class Turn:
    """What the loop knows about the turn it is asking for.

    The loop is the one place that knows how far a run has got, so the turn
    number and the commands already confirmed come from here rather than from a
    counter in the adapter that would drift the first time a turn is retried.
    """

    turn: int
    max_turns: int
    confirmed: tuple[str, ...] = ()
    held: str = "none"
    feedback: tuple[str, ...] = ()


# A list or a generator: a decider may hand each line over as the model writes it,
# and the loop carries it out before asking for the next one.
Decide = Callable[[Frame, str, Sequence[str], Turn], Iterable[Decision | Refusal]]
Execute = Callable[[Decision], "Outcome"]


@dataclass
class Outcome:
    """What the executor says happened, and whether it verified it."""

    ok: bool
    verified: bool = False
    detail: str = ""
    shown: str | None = None  # what the field held afterwards, when it could be read
    # What undo needs about this line and the screen cannot say: the verb, how many
    # characters it typed, and what the field held on either side of them. Built by the
    # caller that talked to the client, because only it knows the client's limits, and
    # passed through to the journal untouched.
    undo: dict[str, Any] | None = None
    # What the client reported about the line, when it reported anything: a `run`,
    # `read` or `write` line answers with its output, and the output is the result.
    # Carried here because the loop never sees the client's reply - the executor does,
    # and this is how it hands it over. Without the field the note below was always
    # empty, which is how a failing build came back as silence.
    observed: dict[str, Any] = field(default_factory=dict)
    # The safety gate refused this line, rather than the screen or the wire failing it.
    # A refusal like that is never treated as "already done", however often it repeats.
    safety: bool = False
    # Refused before the client saw it, for a reason that is not the gate's: the frame
    # the line was read from was too old, for instance. Recorded on the run, because a
    # line that never reaches the client leaves no other trace.
    refused: bool = False
    # The line reached the client and it accepted it. That is not the same fact as
    # "verified": an acknowledgement says the input was posted, not that anything on
    # screen changed. `counts` needs the effect; `sent` is what says a line went out,
    # and the endings that ask "did this run do anything at all" ask this, not counts.
    sent: bool = False
    # The line did not work, and the failure is one the planner can route around: the
    # screen moved under the plan, the control it named is gone. Decided where the
    # failure is known rather than guessed at afterwards, so the reason travels with
    # the result that produced it. `note` is the one line the planner reads next turn.
    replan: bool = False
    note: str = ""
    # Input was sent but its result was unreadable. This is not a retryable failure.
    readback_unreadable: bool = False
    # What the application itself said about the effect, in words: the field holds the
    # text, the control changed afterwards. Empty when nothing of the control was read,
    # which is the ordinary case for a pixel click and is not a failure - it only means
    # this line has no witness and has to be judged by the screen like every other.
    #
    # It is a sentence and not a bool on purpose: a witness is evidence a person can
    # check, and a bare `True` invites a caller to claim one it never read. Nothing sets
    # this except a read of the control that came back and agreed.
    witness: str = ""
    # The line reached the client and no answer came back before the bound. It may have
    # run, so it is neither a failure to route around (routing around it sends it again)
    # nor a step that did not happen. Upstream 6a7010af, where the same distinction is
    # `sent_without_acknowledgement`.
    unacknowledged: bool = False

    def __post_init__(self) -> None:
        # Something verified the line, so the line went out: a caller that reports an
        # effect without saying "sent" is not claiming the impossible, and reading it
        # as unsent would make every verified step look like a plan.
        if self.verified and not self.sent:
            self.sent = True

    @property
    def counts(self) -> bool:
        """A step only counts when it worked and was checked."""
        return self.ok and self.verified


@dataclass(frozen=True)
class Step:
    """One line of the trace."""

    index: int
    summary: str
    ok: bool
    verified: bool
    detail: str = ""
    # What a `type` actually put in the field, and what the field showed afterwards
    # when the client could read it back. The done check compares these against the
    # literal the person asked for.
    typed: str | None = None
    shown: str | None = None
    # The line reached the client. Separate from `verified`, which needs an observed
    # effect: a step can be sent and unverified, and that is the ordinary case for an
    # action nothing watched.
    sent: bool = False
    # The line as the model wrote it, so a repeat of a step that already worked can be
    # told apart from a first attempt that failed.
    raw: str = ""

    def line(self) -> str:
        # "sent" is its own word: the client took the line, and nothing has shown that
        # it worked. Calling that "ok" is how an acknowledgement came to read as a
        # result in the trace.
        if self.counts:
            mark = "ok"
        elif self.sent:
            mark = "sent"
        elif self.ok:
            mark = "unverified"
        else:
            mark = "failed"
        return f"{self.index}. {self.summary} [{mark}]" + (f" - {self.detail}" if self.detail else "")

    @property
    def counts(self) -> bool:
        return self.ok and self.verified


@dataclass
class Run:
    """A whole turn: the task, the trace, why it stopped."""

    task: str = ""
    steps: list[Step] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    # Every command that went to the sink, in order, so the next turn can say
    # what was already confirmed and the model does not repeat it.
    confirmed: list[str] = field(default_factory=list)
    stopped: str = "budget"
    done_summary: str = ""
    # Why the run stopped, when the reason is more than the label.
    detail: str = ""
    # What the application itself said about the last action's effect, in words: the
    # field holds the text, the control changed afterwards. Empty when nothing of the
    # control was read, which is the ordinary case for a pixel click and is not a
    # failure. The done gate prefers it to a picture, and it is what keeps a task that
    # did the work from ending unverified because the screen happened not to move.
    witness: str = ""
    # How many times a done was refused because the effect did not match the ask.
    unverified_dones: int = 0
    # How many times a done was refused because the last thing that happened was typing
    # into a field and nothing sent it. One per run: the model is asked to look once, and
    # a model that says it was already sent is believed rather than looped.
    typed_unsent: int = 0
    # How many turns wrote the same actions as the turn before them.
    repeats: int = 0
    # How many times a failed step bought the run another look at the screen instead
    # of ending it (engine.repair). A run that ends having taken none ended with the
    # plan it started with, whatever went wrong.
    repairs: int = 0
    # How many turns the model was actually asked. Not the number of steps: a turn
    # can send four lines, and "stopped after 4 turns" when it was one turn is a
    # number a person cannot check and should not have to.
    turns: int = 0
    # How many times the model was told, in words, that the screen did not change
    # after its input. A run that ends having told it zero times ended without the
    # one piece of feedback that could have changed its route.
    told_nothing_changed: int = 0
    # How many lines aimed at a control by its name, and how many at a pixel. Counted
    # as they are handed to the executor, refusals included, so a run carries the two
    # numbers its journal is written from instead of leaving a reader to parse lines.
    named_lines: int = 0
    pixel_lines: int = 0
    # Lines the gate or the frame check refused before they reached the client, with
    # the reason. A refusal that is not on the run is a refusal nobody can see: the
    # history would show a task that failed for no stated cause.
    refusals: list[str] = field(default_factory=list)
    # The model's name when the model call itself failed.
    model: str = ""

    @property
    def finished(self) -> bool:
        return self.stopped == "done"

    @property
    def verified_steps(self) -> int:
        return sum(1 for step in self.steps if step.counts)

    def render(self) -> str:
        head = f"{self.task or 'task'}: {self.stopped}"
        if self.repairs:
            head += f", after {self.repairs} repair{'s' if self.repairs != 1 else ''}"
        lines = [head, *[step.line() for step in self.steps]]
        if self.named_lines or self.pixel_lines:
            # How the run aimed, in the same two words the journal uses. A run that
            # printed only its steps left a reader to count `#N` against coordinates.
            # Before the summary, because the summary is the last thing read.
            lines.append(f"aim: {self.named_lines} by name, {self.pixel_lines} by pixel")
        if self.done_summary:
            lines.append(f"done: {self.done_summary}")
        return "\n".join(lines)


TYPING_VERBS = frozenset({"type", "el_type"})


def _replan_sentence(line: str, detail: str) -> str:
    """The one line the planner reads when a result says to look again, and named no words."""
    named = _named([line]) if line else "that line"
    return f"{named} did not work ({detail}). Look at the screen again and choose another route."


# The verbs that say where the pointer is when they run, and the ones that act
# wherever the pointer was left. A repeat is keyed on the line *and* the place it
# lands: the same `press return` after a click somewhere else is a different
# action, and a guard that read the line alone called that a repeat.
POINTING_VERBS = frozenset({"click", "double", "move", "drag", "scroll"})

# How many times one reply may write the same pointer line before the rest of that reply
# is refused. A reply is one model call, so the same click eight times inside it is not a
# retry across turns - it is a burst that will press one control eight times on a screen
# that has not moved. Keys and typing are exempt: their effect can be invisible, and a
# line of text typed twice is how a field is corrected.
SAME_LINE_LIMIT = 8
BURST_VERBS = POINTING_VERBS | {"el_press", "open"}
PRESSING_VERBS = frozenset({"press", "hold", "release", "type", "el_type", "el_press"})


def landing_of(decision: Any, pointer: tuple[int, int] | None) -> tuple[int, int] | None:
    """Where this line will land: its own point, or the pointer as it was left."""
    verb = getattr(decision, "verb", "")
    if verb in POINTING_VERBS:
        return int(getattr(decision, "x", 0) or 0), int(getattr(decision, "y", 0) or 0)
    if verb in PRESSING_VERBS:
        return pointer
    return None


def action_key(decision: Any, pointer: tuple[int, int] | None) -> str:
    """What makes this the same action as an earlier line: the line, and where it lands."""
    raw = getattr(decision, "raw", "") or ""
    if not raw:
        summary = getattr(decision, "summary", None)
        raw = summary() if callable(summary) else ""
    land = landing_of(decision, pointer)
    return raw if land is None else f"{raw} @{land[0]},{land[1]}"


def _named_line(decision: Any, control_of: Callable[[Any], str | None] | None) -> str:
    """The line as the next turn is told about it: what it said, and what it acted on.

    "press #5" alone tells the model nothing about which control that was, so a second
    turn cannot tell a repeat of the same press from a press on the button beside it.
    The control is resolved by the same lookup the adapter presses with, so the history
    and the press cannot disagree. When nothing can name it, the line stands alone.
    """
    line = str(decision.raw or decision.summary())
    if control_of is None:
        return line
    try:
        control = str(control_of(decision) or "")
    except Exception:  # a lookup that cannot answer does not cost the history its line
        return line
    return f"{line} ({control})" if control else line


def repeat_key(decision: Any, pointer: tuple[int, int] | None, control: str | None) -> str:
    """What makes this the same action as an earlier line, keyed on the thing acted on.

    A guard keyed on the spelling of a line sees a coordinate click and the named press
    it becomes as two actions. Measured on 20 December 2026, in the packaged exe against
    a real Notepad: `click 640 360` went out, the adapter resolved it to the button the
    table numbers and pressed `el_press #1`, the answer said it landed, and the model -
    told it landed - wrote `el_press #1` next. The guard held `click 640 360 @640,360`
    and was shown `el_press #1`, so it saw a new action and let it through. Three click
    lines, three presses, and step 12 failed on `the click landed 3 times for 3 click
    lines`. The count going 2 -> 3 was the earlier fixes working: a fresh read that
    confirms the press makes the model keep going, where a stale table ended the run
    sooner. A better witness made the repeat worse because the guard could not see it.

    So the key is the control when the line acts on one, and the line and its landing
    point otherwise. `control` is resolved by the same lookup the adapter presses with,
    passed in rather than reimplemented here: one function decides which control a
    coordinate click becomes, and the guard keys on that decision, so the two cannot
    disagree. The guard also has to REMEMBER the click it keyed: the list it checks was
    filled from pressing verbs alone, and `click` is a pointing verb, so the click that
    became a press left nothing behind to compare against.

    Identity, not time. A press that failed on a different control is a different key, so
    a retry the person needs still goes out - the guard already only remembers presses
    that were sent. A window around the landing point would refuse those instead.
    """
    if control:
        return f"control {control}"
    if getattr(decision, "on_element", False):
        return getattr(decision, "raw", "")
    return action_key(decision, pointer)


_QUOTED = re.compile(r'"[^"]*"')


# How much of a command's output or a file's contents the model is shown. Enough for a
# stack trace or the head of a file, far short of a turn's budget: a file can be a
# megabyte and the model reads a few lines of it.
MAX_OUTPUT_CHARS = 1_200
MAX_FILE_CHARS = 1_500


def output_note(verb: str, observed: Any) -> str:
    """What a command or a file said, in the one line the model reads next turn.

    A command that exits non-zero is a real answer and is reported as one: the exit
    code, then whatever it printed. Silence here is what makes an agent run a failing
    build and report the task done.
    """
    if not isinstance(observed, dict) or not observed:
        return ""
    if verb == "run":
        code = observed.get("exit_code")
        out = str(observed.get("stdout") or "").strip()
        err = str(observed.get("stderr") or "").strip()
        said = "it exited 0" if code == 0 else f"it exited {code}"
        if out:
            said += f"; stdout: {out[:MAX_OUTPUT_CHARS]}"
        if err:
            said += f"; stderr: {err[:MAX_OUTPUT_CHARS]}"
        return f"run: {said}"
    if verb == "read":
        text = str(observed.get("text") or "")
        size = observed.get("bytes", len(text))
        if not text:
            return f"read: the file is empty ({size} bytes)"
        more = " (cut off)" if observed.get("truncated") else ""
        return f"read: {size} bytes{more}: {text[:MAX_FILE_CHARS]}"
    if verb == "write":
        return f"write: {observed.get('bytes', 0)} bytes written"
    if verb == "clipboard":
        text = str(observed.get("text") or "")
        if not text:
            return ""
        return f"clipboard: {observed.get('bytes', len(text))} bytes: {text[:MAX_FILE_CHARS]}"
    return ""


def _names_an_app(text: str) -> bool:
    """Whether an `open` line names an application, rather than a link or a document.

    A link opens whatever is registered for it and a document opens in whatever owns its
    type; neither says which app will come to the front, so neither is waited for.
    """
    value = (text or "").strip().strip('"')
    if not value or "://" in value or value.lower().startswith("www."):
        return False
    tail = value.replace("\\", "/").rsplit("/", 1)[-1]
    return "." not in tail or tail.lower().endswith(".exe")


def _same_app(named: str, front: str) -> bool:
    """Whether the window in front is the app an `open` line named.

    A line names an app by its path, its executable or its name; a window names it the way
    the app titles itself. One containing the other holds for all three, and it is not a
    guess about a title that does not match at all: that app expires the wait and is
    logged.
    """
    if not front or len(front.strip()) < 2:
        return False
    want = named.strip().strip('"').replace("\\", "/").rsplit("/", 1)[-1].lower()
    if want.endswith(".exe"):
        want = want[:-4]
    have = front.strip().lower()
    return bool(want) and (want in have or have in want)


def _named(keys: Iterable[str]) -> str:
    """The repeated actions as a person may read them.

    A typed line is named without its text: the text can be a password, and this
    sentence is shown in the pill and kept in the history. Only the line and where
    it landed are named; the words are withheld.
    """
    named = []
    for key in keys:
        line = key.split(" @", 1)[0]
        if line.split(" ", 1)[0] in TYPING_VERBS:
            line = _QUOTED.sub('"[text withheld]"', line)
        named.append(line)
    return "; ".join(named[:4]) + (" ..." if len(named) > 4 else "")


def screen_says(frame: Frame | None) -> str:
    """What a frame says about itself, for a journal line.

    Enough to tell a click that opened a window from one that landed on nothing,
    without keeping the picture: the client's own sequence number, how many windows
    the app had, and how much of the screen it said changed.
    """
    if frame is None:
        return ""
    rect = frame.changed
    return f"seq={frame.seq} windows={frame.windows} changed={'none' if rect == [] else rect}"


def _same_frame(a: Any, b: Any) -> bool:
    """Whether two reads are the same screen: the same frame, or the same sequence.

    Frames carry bytes, so comparing them by value would copy a screenshot per read.
    The sequence number is the client's own order, and two reads with the same one are
    the same frame however many times it is read.
    """
    if a is b:
        return True
    seq_a, seq_b = getattr(a, "seq", None), getattr(b, "seq", None)
    return seq_a is not None and seq_a == seq_b


def describe_change(before: Frame | None, after: Frame) -> str:
    """What changed between the frame an action was decided on and the settled one.

    Only what can be measured: a window count, the size of the capture, and the area
    the client says changed. A description that guessed at the content would be a
    model's job, and this is the sentence that saves the model a guess.
    """
    if before is None:
        return "the screen changed"
    if before.width != after.width or before.height != after.height:
        return "the captured area changed size"
    was, now = before.windows, after.windows
    if isinstance(was, int) and isinstance(now, int) and was != now:
        if now > was:
            return "a window appeared"
        return "a window closed"
    rect = after.changed
    if rect and len(rect) == 4 and after.width > 0 and after.height > 0:
        share = 100.0 * float(rect[2] * rect[3]) / float(after.width * after.height)
        return f"the changed region covers {share:.1f}% of the screen"
    return "the screen changed"


def nothing_changed(line: str) -> str:
    """What the model is told when the screen did not react to its last input.

    Three things, and each one is there because its absence cost a run: what was
    measured, that the same input must not be sent again, and that this is not a
    success. A typed line is named without its text, because this sentence is kept in
    the trace and the text can be a password.
    """
    named = _named([line]) if line else "your last action"
    return (
        f"Nothing visibly changed after {named}. Do not send the same input again, and do not "
        "treat it as done: either it did not land, or what it did is not on screen yet. "
        "Try a different route, or say done only if the screen already shows the result."
    )


def _as_change(value: Any) -> ChangeCheck:
    """A change check's answer, whichever shape the caller hands over.

    The engine's own check answers a ChangeCheck, which carries the reason. A caller
    that answers a bare True, False or None keeps the meaning it always had: None is
    "nothing could tell", and it is named as an unreadable screen because a caller
    that says nothing about the state has told us nothing about the screen either.
    """
    if isinstance(value, ChangeCheck):
        return value
    if value is None:
        return ChangeCheck(
            None,
            "unreadable",
            "I could not read the screen, so I did not mark it done",
            "I could not read the screen, so I cannot say it worked",
        )
    if value:
        return ChangeCheck(True, "changed", "the screen changed")
    return ChangeCheck(
        False,
        "unchanged",
        "the screen did not change",
        "the screen did not change, so I cannot say it worked",
    )


def unverified_typing(task: str, steps: list[Step]) -> str | None:
    """Why the typed text does not match what was asked, or None when it does.

    None also when the person gave no literal: there is nothing to compare, and a
    check that fires on absence would break the ordinary case.
    """
    from .textcheck import requested_text, typed_as_asked

    wanted = requested_text(task)
    if wanted is None:
        return None
    # Paired with the field's own value, when the client read one back. The typed
    # text is the model's claim about its own line; the field is what happened. A
    # step whose field showed something else does not answer for a step whose field
    # showed the text, so the pairing is kept rather than the texts compared alone.
    pairs = [(step.typed, step.shown) for step in steps if step.typed is not None]
    if not pairs:
        return f"nothing was typed, and the request was to type {wanted!r}"
    for text, shown in pairs:
        if typed_as_asked(wanted, text, shown):
            return None
    return f"typed {pairs[-1][0]!r} but the request was {wanted!r}"


def typed_not_sent(steps: list[Step]) -> str | None:
    """Why the last thing that happened was typing nobody sent, or None.

    A model that types into a box and then says done has finished the typing, not the
    task. A search field, a message box and a form are all sent by a key or a button, and
    a field holding the text is the screen looking right while the task is not done - the
    failure this loop's own journal keeps recording. So the done is not accepted on the
    first claim; the model is asked to look again, once.

    None when nothing was typed, when something was sent after the typing, and when the
    text was already sent by something this run did not do.
    """
    last_typed = None
    for index, step in enumerate(steps):
        if step.typed is not None:
            last_typed = index
    if last_typed is None:
        return None
    for step in steps[last_typed + 1 :]:
        if step.sent and step.typed is None:
            return None
    typed = steps[last_typed].typed or ""
    return (
        f"the last thing that happened was typing {typed!r} into a field and nothing sent it: "
        "no key was pressed and nothing was clicked after it"
    )


class EngineLoop:
    """The loop itself: no model, no client, no window - those are injected."""

    def __init__(
        self,
        *,
        capture: Capture,
        decide: Decide,
        execute: Execute,
        control_of: Callable[[Any], str | None] | None = None,
        focus_role: Callable[[], str | None] | None = None,
        secure_field: Callable[[], bool] | None = None,
        min_area: float = 0.004,
        max_steps: int = MAX_STEPS,
        max_refusals: int = MAX_REFUSALS,
        frontmost: Callable[[], str | None] | None = None,
        log: Callable[[str], None] | None = None,
        max_unverified_dones: int = 2,
        verify_window_s: float = VERIFY_WINDOW_S,
        changed: Callable[[], bool | None] | None = None,
        verify: Callable[[str], float | None] | None = None,
        done_threshold: float = 0.5,
        still_wait: float = 0.0,
        tree: Callable[[], Any] | None = None,
        max_still: int = 1,
        max_repairs: int = 2,
        journal: Callable[[dict[str, Any]], None] | None = None,
        briefing: str = "",
        plan_driven: bool = False,
    ) -> None:
        self.capture = capture
        self.decide = decide
        # Whether the lines this run carries are a plan a person approved, rather than a
        # model's answers. It changes one thing: a step that does not work ends the run
        # instead of asking for another plan, because a step that is not in the plan has
        # not been approved (see the failure path in `run`).
        self.plan_driven = plan_driven
        self.execute = execute
        # Which control a line will act on, as its identity, or None when the line acts
        # on a point rather than a control. Supplied by the adapter so the repeat guard
        # keys on the same resolution the press uses (see `repeat_key`).
        self.control_of = control_of
        # The role of the element the client says has focus, or None when nothing can be
        # named. Read only for a press of Return: the rule for what Return does needs to
        # know whether the field owns its own submit (brain/returnrule.py). A caller that
        # supplies nothing keeps the old behaviour for every line but Return, which is
        # then treated as "nothing can be named" - the safe direction.
        self.focus_role = focus_role
        # Whether the screen this turn was shown carries a password or one-time-code
        # field. Read only for a press of Return: a combo box on such a screen is an
        # autocomplete in a form that signs in or pays, and does not count as a submit.
        self.secure_field = secure_field
        # Whether the screen has changed since the last action, as the caller can
        # see it: True, False, or None when it cannot tell (no newer frame arrived).
        # None is not a pass and not a change - a done on an unreadable screen ends
        # unverified, which is what the shipped loop does with no verdict too. When
        # the caller supplies nothing the check does not run, which is the old
        # behaviour and is why every loop test that predates this still passes.
        self.changed = changed
        # The done verdict: a probability that the screen supports the claim, or None
        # when nothing could judge it. None is unverified, never a pass - a missing
        # verdict is not evidence that the work happened. The threshold is the shipped
        # loop's own (0.5): below it the done goes back to the model.
        self.verify = verify
        self.done_threshold = float(done_threshold)
        self.min_area = min_area
        self.max_steps = max(1, max_steps)
        self.max_refusals = max(1, max_refusals)
        # The app the client reports in front, when the caller can read it. The settle
        # wait is about pixels; this is what lets a run that just opened an app wait for
        # that app rather than for the screen it left behind.
        self.frontmost = frontmost
        # One line on the stderr the brain keeps as a log, for a wait that expired: a run
        # that went on without what it was waiting for has to say so where a person can
        # read it afterwards.
        self.log = log
        # A model that says done twice without doing the work is not going to do it
        # on the third try, and a loop that keeps asking is a hang with extra steps.
        self.max_unverified_dones = max(1, max_unverified_dones)
        self.verify_window_s = max(0.0, float(verify_window_s))
        # How many turns in a row may write the same actions before the run is stuck.
        # Two: the first repeat runs and the model is told, and the third identical
        # turn is skipped. It is a turn count, not a line count, because a repeat is
        # the model saying the same thing again, and a person repeating a click on a
        # wizard's Next is one action per turn either way.
        self.max_repeats = 1
        # How long to wait for the screen to change before spending a turn on
        # "nothing moved". A screen that has not changed yet is ordinary: a window
        # opening, a page loading, an app redrawing a second later. Zero is the old
        # behaviour (look once, spend the turn), which is why every loop test that
        # predates this still passes; the adapter passes the session's own response
        # window, so a real run waits rather than concluding.
        self.still_wait = max(0.0, float(still_wait))
        # A second reader for the settle wait: the controls on screen, when the caller
        # has them. Pixels can stop while a window is still filling itself in, and a
        # wait that watches only the frame calls that settled. None is what a caller
        # without such a tree passes, and then this changes nothing.
        self.tree = tree
        # How many times a run may tell the model "nothing visibly changed" and ask
        # again. One: a second telling is a model pressing the same dead button, and
        # the run ends with the ending it printed before this existed.
        self.max_still_turns = max(0, int(max_still))
        # How many failed steps may buy the run another look at the screen instead of
        # ending it. The book answers for itself which failures are worth a look: a
        # refusal from our own rules and a wire failure never are, and neither is a
        # failure nobody has named.
        self.repairs = Repairs(budget=max(0, int(max_repairs)))
        # Where each action is written down, when the caller has somewhere to keep it.
        # The loop hands over the fields and never touches a file: a journal the loop
        # wrote itself could not be tested without one, and the session is the side
        # that knows where the person's runs live.
        self.journal = journal
        # What the caller knows before the first turn: a task that was handed back
        # carries what already ran and what changed while the person had the machine.
        # It goes in as the first thing the model reads, which is the same channel the
        # loop uses for every other correction, and it is empty for an ordinary run.
        self.briefing = briefing
        # The settle that produced the frame the model is about to see, when the loop
        # had to wait for one. Kept so the difference can be handed back as feedback.
        self.last_settle: Settled | None = None
        # The app an `open` line named in the turn that just ran, until the next turn has
        # waited for it. None means the last turn opened nothing.
        self._opened: str | None = None
        self._interrupted: str = ""

    def _settled_same(self, a: Frame, b: Frame) -> bool:
        """Whether two reads are the same screen, by the gate's own rule.

        The same frame read twice is settled. So is a screen whose second read shows
        nothing that matters moved: a caret blinking or a clock ticking is a live
        desktop, not a redraw, and waiting for the pixels to stop would burn the whole
        window on every turn. A frame that says nothing about what changed cannot be
        compared this way, and then only the frame itself counts.
        """
        if _same_frame(a, b):
            return True
        return not needs_decision(b, a, min_area=self.min_area)

    def _read_tree(self) -> Any:
        """The controls on screen, for the settle wait, or None when there are none."""
        if self.tree is None:
            return None
        try:
            return self.tree()
        except Exception:
            # A tree that cannot be read is silence about it, not a reason to stop
            # waiting on the screen: the frame pair still decides.
            return None

    def _read_after_action(self) -> Frame | None:
        """The screen after an action: read until it stops moving, then hand it over.

        This is the wait the loop does between a line going out and the model looking
        again. It is one wait, not two: the same response window as the done check, the
        same reader, and the frame it settles on is the frame the model is shown. With
        no window (a scripted loop, a harness) it reads once, as it always did.
        """
        if self.still_wait <= 0.0:
            return self.capture.newest()
        settled = settle(
            self.capture.newest,
            also=self._read_tree,
            same=self._settled_same,
            floor_ms=FLOOR_MS,
            cap_ms=min(int(self.still_wait * 1000), SETTLE_CAP_MS),
            interval_ms=INTERVAL_MS,
        )
        if settled.value is None:
            return None
        if settled.reason != "nothing":
            self.last_settle = settled
        value: Frame = settled.value
        return value

    def _verify_over_window(self, claim: str) -> float | None:
        """Ask the verifier again, over a bounded window, for a claim already acted on.

        Each read is a fresh frame, and the best score seen is returned: a page that loads
        on the third read is a done, and one that never loads is the run ending unverified
        rather than the same line being sent a second time.
        """
        if self.verify is None or self.capture is None:
            return None
        end = time.monotonic() + self.verify_window_s
        best: float | None = None
        while True:
            # A frame that has not settled is a reason to wait, not a reason to give up:
            # the searching frame ended unverified after one read because the capture had
            # nothing settled to hand over, so the window was never actually waited.
            frame: Any = None
            try:
                frame = self._read_after_action()
            except Exception:
                frame = None
            if frame is not None:
                try:
                    score = self.verify(claim)
                except Exception:
                    return best
                if score is None:
                    return best
                best = score if best is None else max(best, score)
                if score >= self.done_threshold:
                    return best
            if time.monotonic() >= end:
                return best
            time.sleep(max(0.0, min(0.25, end - time.monotonic())))

    def _wait_then_verify(self, claim: str) -> float | None:
        """Look again after the screen has settled, then judge the same claim once more.

        The verifier judges the screen as it is when it is called, and a page that has
        only just been asked for has not arrived yet. Refusing the done on that reading
        sends the work back to the planner - and a planner told to do the work again does
        it again, which is how one plan line reached the sink twice in the searching
        frame, a wrong click twice on the person's machine. So the loop waits and asks
        once more before it counts a refusal. None means it could not ask again.
        """
        if self.verify is None or self.capture is None:
            return None
        try:
            settled = self._read_after_action()
        except Exception:
            return None
        if settled is None:
            return None
        try:
            return self.verify(claim)
        except Exception:
            return None

    def _wait_for_change(self, base: Frame | None, current: Frame) -> Frame | None:
        """Look again until the screen has stopped moving, or the bound runs out.

        Two reads that agree are what "stopped moving" means here, with a floor so one
        still frame at the start of a redraw cannot pass for a settled screen and the
        caller's own response window as the cap. A screen that never stops - a video, a
        spinner - gives up at the cap and is used as it is, which is what the loop did
        before this existed. The bound is the same window the done check uses, so this
        is not a second wait on top of that one: it replaces the poll that was here.
        """
        if self.still_wait <= 0.0:
            return None
        end = time.monotonic() + self.still_wait
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return None
            settled = settle(
                self.capture.newest,
                also=self._read_tree,
                same=self._settled_same,
                floor_ms=min(FLOOR_MS, max(1, int(left * 250))),
                cap_ms=min(int(left * 1000), SETTLE_CAP_MS),
                interval_ms=INTERVAL_MS,
            )
            frame: Frame | None = settled.value
            if frame is None:
                return None
            if frame is not current and needs_decision(frame, base, min_area=self.min_area):
                self.last_settle = settled
                return frame
            if not settled.stable:
                # Still moving when the window ran out: there is no settled screen to
                # hand over, and the caller's ending says so.
                return None

    def _wait_for_app(self, named: str, frame: Frame) -> Frame | None:
        """Wait for the app an `open` line started to be the app in front.

        The settle wait is about pixels, and a window that has not appeared yet leaves the
        screen still: a settled frame can be the frame from before the app came up. This
        waits for the name the line gave to be the app the client reports in front, then
        for the screen to settle, inside the same window the caller allowed. It never
        waits for input to be addressed to that app: the client types into whatever has
        focus, and that is a different question this does not answer.

        None means nothing was waited for or the window ran out; the caller goes on with
        the frame it had, and the log says the wait expired.
        """
        if self.frontmost is None or self.still_wait <= 0 or not _names_an_app(named):
            return None
        end = time.monotonic() + self.still_wait
        front = ""
        while True:
            front = self.frontmost() or ""
            if _same_app(named, front):
                left = end - time.monotonic()
                if left <= 0:
                    # The app came up as the window ran out. That is the wait succeeding,
                    # not expiring, and saying it expired is a complaint about the thing
                    # that happened. A macOS runner caught this: the app was in front
                    # after 0.2s and the log still said `app wait expired`.
                    return self.capture.newest()
                settled = settle(
                    self.capture.newest,
                    also=self._read_tree,
                    same=self._settled_same,
                    floor_ms=min(FLOOR_MS, max(1, int(left * 250))),
                    cap_ms=min(int(left * 1000), SETTLE_CAP_MS),
                    interval_ms=INTERVAL_MS,
                )
                return settled.value if settled.value is not None else self.capture.newest()
            if time.monotonic() >= end:
                break
            time.sleep(INTERVAL_MS / 1000)
        if self.log is not None:
            self.log(f"app wait expired: opened {named!r}, the app in front was {front!r} after {self.still_wait:.1f}s")
        return None

    def interrupt(self, reason: str = "user input") -> None:
        """Stop after the current step. A stop is a stop, not a crash."""
        self._interrupted = reason or "user input"

    def run(self, task: str) -> Run:
        run = Run(task=task)
        if self.briefing:
            run.said.append(self.briefing)
        base: Frame | None = None
        # Turns in a row where every line was refused. A run that is going nowhere fails
        # this quickly, and a long run with a refusal in it now and then does not end
        # over one line: the count is of turns that had no line at all that ran.
        refused_turns = 0
        steps = 0
        # The repeat guard's memory: the actions of the last turn that acted, how
        # many turns in a row have repeated them, and where the pointer was left by
        # the last line that moved it.
        prev_actions: tuple[str, ...] = ()
        # The presses this turn has already posted. Measured on the benchmark window: a
        # small model wrote `press #2` six times in ONE turn - one turn, six press lines,
        # 35 s - because the control it pressed changed nothing and nothing told it the
        # press had gone out. On a real form that is six submissions. A press already
        # posted in this turn is not posted again; the turn is told why in words, and a
        # different line that lands on the same control is a different attempt, so it is
        # allowed.
        #
        # WITHIN A TURN ONLY, on purpose: the cross-turn case is the loop's existing
        # still-turn machinery, and widening this to the whole task depends on a press
        # check that can see a fresh control state - which is the engineer's fresh-read
        # fix, not this one. Built on top of a check that reads a stale table, this rule
        # would refuse to retry a press that genuinely failed.
        pressed_this_turn: list[str] = []
        # The controls this task has pressed and read back unchanged. The within-turn list
        # is emptied every turn, which left the case that produced the complaint open: a
        # model that alternates `press Save` with a sentence writes a different turn every
        # time, so no two turns are identical and the turn-level guard never fires -
        # measured on the probe window at `ad57943a`, three presses of a control whose own
        # pixels never changed, over six press turns, stopped only by the model's budget.
        #
        # THE EVIDENCE IS THE CONTROL, NOT THE FRAME. The client redraws its own pill every
        # turn, so the frame changes on a screen where nothing the person cares about moved:
        # a frame-keyed rule would never fire in the product while passing a test with
        # still frames. The press lane already reads the control before and after
        # (`Outcome.witness`, "the control changed afterwards"), so a press that came back
        # with no change is remembered here and the next press of that control is refused
        # until it does change - a stepper's label increments, so it is allowed; a dead Save
        # button does not, so it is not pressed again.
        unchanged_controls: set[str] = set()
        streak = 0
        pointer: tuple[int, int] | None = None
        # How many turns were skipped because nothing on screen had moved. A run whose
        # turns were all skipped was never asked anything again: the model is not stuck
        # and the budget is not what ended it. The screen did not change, and that is
        # what the ending has to say.
        still = 0
        # How many times the model was told, in words, that the screen had not
        # changed since its last input. Once is enough to change its route; a model
        # that needs telling twice is a model that will keep pressing the same dead
        # button, and the run ends with the sentence it printed before this existed.
        told_still = 0
        # The last line that went out, so the sentence about a screen that did not
        # react can name it. Withheld of its text when it was a typing line.
        last_line = ""
        # Whether that line actually reached the client. A line the screen refused was
        # never sent, so the screen cannot be blamed for not reacting to it, and the
        # sentence about a still screen would be about an input that never left.
        last_sent = False
        turns = 0
        still_turn = False
        acted_last_turn = False
        while turns < self.max_steps:
            still_turn = False
            if self._interrupted:
                run.stopped = f"interrupted ({self._interrupted})"
                return run
            frame = self._read_after_action() if acted_last_turn else self.capture.newest()
            if frame is None:
                run.stopped = "no frame"
                return run
            if self._opened is not None:
                # The last turn opened an app. The screen settling is not the same fact as
                # the app being there: a window that has not appeared yet leaves the pixels
                # still, and the next turn would be decided on the screen from before it
                # came up.
                frame = self._wait_for_app(self._opened, frame) or frame
                self._opened = None
            if not needs_decision(frame, base, min_area=self.min_area):
                # Nothing that matters moved. Look again before concluding: wait,
                # bounded, for the ring to hand over a frame that did change. A
                # skipped turn is not a turn spent - a person watching a slow window
                # should see the work continue, not the task die at six - and a screen
                # that genuinely never changes still ends with the sentence below.
                changed_frame = self._wait_for_change(base, frame)
                if changed_frame is None:
                    if not last_sent:
                        # Nothing went out, so nothing on the screen could have reacted
                        # to it: "nothing visibly changed" would blame the screen for a
                        # line that never left. What failed is already in words, and
                        # this turn is spent on the route that replaces it.
                        still += 1
                        still_turn = True
                    elif told_still < self.max_still_turns:
                        # The cheapest verification there is: say what was measured, in
                        # words, and let the model choose another route. The line it
                        # sent may have landed somewhere the screen does not show, or
                        # not at all; either way the model must not repeat it and must
                        # not take it as done. This turn is asked on the same frame it
                        # just failed to move, and a repeat inside it is skipped.
                        told_still += 1
                        run.said.append(nothing_changed(last_line))
                        run.told_nothing_changed += 1
                        still += 1
                        still_turn = True
                    else:
                        run.stopped = "no change in the turn budget"
                        run.detail = (
                            "the screen did not change after the last action, so the model was not asked "
                            f"again in {self.max_steps} turns"
                        )
                        return run
                else:
                    frame = changed_frame
                    still += 1
                    still_turn = False
            if self.last_settle is not None:
                # The loop waited for the screen to stop moving before this turn. What
                # the model is looking at now is that settled screen, and the difference
                # from the frame its last action was decided on is handed over in words:
                # it would otherwise have to guess what changed between two pictures.
                if needs_decision(frame, base, min_area=self.min_area):
                    run.said.append(
                        settled_after(self.last_settle)
                        + ", and "
                        + describe_change(base, frame)
                        + ". That is what you are looking at now."
                    )
                self.last_settle = None
            turns += 1
            run.turns = turns
            # The repeat guard decides at the top of the turn, before the model is
            # asked anything and before any `done` in the reply is read: two turns
            # have already written the same actions, and no frame has arrived since
            # they ran, so a third identical turn is stuck however it ends. A stuck
            # decision taken anywhere later can be overtaken by a done with a passing
            # verdict, and the run then reports progress that never happened.
            #
            # A frame that arrived after those actions is the only evidence of
            # progress the loop holds: the same click on a wizard's Next that changed
            # the screen is progress, and the same click that changed nothing is not.
            pressed_this_turn = []
            closed = (streak >= self.max_repeats and frame is base) or (still_turn and bool(prev_actions))
            turn_actions: list[str] = []
            turn = Turn(turn=turns, max_turns=self.max_steps, confirmed=tuple(run.confirmed))
            decisions = self.decide(frame, task, run.said[-3:], turn)
            # A decider may be a list or a generator, and a generator hands each line
            # over as the model writes it. That is the point: the first action runs
            # while the rest of the plan is still coming, which is what the shipped
            # loop does and what this one used to undo by draining the reply first.
            # The wait above decides when a turn starts; this decides when, inside the
            # turn, a line may run - the two do not touch each other.
            # `taken` is what "nothing to do" is counted on, because a generator that
            # yielded nothing is not an empty list and does not look like one.
            taken = 0
            # What this turn was: how many lines it asked for, and how many of those were
            # refused before they ran. A turn with no line that ran is a turn the model
            # spent writing lines nothing would carry out.
            turn_lines = 0
            turn_refused = 0
            # How many times this reply has written each pointer line, and how many of
            # them were refused past the limit. Per reply, not per run: a new turn is a
            # new look at the screen.
            burst_keys: dict[str, list[int]] = {}
            try:
                for decision in decisions:
                    taken += 1
                    if isinstance(decision, Refusal):
                        turn_lines += 1
                        turn_refused += 1
                        steps += 1
                        run.steps.append(Step(steps, decision.summary(), False, False, decision.reason))
                        continue
                    if decision.verb in BURST_VERBS:
                        # Inside one reply the same action is written the same way, so the
                        # line itself is the key here; the cross-turn guard is the one that
                        # has to see through a click becoming a named press (repeat_key).
                        burst_key = decision.raw or decision.summary()
                        burst = burst_keys.get(burst_key)
                        if burst is None:
                            burst = burst_keys[burst_key] = [0, 0]
                        burst[0] += 1
                        if burst[0] > SAME_LINE_LIMIT:
                            burst[1] += 1
                            reason = (
                                f"the same action was already written {SAME_LINE_LIMIT} times in this reply "
                                f"({decision.summary()}), so the rest of it was refused: the screen has not "
                                "moved, and a ninth press is not a retry"
                            )
                            steps += 1
                            run.steps.append(Step(steps, decision.summary(), False, False, reason))
                            run.said.append(reason)
                            continue
                    if decision.verb == "press" and "return" in decision.keys:
                        # What Return does is decided rather than guessed: pressed where
                        # the focused field owns its own submit, named as a control
                        # otherwise, and honoured as asked when the task said Return.
                        # Refused here, before the line joins this turn's actions, because
                        # a line that was never sent is not an action the screen can be
                        # judged on - and `turn_lines` is left alone, so this is not a
                        # refused turn that ends the run: the planner is told which
                        # control to click and the task carries on by that route.
                        role = self.focus_role() if self.focus_role is not None else None
                        about_return = returnrule.decides(
                            role,
                            explicit=returnrule.says_return(task),
                            secure_field=bool(self.secure_field()) if self.secure_field is not None else False,
                        )
                        if about_return.action == returnrule.NAME_THE_CONTROL:
                            steps += 1
                            run.steps.append(Step(steps, decision.summary(), False, False, about_return.reason))
                            run.said.append(about_return.reason)
                            if self.log is not None:
                                self.log(f"return gated: {about_return.reason}")
                            continue
                        if self.log is not None:
                            # Which of the two happened is in the trace, so a Return that
                            # went out on the user's own words can be told from one the
                            # field allowed.
                            self.log(
                                f"return {'explicit' if about_return.action == returnrule.EXPLICIT else 'allowed'}: "
                                f"{about_return.reason}"
                            )
                    if decision.verb != "done":
                        # Every action this turn, keyed on the line and on where it will
                        # land, so a stroke that starts somewhere else is not the same
                        # action as the one before it.
                        control = self.control_of(decision) if self.control_of is not None else None
                        turn_actions.append(repeat_key(decision, pointer, control))
                        if closed and tuple(turn_actions) == prev_actions[: len(turn_actions)]:
                            run.repeats += 1
                            run.stopped = "stuck"
                            run.detail = (
                                "the screen did not change after this action, and the model asked for it "
                                "again: " + _named(turn_actions)
                                if still_turn
                                else "skipped a third attempt at the same actions: " + _named(turn_actions)
                            )
                            return run
                    if decision.verb == "done":
                        # Kept even when the claim is refused: the person is shown
                        # "Not verified: <what it claimed>", which is only possible if the
                        # claim is on the run.
                        run.done_summary = decision.text
                        mismatch = unverified_typing(task, run.steps)
                        if mismatch is not None:
                            # The work is not what was asked for. Refusing the done is
                            # right, but refusing it and ending there would leave the
                            # person with a half-done task and no chance to fix it, so
                            # the refusal goes back to the model as feedback first. A
                            # model that keeps claiming done without doing it is stopped
                            # rather than looped.
                            run.unverified_dones += 1
                            if run.unverified_dones >= self.max_unverified_dones:
                                run.stopped = "done with unverified text"
                                run.detail = mismatch
                                return run
                            run.said.append(f"Not done: {mismatch}. Do that, then say done.")
                            continue
                        # Typing into a field is not sending it. This is the
                        # commonest false done in this loop's own journal, and it costs
                        # one turn to ask: the model is told what it left out and gets
                        # one chance to say the text was already sent some other way.
                        unsent = typed_not_sent(run.steps)
                        if unsent is not None and run.typed_unsent == 0:
                            run.typed_unsent += 1
                            run.said.append(
                                f"Not done: {unsent}. Send it - press Enter or click the button that "
                                "submits the field - then say done. If it was already sent, say done again."
                            )
                            continue
                        # A task that says it is done without one line having gone
                        # out is a false success, and a false success is worse than
                        # a failure: it makes every other result untrustworthy.
                        # "Sent", not "counted": a line the client accepted went out,
                        # whether or not anything observed its effect. Asking counts
                        # here made a live run's own actions invisible to this check.
                        if not any(step.sent for step in run.steps) and not run.said:
                            run.stopped = "done with nothing sent"
                            return run
                        if run.steps and not any(step.sent for step in run.steps):
                            if any(not step.ok for step in run.steps):
                                # Every line this run tried was refused before it reached
                                # the client. Not "planned", which would claim a plan that
                                # never ran, and not "step failed", which names one line:
                                # the person watched the agent try and saw nothing happen.
                                # The ending says that and carries the refusal that stopped
                                # it, so the history and the run use one word for it.
                                run.stopped = "nothing sent"
                                if not run.steps[-1].detail:
                                    from drishti.failures import row as failure_row

                                    run.detail = failure_row("action_refused").sentence
                                else:
                                    run.detail = run.steps[-1].detail
                                return run
                            # Every line this run sent was planned rather than posted, so
                            # the screen could not have changed because of it. The run
                            # planned what it was asked to plan and was never permitted to
                            # act: that is neither a success nor a failure, and it does not
                            # become done however the screen looks. The change check is not
                            # skipped - it simply cannot be evidence either way here, and
                            # this branch is what the check's answer means in a dry run.
                            run.stopped = "planned"
                            run.detail = "planned and did not act: nothing was sent, so the screen could not change"
                            return run
                        if run.witness:
                            # The screen may not have moved, and the application answered
                            # for its own control: the field holds the text, the control
                            # changed. That is what the app says about itself, and it is
                            # better evidence than a picture of it, so it satisfies the
                            # effect the done turn claims and neither the screen-change
                            # refusal nor the verifier is asked. Narrower than the screen
                            # check, not looser: a witness is a read that came back and
                            # agreed, never the client's acknowledgement of the line.
                            run.done_summary = decision.text
                            run.stopped = "done"
                            run.detail = f"done, confirmed by {run.witness}"
                            return run
                        if still_turn and any(step.sent for step in run.steps):
                            # The screen did not change after the last action, and this is
                            # the turn the model was told so. A done written now is not
                            # supported by anything on screen, whatever the model says:
                            # the gate measured it, and that measurement does not need a
                            # second opinion from a change check or a verifier. Sent, not
                            # counted: what this branch needs is that a line went out, and
                            # the gate is what observed the effect.
                            run.unverified_dones += 1
                            if run.unverified_dones >= self.max_unverified_dones:
                                run.stopped = "done with an unchanged screen"
                                run.detail = (
                                    "the screen did not change after the last action, so I did not mark it done"
                                )
                                return run
                            run.said.append(
                                "Not done: the screen has not changed since your last action. "
                                "Do the work, then say done."
                            )
                            continue
                        if self.changed is not None:
                            moved = _as_change(self.changed())
                            if moved.verdict is None:
                                # Nothing could tell whether the screen changed, and the
                                # sentence says which of the situations it was: no frame
                                # captured after the task arrived within the wait, or one
                                # that arrived and could not be read. Either way it is
                                # unverified, not a pass.
                                run.stopped = (
                                    "done with no newer frame"
                                    if moved.state == "no-newer-frame"
                                    else "done with an unreadable screen"
                                )
                                run.detail = moved.detail
                                return run
                            if moved.verdict is False:
                                if not any(step.sent for step in run.steps):
                                    # Nothing this run sent could have changed the screen:
                                    # a dry run's lines are planned, not posted. The check
                                    # still ran and still answered "the screen did not
                                    # change", which is correct. What changes is the name
                                    # of the outcome, because a run that was never
                                    # permitted to act did not fail and did not succeed -
                                    # it planned. The check is not skipped here; its
                                    # answer is simply not evidence against a claim that
                                    # nothing was allowed to make true.
                                    run.stopped = "planned"
                                    run.detail = (
                                        "planned and did not act: nothing was sent, so the screen could not change"
                                    )
                                    return run
                                # Nothing on screen changed since the last action, so the
                                # claimed effect is not there. Refused with the reason,
                                # and after two refusals the run ends unverified rather
                                # than asking a model that is not going to do it.
                                run.unverified_dones += 1
                                if run.unverified_dones >= self.max_unverified_dones:
                                    run.stopped = "done with an unchanged screen"
                                    run.detail = f"{moved.detail}, so I did not mark it done"
                                    return run
                                run.said.append(
                                    "Not done: the screen has not changed since your last action. "
                                    "Do the work, then say done."
                                )
                                continue
                        if self.verify is not None:
                            verdict = self.verify(decision.text)
                            if verdict is None:
                                # No verdict: nothing could judge the claim. The work may
                                # have happened, but nothing says so, and "nothing says so"
                                # is unverified rather than done.
                                run.stopped = "done with no verdict"
                                run.detail = "I could not check whether the screen shows it, so I did not mark it done"
                                return run
                            if verdict < self.done_threshold and any(step.sent for step in run.steps):
                                # Work was sent and the screen has not caught up. Asking the
                                # planner to do it again is how one open line reached the sink
                                # twice in the searching frame: a planner told to redo it does
                                # it again, and on a person's machine that is a second real
                                # click. So the claim is re-checked over a bounded window, and
                                # a claim that still is not visible ends the run unverified
                                # with a sentence a person accepts.
                                again = self._verify_over_window(decision.text)
                                if again is not None and again >= self.done_threshold:
                                    verdict = again
                                else:
                                    run.stopped = "done with an unverified screen"
                                    run.detail = "the screen does not show it yet, so I did not mark it done"
                                    return run
                            if verdict < self.done_threshold:
                                run.unverified_dones += 1
                                if run.unverified_dones >= self.max_unverified_dones:
                                    run.stopped = "done below the verifier's threshold"
                                    run.detail = "the screen does not show it yet, so I did not mark it done"
                                    return run
                                run.said.append(
                                    f"Not done: the screen scored {verdict:.2f}, so the effect is not there yet. "
                                    "Do the work, then say done."
                                )
                                continue
                        run.done_summary = decision.text
                        run.stopped = "done"
                        return run
                    if decision.verb in ("say", "note"):
                        run.said.append(decision.text)
                        continue
                    # How this line aims, counted before it runs: a line the gate or
                    # the naming rule refuses is still a line the model wrote, and a
                    # count that dropped refusals would report the engine as more
                    # named than it is.
                    aimed = naming.of(decision)
                    if aimed == naming.BY_NAME:
                        run.named_lines += 1
                    elif aimed == naming.BY_PIXEL:
                        run.pixel_lines += 1
                    # The identity of what this line acts on: the control, when it acts
                    # on one, and the line with its landing point when it does not. An
                    # element line's landing point is the control's box, re-read for
                    # every press, and a box that came back a pixel different made the
                    # same `press #2` look like a new action - which is how six identical
                    # presses in one turn were all allowed through. `repeat_key` says why
                    # the control is the key rather than the spelling of the line.
                    control = self.control_of(decision) if self.control_of is not None else None
                    key = repeat_key(decision, pointer, control)
                    # What the guard remembers: a press, or a line that was carried out
                    # as a press on a named control. A coordinate click is a pointing
                    # verb, so it used to leave nothing behind, and the press it became
                    # in the same turn had no earlier key to match.
                    acts_on_a_control = bool(control) or decision.verb in PRESSING_VERBS
                    pressed_and_unchanged = key in unchanged_controls
                    if decision.verb in PRESSING_VERBS and (key in pressed_this_turn or pressed_and_unchanged):
                        # A line this task already ran, with no change since: running it
                        # again is how one press becomes six. Refused here, with its own
                        # sentence, so the transcript says why the task stopped trying.
                        steps += 1
                        run.steps.append(
                            Step(
                                steps,
                                decision.summary(),
                                False,
                                False,
                                "already run in this task and nothing changed, so it was not run again",
                            )
                        )
                        run.said.append(
                            f"Not run again: {decision.summary()} was already done in this task and the "
                            "screen did not change afterwards, so doing it again would repeat it. "
                            "Look at the screen and say what is there, or say done."
                        )
                        continue
                    outcome = self.execute(decision)
                    if acts_on_a_control and outcome.sent:
                        pressed_this_turn.append(key)
                        if outcome.ok and outcome.witness:
                            # The control said it changed, so it may be pressed again.
                            unchanged_controls.discard(key)
                        elif not outcome.ok and not outcome.refused and not outcome.safety:
                            # Posted, and the control read back the same (or could not be
                            # read at all): nothing here says the application received it.
                            unchanged_controls.add(key)
                    # Only a line that went out and was read back can witness anything:
                    # a failed or refused line clears the last one, because the last
                    # thing that proved nothing must not answer for the done turn.
                    run.witness = (
                        str(outcome.witness or "") if outcome.ok and not outcome.refused and not outcome.safety else ""
                    )
                    turn_lines += 1
                    if outcome.refused or outcome.safety:
                        turn_refused += 1
                    if decision.verb == "open" and outcome.ok and outcome.sent:
                        # Kept for the next turn's first frame: that is where the wait for
                        # this app belongs, because the next turn is decided there.
                        self._opened = decision.text or ""
                    run.confirmed.append(_named_line(decision, self.control_of))
                    last_line = decision.raw or decision.summary()
                    last_sent = bool(outcome.sent)
                    acted_last_turn = True
                    steps += 1
                    run.steps.append(
                        Step(
                            steps,
                            decision.summary(),
                            outcome.ok,
                            outcome.verified,
                            outcome.detail,
                            typed=(decision.text or None) if decision.verb in TYPING_VERBS else None,
                            shown=outcome.shown,
                            sent=outcome.sent,
                            raw=decision.raw or "",
                        )
                    )
                    if self.journal is not None:
                        # One line per action, whatever it did: a journal of the
                        # successes answers the wrong question. The action's own
                        # evidence rides along, so undo can read this line later
                        # without asking the model or the screen what it meant.
                        action = {**(outcome.undo or {}), "verb": decision.verb}
                        if decision.verb in TYPING_VERBS:
                            action.update(
                                {
                                    key: outcome.observed[key]
                                    for key in ("read_back", "before_retry_read_back")
                                    if key in outcome.observed
                                }
                            )
                        self.journal(
                            dict(
                                line=last_line,
                                before=screen_says(base),
                                after=screen_says(frame),
                                sent=outcome.sent,
                                verified=outcome.verified,
                                detail=outcome.detail,
                                action=action,
                                by=aimed,
                            )
                        )
                    if outcome.safety or outcome.refused:
                        # Refused before the client ever saw it: by the gate, or by the
                        # frame check. Recorded on the run, because this is the only
                        # place that knows - a line that never reaches the client leaves
                        # no other trace, and history then shows a task that failed for
                        # no stated cause.
                        run.refusals.append(f"{decision.summary()}: {outcome.detail}")
                    if outcome.ok and decision.verb in ("run", "read", "write", "clipboard"):
                        # The output is the result, and it goes back to the model as the
                        # next turn's feedback: a build log has scrolled past by the time
                        # the next screenshot is taken, and the whole reason to read a
                        # file is not having to scroll an editor to see it.
                        said = output_note(decision.verb, outcome.observed)
                        if said:
                            run.said.append(said)
                    if outcome.ok:
                        # The pointer's position comes from what actually ran, not from
                        # what was planned: a line the client refused moved nothing.
                        if decision.verb in ("click", "double", "move"):
                            pointer = (decision.x, decision.y)
                        elif decision.verb == "drag":
                            pointer = (decision.x2, decision.y2)
                    if outcome.readback_unreadable:
                        # The input may already be in the form. Do not invite a planner
                        # retry or carry on into a submit that assumes we checked it.
                        run.stopped = "typing read-back unreadable"
                        run.detail = outcome.detail
                        return run
                    if outcome.ok and not outcome.verified:
                        # The line went out and nothing observed its effect: a dry run's
                        # plan, a task-list note, a rectangle on the overlay, or an action
                        # the client accepted with nothing watching the screen. None of
                        # those counts, and none of them ends the turn - the rest of the
                        # plan still runs, and whether any of it worked is judged at done,
                        # by the change check and the verifier. Ending a run on a step no
                        # one checked would report the acknowledgement as the result.
                        continue
                    if not outcome.counts:
                        # A model that does the work and then does it again is the ordinary
                        # way a person repeats themselves. When this turn is the same actions
                        # as the last one, and the refusal is the screen saying "already in
                        # that state" rather than the gate saying "not this", ending the task
                        # as failed tells the person their work did not happen when it did.
                        # The third identical turn is what ends the run, and it is decided at
                        # the top of the turn, before anything else in it is read.
                        if (
                            not outcome.safety
                            and turn_actions
                            and tuple(turn_actions) == prev_actions[: len(turn_actions)]
                        ):
                            run.said.append(
                                f"That line was already done earlier in this task and it did not work "
                                f"this time ({outcome.detail}). If the work is finished, say done."
                            )
                            continue
                        # A step that did not work ends the turn. The one retry belongs
                        # to `recover`, which has already spent it by now; what is left
                        # to decide is whether the *task* gets another look at the
                        # screen. `repair` owns that question and answers None for the
                        # failures that have to keep ending the run: a refusal from our
                        # own rules, a wire failure, and anything it cannot name. When
                        # it does answer, the rest of this plan is dropped rather than
                        # run - those lines were written on this one having worked -
                        # and the sentence it returns says so in the model's own turn.
                        if self.plan_driven:
                            # The run is the plan a person approved. A step that did not
                            # work needs a step that is not in that plan, and inventing
                            # one is exactly what the approval does not cover: the run
                            # stops here and the sentence says so, rather than the model
                            # being asked to route around it.
                            run.stopped = "the plan's step did not work"
                            run.detail = (
                                "the approved plan's step did not work ("
                                + (outcome.detail or "no detail")
                                + "), and a step that is not in the plan needs your approval"
                            )
                            return run
                        if outcome.replan:
                            # The line's own producer decided this failure is one to
                            # look again after, and said why. Its sentence is used as
                            # it stands: a second opinion composed here would be a
                            # guess about a reason that is already known, and the two
                            # could disagree.
                            run.repairs += 1
                            run.said.append(outcome.note or _replan_sentence(last_line, outcome.detail))
                            break
                        if outcome.unacknowledged:
                            # It went out and nothing came back: the click may have
                            # landed. Every branch below would treat that as a failure -
                            # a replan, a repair, a retry - and each of them sends the
                            # line again, which is how one order becomes two. The run
                            # stops with the one sentence that is true.
                            from drishti.failures import row as failure_row

                            # The step was already recorded above, from the outcome. Its
                            # detail is the wire's own code, which is not a sentence; the
                            # mark stays "sent" because that is what happened.
                            if run.steps:
                                run.steps[-1] = replace(
                                    run.steps[-1], detail="sent, and no answer came back, so it may have run"
                                )
                            run.stopped = "sent, no acknowledgement"
                            run.detail = failure_row("line_sent_no_answer").ending(
                                line=decision.raw or decision.summary()
                            )
                            run.said.append(run.detail)
                            return run
                        verdict = self.repairs.consider(
                            _named([last_line]) if last_line else "",
                            outcome.detail,
                            refused=outcome.refused,
                            safety=outcome.safety,
                        )
                        if verdict is not None:
                            run.repairs += 1
                            if verdict.retry and verdict.wait_s > 0:
                                # The wait belongs to the decision, not to the loop: a
                                # line that did not land gets its look after the time
                                # the verdict says, and a client that is slow is not
                                # asked again inside the same instant.
                                time.sleep(verdict.wait_s)
                            run.said.append(verdict.note or verdict.reason)
                            break
                        # The reason travels with the ending, not only on the step.
                        run.stopped = "step failed"
                        run.detail = outcome.detail
                        return run
            except ModelFailed as exc:
                # The call could not be made: a bad key, a refused request, no network.
                # The ending names the model, because that is the one fact a person
                # needs to fix it.
                run.stopped = "model failed"
                run.detail = exc.sentence
                run.model = exc.model
                return run
            except ModelTimeout as exc:
                # Nothing came back from the model inside the bound. The task ends
                # here with the sentence the person is shown, rather than staying
                # active with no reason - which is what a hung provider call did.
                # Caught around the loop and not around the decider: a decider is a
                # generator that hands each line over as the model writes it, so
                # draining it first (list()) would undo the reason it is one.
                run.stopped = "no answer from the model"
                run.detail = exc.sentence
                return run
            finally:
                # The turn can end in the middle of the reply - a done, a refusal that
                # cannot be retried, a step that failed. Closing the decider there is
                # what closes the provider's stream, instead of leaving a model writing
                # a plan nobody is going to read.
                closer = getattr(decisions, "close", None)
                if callable(closer):
                    closer()
            if turn_lines and turn_refused >= turn_lines:
                refused_turns += 1
                if refused_turns >= self.max_refusals:
                    run.stopped = f"{refused_turns} turns in a row where every line was refused"
                    run.detail = (
                        "the model asked for lines and every one of them was refused before it ran, "
                        f"{refused_turns} turns in a row"
                        + (f"; the last was: {run.refusals[-1]}" if run.refusals else "")
                    )
                    return run
            else:
                refused_turns = 0
            if not taken:
                run.stopped = "nothing to do"
                return run
            if turn_actions and tuple(turn_actions) == prev_actions:
                # The first repeat runs and the model is told; the second repeat is the
                # third identical turn, and `closed` at the top of it is what ends the
                # run. This is the only place the count moves, so the number the ending
                # prints is the number of repeats that actually happened.
                streak += 1
                run.repeats += 1
                run.said.append(
                    "You wrote the same actions as last turn: "
                    + _named(turn_actions)
                    + ". They are already done earlier in this task, and I ran them again. If the work "
                    "is finished, say done. The same actions again will be skipped."
                )
            else:
                streak = 0
            prev_actions = tuple(turn_actions)
            base = frame
        if still and still >= self.max_steps - 1:
            run.stopped = "no change in the turn budget"
            run.detail = (
                f"the screen did not change after the last action, so the model was not asked again "
                f"in {self.max_steps} turns"
            )
            return run
        run.stopped = "budget"
        return run
