"""Our loop behind the vendored loop's shape, so the two can be tried side by side.

The product builds a vendored `Brain` today. This is the same shape - the same
constructor arguments, the same `await run(task)` returning a result with a status -
built on our own gate, parser and loop, so `--engine ours` can run the same tasks and
be compared with the default on a real desktop.

What it deliberately does not do yet, and says so instead of pretending:

* **Element lines are refused.** Our decisions can address an element, but the sink
  below takes the vendored command type, and mapping element ids across that boundary
  needs the element table the turn was shown. Until that is wired, an element line is
  refused with a reason the user can act on, rather than being turned into a
  coordinate click at the wrong place.
* **The trace is ours.** Statuses are mapped to the vendored vocabulary so the two
  results can be compared, and the mapping is written out rather than guessed.

The adapter is a bridge, not a destination: it exists so the loop can be tried, and it
disappears when the sink speaks our types.
"""

from __future__ import annotations

import asyncio
import queue
import sys
import threading
import time

import httpx

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, Iterator, Mapping, Sequence, TypeVar, cast

from drishti.config import DEFAULT_MAX_TURNS
from drishti.failures import row as failure_row
from drishti.redact import redact
from drishti.brain.loop import NO_ACKNOWLEDGEMENT, BrainConfig
from drishti.brain.prompt import compact_system_prompt
from drishti.engine.types import Message

from . import aim
from .decide import Decision, Refusal, parse, safety
from .gate import ChangeCheck, Frame as OurFrame
from .token_budget import OutputBudgetExhausted, TASK_OUTPUT_TOKENS, TaskOutputBudget
from .provenance import Source, untrusted_text
from .frameage import STALE_AFTER_MS, age_ms, captured_s, staleness, verified_s
from .journal import Journal
from .loop import TYPING_VERBS, EngineLoop, ModelFailed, ModelTimeout, Outcome
from .provider.base import ProviderError, images_for
from .provider.errors import ending
from .textcheck import normalise
from .undo import typing_evidence

# The decisions that press a control when they name one. The decision keeps the pixel
# verb ("click", "double") and the client's command is el_press/el_double, so the check
# is keyed on what the decision says. A press is the one action whose effect the control
# itself can show: it goes away, greys out, changes its name or its value. `type` on an
# element is judged by the field's value instead, and `focus` changes nothing a person
# would call the work.
PRESS_VERBS = frozenset({"click", "double"})

# The element lane's press is written `press #N` and parses to verb "press" - the same
# word a key chord uses, which is why it is not in the set above. That exclusion was a
# mistake with a measurable cost: `press #2` is the line the prompt tells the model to
# write, it went to `_execute_on_element`, the control-state check was skipped for it,
# and every element press this product made reported ok without checking anything. An
# element line is always about a control, so "press" belongs in the same check the pixel
# verbs use. Kept as its own name so a caller cannot read it as "press is a pixel verb".
ELEMENT_PRESS_VERBS = PRESS_VERBS | {"press"}


def _takes_text(role: str) -> bool:
    """Whether this kind of control accepts typed text, by our own role table.

    The set is not written here: `structure.elements.ROLE_ACTIONS` already says which
    roles take a `type` action, and a second list would drift from it.
    """
    from drishti.structure.elements import ROLE_ACTIONS

    return "type" in ROLE_ACTIONS.get((role or "").strip(), frozenset())


def _clickable(role: str) -> bool:
    """Whether this kind of control can be pressed, by our own role table.

    The same rule as `_takes_text`, read from the same table: a role the vocabulary
    says can be clicked is a role `click #N` can carry out. A pane, a document, a cell
    and a terminal are not here, which is what keeps a pixel click on one of them a
    legitimate line rather than something to refuse.
    """
    from drishti.structure.elements import ROLE_ACTIONS

    return "click" in ROLE_ACTIONS.get((role or "").strip(), frozenset())


# How often the client photographs the screen. `client/app.py` keeps the same number as
# `CAPTURE_INTERVAL`; it is repeated here because the press check's wait is measured
# against it and a number nobody can see is a number nobody can check.
CLIENT_CAPTURE_INTERVAL_S = 1.0


def done_window_s(configured: Any) -> float:
    """How long the done gate waits for a frame that shows the action's effect.

    Two capture intervals is the smallest wait that cannot be phase-locked against the
    client's one-a-second capture. At the 1.5 s the config asks for, the window holds one
    frame and no margin: a repaint that lands at 0.95 s with the capture at 0.9 s is a
    refused done with no fault anywhere in the product. A configured wait longer than
    that is left alone - this raises the floor, it does not shorten anything.
    """
    asked = float(configured or 0.0)
    return max(asked, 2.0 * CLIENT_CAPTURE_INTERVAL_S)


# How long to watch the pressed control, and how often. A control that acts answers
# within a frame or two; one that does nothing looks the same for ever, and the wait
# must not hold the turn while it does.
#
# The wait is one capture interval and a margin, not a fraction of one: at 0.45 s the
# check could finish before the client had taken the picture that would have shown the
# repaint, and it then reported "the control looks the same" about a frame that did not
# exist yet. The margin is for the capture thread's own scheduling, not for the app.
PRESS_AFTER_WAIT_S = CLIENT_CAPTURE_INTERVAL_S + 0.1
PRESS_AFTER_INTERVAL_S = 0.05

# The shipped loop's own ceiling on a model verdict (brain/loop.py `_decide`, 8 s):
# a decider that does not answer becomes "no verdict", which is unverified.
VERDICT_TIMEOUT_S = 8.0
# A verifier's call that comes back busy, 5xx or timed out is the provider's bad
# minute, not the task's verdict. One retry inside this window, and then the run is
# unverified with the sentence that says the check could not be made - never a guess
# that the work was done.
VERDICT_RETRY_S = 5.0

# How long a model call may take before the task ends with a reason. The first-token
# bound is shorter on purpose: a person watching the pill cannot tell a slow model
# from a dead one, so the wait has to say something before the whole reply is due.
MODEL_CALL_S = 30.0
FIRST_TOKEN_S = 20.0

# What the pill says, in the product's voice, one line per change-check state. The
# user picked these words himself: "I", and every one keeps the trailing clause.
# tests/test_change_states.py pins them, so an unapproved edit fails a test. `detail`
# on the same ChangeCheck stays the diagnostic sentence for the trace.
HUMAN = {
    "no-newer-frame": "I did not see the screen change, so I cannot say it worked",
    "unreadable": "I could not read the screen, so I cannot say it worked",
    "unchanged": "the screen did not change, so I cannot say it worked",
}

# What a coroutine driven through _run hands back.
_T = TypeVar("_T")

# Our stop reason -> the vendored result status, so the two results compare.
STATUS = {
    "done with nothing sent": "error",
    "done": "done",
    # A dry run that planned and was never permitted to act. Not done, because
    # nothing happened; not stopped, because nothing failed.
    "planned": "planned",
    "budget": "max_turns",
    "step failed": "stuck",
    # A run whose every line was refused before it reached the client: the agent
    # tried and nothing was sent. The caller had no word for that - "stuck" names the
    # repeat guard and "planned" claims a plan that never ran - so the word is added
    # rather than borrowed, and the run's own ending and the caller's status agree.
    "nothing sent": "nothing sent",
    "nothing to do": "stuck",
    # The repeat guard's own ending: the same actions ran twice, no frame arrived
    # after them, so the third copy was not sent. A stuck run, with the reason on
    # the result so the history can say what happened.
    "stuck": "stuck",
    # The call itself could not be made. An error, and the ending names the model.
    "model failed": "error",
    "no frame": "error",
    "too many refusals": "stopped",
    # A plan-driven run whose step did not work: the next step is not in the plan the
    # person approved, so the run stops and the question is theirs. "asked" is the
    # product's own word for a task that needs an answer, and the sentence travels in
    # the result's error so the pill and the history both carry it.
    "the plan's step did not work": "asked",
    # The model never answered inside the bound: the task ends, and the sentence in
    # the result's error is what the person is shown. Its own status, because a timeout
    # has its own fix: "say it again with the window open" is advice for a run that was
    # stuck on the screen, and telling a person to redo a step the model never reached
    # is the product blaming the wrong thing.
    "no answer from the model": "timeout",
    # A done the screen does not support, or one nothing could check. Unverified is
    # the product's own word for it, and it reads to the person as "Task ended
    # without verification: <reason>", not as a failure and not as a success.
    "done with an unchanged screen": "unverified",
    "done with an unreadable screen": "unverified",
    "typing read-back unreadable": "unverified",
    # The same answer as the two above, named for the situation that produced it: no
    # frame captured after the task arrived within the wait. Without this line the new
    # stop reason fell through to "error", which tells a person something failed when
    # nothing did.
    "done with no newer frame": "unverified",
    # A still screen that ate the turn budget: nothing changed, so nothing was asked
    # again. Unverified with a reason, not "max_turns" with none.
    "no change in the turn budget": "unverified",
    # The line went out and no answer came back: it may have run. Not an error, because
    # nothing is known to have failed and "error" is what a person reads as "it did not
    # happen, do it again"; not done, because nothing verified it. The sentence in the
    # result carries what is true and the one safe next step: look before asking again.
    "sent, no acknowledgement": "unverified",
    "done with no verdict": "unverified",
    "done below the verifier's threshold": "unverified",
    # The wait-not-replan ending, and the read-back one beside it. Both were missing
    # here when they were added, so both fell through to "error": a run that acted and
    # honestly could not see its effect reached the person as "Task failed", with the
    # next-action line saying nothing here knows one. The searching lane found it in a
    # run (50682691441), which is what this table's own test now prevents.
    "done with an unverified screen": "unverified",
    "done with unverified text": "unverified",
}

# The result status -> what the work memory records. A task that planned and never
# acted, or one that asked a question, is not work that happened: it is kept as a
# failure with its sentence, which is what a reader needs to know about it.
_WORK_STATUS = {
    "done": "done",
    "unverified": "unverified",
    "stopped": "stopped",
}

# Our verbs -> the vendored verb for the sink. Element actions are not here on
# purpose: they need the element table, which this bridge does not carry yet.
# The overlay shapes the client paints. A drawing line changes nothing on the screen, so
# these go out through the same sink as an action but never touch the app.
INK_FOR_SINK = frozenset({"box", "circle", "ellipse", "arrow", "label", "step", "erase", "clear", "answer"})

VERB_FOR_SINK = {
    "move": "move",
    "click": "click",
    "double": "double",
    "drag": "drag",
    "scroll": "scroll",
    "type": "type",
    "press": "press",
    "hold": "hold",
    "release": "release",
    "wait": "wait",
    "open": "open",
    "point": "point",
    "copy": "copy",
    "inspect": "inspect",
}


# Lines the engine can send that change nothing on the screen. They are not
# actions, whatever the client answers, so they never count as verified.
NON_ACTING_VERBS = frozenset({"task", "inspect"})

# Lines whose coordinates were read off a picture, so the picture has to still
# describe the screen when the line goes out. A typed line names no point on the
# screen and is not here.
COORDINATE_VERBS = frozenset({"move", "click", "double", "drag", "scroll", "hold", "release", "ink"})


@dataclass
class Result:
    """The vendored result shape, so a caller cannot tell which engine ran."""

    status: str
    summary: str = ""
    turns: int = 0
    commands: int = 0
    error: str | None = None
    failed_model: str = ""
    # Lines refused before they reached the client, with the reason. A refusal that
    # is not on the result is one the history cannot show.
    refusals: list[str] = field(default_factory=list)


@dataclass
class OurBrain:
    """Our engine, wearing the vendored constructor and the vendored result."""

    provider: Any
    decider: Any
    ring: Any
    executor: Any
    gate: Any
    clock: Any
    tasks: Any = None
    killswitch: Any = None
    config: Any = None
    # The vendored session code reads `brain.cfg` (the recording path and the
    # dry-run checks); our own field is `config`. One alias, set below, so both
    # callers work against either engine.
    cfg: Any = None
    printer: Any = None
    elements: Any = None
    printed: list[str] = field(default_factory=list)
    # Say lines, in order. The session reads this for the follow-up context and
    # for a turn that was only a question, so it lives on the brain and not only
    # in the turn's result.
    said: list[str] = field(default_factory=list)
    # The frame the reply being written is based on, and the session time the last
    # reply started. Set by `_decide`, read by `_execute_traced` before a line is
    # posted: None means no frame has been shown, so no frame can be too old.
    _shown: Any = None
    _screen_planner: threading.local = field(default_factory=threading.local)
    _shown_at: float | None = None
    # The client's own look at the screen, when it has a capture to ask. Called
    # before a coordinate line goes out, so the picture the coordinates came from
    # is checked against the screen at the moment of the action rather than at the
    # moment the model was shown it.
    look: Any = None
    # The session's own ask for a fresh element table, when it has a reader. Called once
    # before a press is checked, so the check reads a table that was walked after the
    # press rather than the one the model was shown. Without it the check is a loop over
    # one value: `elements.latest` is replaced only when the client sends another, so
    # "the control looks the same afterwards" was a sentence about a cache.
    reread_elements: Any = None
    # The person's per-app notes (app_notes.AppNotes), the same object the vendored
    # brain is handed. None means none were sent. It was dropped here for months: the
    # engine that runs by default never read a note anybody wrote, so a preference
    # stated once about one app was silently ignored.
    app_notes: Any = None
    # What this machine has done (workmemory.Memory): the record "do that again" reads
    # and the correction the next task is told about. None means nothing is kept - a
    # test, a bench, a config with no data folder - and every hook below is then a
    # no-op rather than a failure.
    work: Any = None
    # The run in progress: the words, the app, the window, the steps that went out, and
    # the loop's own ending. Filled by `_work_begin` and `_work_step`, read once by
    # `_work_end`, and reset for every run.
    _work_task: str = ""
    _work_app: str = ""
    _work_window: str = ""
    _work_stopped: str = ""
    _work_steps: list[dict[str, Any]] = field(default_factory=list)
    # The model whose call failed, when one did: the ending names it.
    _failed_model: str = ""
    # The element the last line typed into, cleared by any other line: a Return that
    # follows a `type #N` commits that text, and this is the field it commits.
    _typed_element: int | None = None
    _output_budget: TaskOutputBudget = field(init=False)

    def __post_init__(self) -> None:
        if self.cfg is None:
            self.cfg = self.config if self.config is not None else BrainConfig()
        self._output_budget = TaskOutputBudget(int(getattr(self.cfg, "task_output_tokens", TASK_OUTPUT_TOKENS)))
        if self.work is None and str(getattr(self.cfg, "data_dir", "") or "").strip():
            # Built here rather than handed in, so the terminal run and the window keep
            # one memory without either of them having to know about the other.
            from drishti.workmemory import Memory

            self.work = Memory.in_data_dir(str(self.cfg.data_dir))

    # -- the pieces the loop needs -----------------------------------------

    def _gate(self, command: Any, frame: Any) -> str | None:
        """Ask the safety gate about one line. None means it may go.

        Ours answers None: the engine alone does not decide what is safe. A live
        session overrides this with its gate, so a line is never posted without
        the gate having been asked.
        """
        return None

    def _refused(self, command: Any, frame: Any) -> str | None:
        return self._gate(command, frame)

    def _say(self, message: str) -> None:
        safe = redact(message)
        self.printed.append(safe)
        if callable(self.printer):
            self.printer(safe)

    def _journal(self) -> Callable[[dict[str, Any]], None] | None:
        """The action journal, when the session has a folder to keep one in.

        One file per install rather than one per run, so the chain continues across
        runs and a record cannot be lifted out by starting a new file. A folder that
        cannot be read is not a reason to refuse the task - the journal is a record of
        the work, not a condition of it - so this leaves the journal off instead.
        """
        folder = str(getattr(self.cfg, "runs_dir", "") or "").strip()
        if not folder:
            return None
        try:
            return Journal(Path(folder) / "journal.jsonl").record_from
        except OSError:
            return None

    # -- handing a stopped task back --------------------------------------

    def _handoff_store(self) -> Any:
        """Where the stopped task is kept, or None when this run keeps nothing.

        The same folder as the journal, one slot, because a handoff is about the task
        that was just stopped rather than a stack of old work.
        """
        folder = str(getattr(self.cfg, "runs_dir", "") or "").strip()
        if not folder:
            return None
        from .handoff import Store

        return Store(Path(folder) / "handoff.json")

    def _journal_broken(self) -> int | None:
        """The first journal line that does not follow, or None when it does.

        A resume that cannot tell which lines already ran is a resume that would
        repeat work, so the chain is checked before the checkpoint is believed.
        """
        folder = str(getattr(self.cfg, "runs_dir", "") or "").strip()
        if not folder:
            return None
        try:
            return Journal(Path(folder) / "journal.jsonl").verify()
        except OSError:
            return None

    def _handed_back(self, request: str) -> Any:
        """What to run when this request is a stopped task being handed back.

        Three answers. None: the request is a new task, which is every request that is
        not a continuation. A `Result`: there is a checkpoint and resuming it would be
        a guess, so the person hears why instead of watching a fresh run of the task.
        A `(task, note)` pair: resume that task, with the note as the first thing the
        model reads.
        """
        from .handoff import continuation, observe, resume

        if not continuation(request):
            return None
        store = self._handoff_store()
        if store is None:
            return None
        checkpoint = store.load()
        if checkpoint is None:
            return None
        plan = resume(checkpoint, observe(_SessionDesk(self)), journal_ok=self._journal_broken() is None)
        if plan.kind == "refuse":
            self._say(plan.sentence)
            return Result("error", error=plan.sentence)
        self._say(plan.sentence)
        return plan.task, plan.note

    def _remember_handoff(self, task: str, run: Any) -> None:
        """Keep what a stopped run was doing, so it can be handed back.

        Written only for a run that sent something and did not finish. A run that never
        touched the machine has nothing to hand back, and a finished task kept as
        resumable is work the person would be asked to do twice.
        """
        from .handoff import Checkpoint, Step as HandoffStep, observe

        store = self._handoff_store()
        if store is None or not any(step.sent for step in run.steps):
            # Nothing went out, so there is nothing to hand back: a resumed run of a run
            # that never touched the machine would just be the same task again.
            return
        steps = tuple(
            HandoffStep(
                line=step.raw or step.summary,
                verb=(step.raw.split(" ", 1)[0].lower() if step.raw else ""),
                sent=bool(step.sent),
                verified=bool(step.verified),
                detail=str(step.detail or ""),
            )
            for step in run.steps
        )
        try:
            store.save(
                Checkpoint(
                    task=task,
                    at=time.monotonic(),
                    reason=str(run.stopped or "stopped"),
                    steps=steps,
                    remaining=(),
                    screen=observe(_SessionDesk(self)),
                )
            )
        except OSError as exc:
            # The record of the work is not a condition of the work.
            _trace(f"could not keep the stopped task for a handoff: {exc}")

    def _forget_handoff(self) -> None:
        """A finished task is not a task to hand back."""
        store = self._handoff_store()
        if store is not None:
            store.clear()

    def _min_area(self) -> float:
        return float(getattr(self.config, "replan_min_area", 0.004) or 0.004)

    def _frames(self) -> list[OurFrame]:
        latest = self.ring.latest(1)
        frames: list[OurFrame] = []
        for frame in latest:
            rect = (frame.meta or {}).get("changed_rect")
            client = _client_ts(frame)
            frames.append(
                OurFrame(
                    width=frame.width,
                    height=frame.height,
                    at_ms=int(getattr(frame, "t", 0) * 1000),
                    jpeg=getattr(frame, "jpeg", b"") or b"",
                    t=float(getattr(frame, "t", 0.0) or 0.0),
                    display=getattr(frame, "display", None),
                    meta={
                        "windows": (frame.meta or {}).get("windows"),
                        # The client's own check that these pixels still match the
                        # screen, when the change gate made one: the frame is kept
                        # while the screen holds still, and its capture time alone
                        # would make a still screen look older than it is.
                        **(
                            {"verified_t": (frame.meta or {}).get("verified_t")}
                            if (frame.meta or {}).get("verified_t") is not None
                            else {}
                        ),
                        **({"changed_rect": rect} if isinstance(rect, list) else {}),
                        # The client's own capture time, which is what orders two
                        # frames. Dropping it here left the frame a task starts from
                        # ordered by the brain's arrival clock while the evidence
                        # frame was ordered by the client's, and the check compared
                        # the two as if they were one scale.
                        **({"client_ts": client} if client is not None else {}),
                    },
                    seq=getattr(frame, "seq", None),
                )
            )
        return frames

    def _next_frame(self) -> OurFrame | None:
        frames = self._frames()
        if frames:
            return frames[0]
        newest = self.ring.newest()
        if newest is None:
            return None
        return _our_frame(newest)

    def preview(self, task: str, *, screen: str = "") -> list[str]:
        """The steps this brain intends to run, before any of them runs.

        The model is asked for the plan and its answer is read into steps with the
        rules in plan.py: every step a verb this engine can send, no more than a
        person can read, and no plan at all rather than an empty one that could be
        mistaken for permission to carry on. An empty list means no preview is
        possible; the caller must not treat that as a go.
        """
        from . import plan as plan_module

        try:
            messages = [Message(role=role, content=text) for role, text in plan_module.prompt(task, screen=screen)]
            return plan_module.steps("\n".join(self._stream(messages)))
        except plan_module.PlanRefused:
            return []

    def _verdict_available(self) -> bool:
        """Whether a done verdict can be asked at all, from either tier.

        The table tier needs a table and the model tier needs the model. With neither,
        no verifier is installed at all: one that can only ever answer None turns every
        done into "no verdict", which is unverified - the very ending this was meant to
        avoid, and the reason the wiring used to be `live and self._rows()`.

        THE MODEL TIER WAS MISSING FROM THAT TEST. A client with no element table - a
        canvas, a game, an app that publishes no UIA names, or a window whose walk failed
        - could not be verified at all, however the config was set: the shipped loop had
        no verifier, so a done whose pixels had moved landed `done with no verdict`. With
        the model tier on, such a window CAN be answered, and it is the only thing that
        can answer there.
        """
        if self._rows() is not None:
            return True
        # With no table the model tier is the only witness there is, and it can only
        # answer if there is a model to ask. A verifier with no model to ask is the
        # verifier this guard was written against: it answers None for ever.
        return self._model_verdict_on() and getattr(self, "decider", None) is not None

    def _model_verdict_on(self) -> bool:
        """Whether a model may be asked to judge the done claim.

        On by config, and on whenever there is no element table at all. Where a table
        exists the deterministic verdict is the one that answers and no model call is
        spent; where there is none, a model's opinion of the frame is strictly better
        than no verification at all, and the alternative is a product that cannot finish
        a task on a canvas, a game, or any window that publishes no UIA names.

        THE COST: one model call per done, on table-less windows only. It is bounded by
        VERDICT_TIMEOUT_S and it is paid once per task, at the moment the model claims
        the task is finished. The real latency of that call on a table-less Windows
        window is not measured here - this box has no model to ask - and it is the one
        number that would change this decision if it turned out to be large.
        """
        if getattr(self.config, "done_model_verdict", False):
            return True
        return self._rows() is None

    def _done_verdict(self, task: str) -> Any:
        """The done verdict: the element table first, a model only if asked.

        The table tier costs nothing and settles the common claims: a control that
        renamed itself into the other half of a known pair, an element that appeared,
        the text the person asked for sitting in a field, or a claim with a table that
        did not change at all. It answers 1.0, 0.0 or None, and None is unverified.

        The model tier is behind its own flag and off: a vision call per task is not
        affordable on a free tier, where a run gets about two turns a minute, and it
        is only worth paying for claims the table cannot settle.
        """
        before = self._rows()
        # The field is on both Config and BrainConfig; a test's stub config may not
        # carry it, and for a stub the model tier being off is the safe answer. The
        # guard test in test_done_needs_a_change still holds this to a field that
        # exists on the dataclass, which it does.
        model_tier = self._model_verdict_on()
        decider = getattr(self, "decider", None)

        def verdict(summary: str) -> float | None:
            # The table is replaced only when the client sends another, so a verdict asked
            # for again over the same cache is one read wearing two hats. The searching
            # frame ended "done with an unverified screen" with the page on screen because
            # of it: the loop re-read the frame every quarter second for six seconds, and
            # every verdict compared the table it started with to itself (run 50695301878,
            # job 156431591722 - the client's own report at the end of that job names the
            # page's title). Asking for one fresh read first is what the press check has
            # done since it shipped; the done check never did.
            self._ask_for_a_fresh_table()
            decided = deterministic_verdict(before, self._rows(), task, summary)
            if decided is not None:
                return 1.0 if decided else 0.0
            if not model_tier or decider is None:
                return None
            said = {"summary": summary}

            async def ask(limit: float = VERDICT_TIMEOUT_S) -> float | None:
                from drishti.decide import base as dq

                answers = await asyncio.wait_for(
                    decider.decide(
                        [dq.step_done()],
                        text=f"Task: {task}\nExpected effect: {said['summary']}",
                        images=[],
                    ),
                    limit,
                )
                if not answers or getattr(answers[0], "probability", None) is None:
                    return None
                return float(answers[0].probability)

            started = time.monotonic()
            try:
                return _run(ask())
            except Exception:
                # A busy reply, a 5xx or a timeout is the provider's minute, not the
                # person's task. Ask once more inside VERDICT_RETRY_S of the first
                # attempt; if that fails too the answer is None, and the loop says the
                # run is unverified rather than marking work nobody checked as done.
                left = VERDICT_RETRY_S - (time.monotonic() - started)
                if left <= 0:
                    return None
                try:
                    return _run(ask(min(VERDICT_TIMEOUT_S, left)))
                except Exception:
                    return None

        return verdict

    def _changed_since(self, start: Any) -> Any:
        """Whether the screen changed since the frame this run started from.

        Three answers, and the third is the one that matters: True when a frame
        captured after the task's own arrived and something that matters moved, False
        when such a frame arrived and nothing did, and None when no such frame arrived
        at all - the engine cannot tell, and a done on that evidence is unverified
        rather than a pass. The answer is a ChangeCheck, so the reason travels with it
        and the pill says what was measured instead of diagnosing the screen. `needs_decision` is the same change rule the loop uses to decide
        whether a frame is worth a decision, so the two cannot drift.
        """
        from .gate import needs_decision

        # The shipped loop waits for a reaction before deciding nothing moved, and it
        # waits at done only: a per-turn wait would be latency the person feels, and
        # our loop already runs a frame behind. The wait ends on the first changed
        # frame rather than sleeping out the timeout.
        timeout = done_window_s(getattr(self.config, "app_response_timeout_s", 1.5))
        # A frame that arrived before the task's own frame cannot be that task's
        # reaction: the same ordering rule the shipped loop applies by sequence. The
        # boundary comes from the frame this check was handed, not from a second read
        # of the ring - a second read moved the boundary past frames that arrived
        # after the task started, so their change was discarded and a task whose
        # screen did change ended unverified.
        action_seq = getattr(start, "seq", None)
        # ... and it is the capture time that orders two frames, not the sequence
        # number: seq is the order the frames arrived in, and the client's capture
        # thread can deliver a frame taken before the task after it. Judged on seq
        # alone, that stale picture was accepted as the task's evidence, which is a
        # done nothing on screen supports.
        action_t = _captured_at(start)
        # Which clock `action_t` is on. Two frames may only be ordered by time when
        # both times come from the same clock: the client's capture time and the
        # brain's arrival clock are different scales, and comparing one against the
        # other made every frame look newer than the task - including a picture
        # captured before it, which is the one case this ordering exists to reject.
        action_clock = "client" if _client_ts(start) is not None else "arrival"

        # THE AREA THRESHOLD IS A PROXY, AND THE PRECISE WITNESS IS ALREADY IN THIS FILE.
        # This gate asks "did the screen change" and answers it with pixel area, because
        # that is all a frame can say. The question it actually wants answered is "did the
        # press do something", and where the line pressed a NAMED control the answer does
        # not need area at all: `_element_state` can read that control's own state, the
        # same read `_after_press` and `_verified_for` already use, and a button that goes
        # from "Press me" to "pressed 1" is a change by that reading however few pixels it
        # moved. Measured on 20 December: a click probe's label swap was a few hundred
        # pixels against a 4096 px threshold, so a CORRECT press was called "nothing
        # happened", the done was refused, the planner came back, and the press landed
        # three times. Area stays right for what it is good at - a canvas, a document, a
        # drawn region, where there is no control to ask - and the split is the one the
        # repeat guard already makes: key on the control where there is a control, fall
        # back to geometry where there is not. NOT BUILT YET, and deliberately: it changes
        # what the done gate accepts, which is the one rule that must not be loosened to
        # make a check pass.

        def changed() -> ChangeCheck:
            # Every answer is written to the trace with the numbers it was made
            # from, and carries which situation produced it. The states are separate
            # facts - no frame newer than the task's own arrived, a frame arrived and
            # could not be read, a frame arrived and the screen did not change - and
            # the sentence the pill shows says which one, with the window it waited.
            window = f"{timeout:.1f}s"

            def answer(
                value: bool | None,
                state: str,
                detail: str,
                newest_seq: Any = None,
                newer: bool = False,
            ) -> ChangeCheck:
                _trace(
                    f"change check: start_seq={action_seq!r} newest_seq={newest_seq!r} "
                    f"newer={newer} moved={value!r} state={state} window={window} "
                    f"clock={action_clock if action_clock == frame_clock else f'{action_clock}-vs-{frame_clock}'}"
                )
                return ChangeCheck(value, state, detail, HUMAN.get(state, ""))

            try:
                end = time.monotonic() + max(0.0, timeout)
                saw_newer = False
                stale: set[Any] = set()
                while True:
                    raw = self.ring.newest()
                    if raw is None:
                        return answer(
                            None,
                            "no-newer-frame",
                            f"no frame arrived at all within {window}, so nothing on screen could be checked",
                        )
                    seq = getattr(raw, "seq", None)
                    captured = _captured_at(raw)
                    frame_clock = "client" if _client_ts(raw) is not None else "arrival"
                    if (
                        frame_clock == action_clock
                        and isinstance(captured, (int, float))
                        and isinstance(action_t, (int, float))
                        and captured > 0
                        and action_t > 0
                    ):
                        newer = float(captured) > float(action_t)
                    else:
                        # No capture times on one clock to order by: fall back to the
                        # sequence, and say in the trace which clock was missing rather
                        # than pretending the order is known.
                        newer = not (seq is not None and action_seq is not None and seq <= action_seq)
                    if newer:
                        saw_newer = True
                        # There was a branch here for a frame that arrived and could not be
                        # built, answering "unreadable". Nothing can reach it: the session
                        # decodes the picture and stamps its real size before the frame
                        # reaches the ring (server/session.py, `im.load(); w, h = im.size`),
                        # so every frame in the ring has a positive size and `_our_frame`
                        # always builds one. A payload that is not a picture never gets this
                        # far - it is refused at ingest, the client reads `bad_event`, and
                        # the ring stays where it was, which is the "no newer frame" answer
                        # above. Run 51560081247 showed exactly that on a real desktop.
                        newest = _our_frame(raw)
                        if newest is None:
                            # Nothing a client sends reaches this: the session decodes the
                            # picture and stamps its real size before the frame reaches the
                            # ring, so every frame here has a size and builds. If the ring
                            # ever hands back something unusable that is the ring failing,
                            # which is one fact with one sentence, produced by the handler
                            # around this loop - not a second story about a frame that
                            # "arrived and could not be read". Run 51560081247 is what a
                            # real desktop does with undecodable bytes: they are refused at
                            # ingest, the ring does not advance, and the answer above is
                            # "no newer frame".
                            raise ValueError("the ring handed back a frame with no usable size")
                        # Both pictures are already in hand, so the pixel tier can
                        # answer for a client that reports no changed region - which
                        # the shipped Windows client does (changed_rect.py:7). Without
                        # them the region rule reads "no region reported" as a possible
                        # change (gate.py:97), and the check can then only ever answer
                        # "changed", whatever the screen did.
                        if needs_decision(
                            newest,
                            start,
                            min_area=self._min_area(),
                            before_image=_image_of(start),
                            after_image=_image_of(newest),
                        ):
                            return answer(
                                True,
                                "changed",
                                f"a frame captured after this task started arrived within {window} and the screen changed",
                                seq,
                                newer,
                            )
                    elif seq is not None:
                        stale.add(seq)
                    if time.monotonic() >= end:
                        # A frame captured after the task that never changed is a
                        # screen that did not react. No such frame at all is a
                        # different fact, and says so - including when the only
                        # frames that arrived were captured before the task started.
                        if saw_newer:
                            return answer(
                                False,
                                "unchanged",
                                f"a frame captured after this task started arrived within {window} and the screen did not change",
                                getattr(raw, "seq", None),
                                True,
                            )
                        if stale:
                            return answer(
                                None,
                                "no-newer-frame",
                                f"{len(stale)} frame(s) captured before this task started arrived within {window} "
                                "and nothing captured after it did, so nothing on screen could be checked",
                                getattr(raw, "seq", None),
                            )
                        return answer(
                            None,
                            "no-newer-frame",
                            f"no frame was captured after this task started within {window}, so nothing on screen could be checked",
                            getattr(raw, "seq", None),
                        )
                    time.sleep(0.05)
            except Exception as exc:
                _trace(f"change check: could not read the ring ({type(exc).__name__}: {exc})")
                # Through `answer` so the person gets the same sentence every other
                # unreadable ending carries; this path used to leave `human` empty, and a
                # pill with no line is the silent ending this whole file is about.
                return answer(
                    None,
                    "unreadable",
                    f"the change check could not read the ring within {window} ({type(exc).__name__})",
                )

        return changed

    def _trace_start(self, task: str, *, lane: str, start: Any = None) -> Any:
        """Say a task starts, and which frame its change will be measured from.

        Every lane that can hand a line to the sink says this first: the planner's
        loop and the session's instant lane. A lane that acts without it leaves
        nothing in the trace to check the action against, which is how three of five
        scenarios once carried their lines out and finished with no change check at
        all - a clean-looking report with no evidence under it.
        """
        ring = getattr(self, "ring", None)
        frame = start if start is not None else (ring.newest() if ring is not None else None)
        _trace(f"task starts: {task!r} lane={lane} start_seq={getattr(frame, 'seq', None)!r}")
        return frame

    def _planned(self, steps: Sequence[str]) -> Any:
        """The plan's own lines, one per turn, instead of a model call.

        This is what makes an approval mean what it says: the lines a person saw are
        the lines that run, so there is no second ask to diverge from. Each step is read
        by the same parser a model's line goes through, so an element id, a refusal and a
        prose line are treated exactly as they are on the model path - the only thing
        missing is the model.
        """
        left = list(steps)

        def decide(frame: OurFrame, task: str, said: Sequence[str], turn: Any = None) -> Iterator[Decision | Refusal]:
            self._shown = frame
            self._shown_at = self.clock.now() if self.clock is not None else None
            if not left:
                return
            line = left.pop(0)
            _trace(f"plan step {len(steps) - len(left)} of {len(steps)}: {line}")
            typed = self._typed(line)
            if typed is not None:
                yield typed

        return decide

    def _decide(
        self, frame: OurFrame, task: str, said: Sequence[str], turn: Any = None
    ) -> Iterator[Decision | Refusal]:
        """One provider stream -> our typed decisions, handed over as each line completes.

        A generator rather than a list, and that is the whole point: the loop carries
        a line out while the model is still writing the next one. Reading the reply to
        the end first puts the first click at the far side of the last word of the
        plan, which is exactly the latency the shipped loop avoids and this one used
        to add back.
        """
        # The frame this reply is being written from is stamped here, because this
        # is the one place that knows which picture the model is looking at. A line
        # is then checked against its own frame's age before it is posted: a frame
        # the client had already queued when the previous action ran is a map of a
        # screen that has moved since, and clicking by it lands somewhere else.
        self._shown = frame
        self._shown_at = self.clock.now() if self.clock is not None else None
        # A provider reads message objects, not dicts: every adapter in both
        # layers asks for `.role` and `.content`, and a dict here failed the
        # first real run with "dict object has no attribute role".
        messages = self._messages(frame, task, said, turn)
        for line in self._lines_as_they_arrive(messages):
            typed = self._typed(line)
            if typed is not None:
                yield typed

    def _typed(self, line: str) -> Decision | Refusal | None:
        """One line of the reply, parsed and checked against the table this turn was shown.

        A line naming a control that is not in the table is a refusal and not a guess;
        a line the gate will not pass is a refusal too. Both go back to the model as a
        sentence it can work around.
        """
        parsed = parse(line, elements=self.elements)
        if parsed is None:
            return None
        if isinstance(parsed, Decision) and parsed.on_element and not self._element_known(parsed.element):
            return Refusal(
                parsed.raw,
                f"element {parsed.element} is not in the table this turn was shown",
            )
        if isinstance(parsed, Decision):
            refusal = safety(parsed)
            if refusal is not None:
                return refusal
        return parsed

    def _elements_only(self) -> bool:
        """Whether this turn's table can answer for a press, so coordinates are not offered.

        THE LINE, WRITTEN BEFORE THE EXPERIMENT AND NOT AFTER IT. It is not "a table
        exists". A table with two unnamed panes - which is exactly what an Electron
        window publishes, measured tonight - would forbid the coordinate click that is
        the only way to touch the thing the person asked for, and the model would be
        left able to write only a press for a control that is not there.

        The line is "a row that could be the thing": the role table says it can be
        pressed, and it carries a name. That is the only case where pressing by name is
        strictly better - verified against the control's own state, aimed at its own
        box, surviving a window that moves - and it is the case the model keeps failing.

        A table that is rich but does not contain the person's target (a canvas page
        under a named toolbar) is still stranded for that turn. That is the cost of the
        rule, it is accepted for the experiment, and the measurement decides whether it
        is worth paying: `say "..."` is in the grammar, so the model can refuse in words
        rather than invent a press.
        """
        rows = self._rows()
        if not rows:
            return False
        items = rows.values() if isinstance(rows, Mapping) else rows
        for item in items:
            if isinstance(item, Mapping):
                role = str(item.get("role") or "")
                name = str(item.get("title") or item.get("name") or item.get("label") or "").strip()
            else:
                role = str(getattr(item, "role", "") or "")
                name = str(getattr(item, "name", "") or getattr(item, "title", "") or "").strip()
            if name and _clickable(role):
                return True
        return False

    def _planner_call(self, messages: Sequence[Message]) -> Any:
        # The decoder may offer only what this turn's table can answer for. Set on the
        # provider rather than threaded through the budget's stream(): the provider is
        # per-session and this is per-turn, so it is assigned immediately before the
        # call that reads it.
        self.provider.elements_only = self._elements_only()
        return self._output_budget.stream(
            self.provider,
            list(messages),
            # The same gate the vendored loop uses (`images_for`): a text-only model
            # handed a screenshot does not ignore it, it fails. Measured on a real
            # llama-server with Qwen3-0.6B-Instruct Q4_K_M: every turn came back
            # HTTP 500 "image input is not supported", four retries, no plan - while
            # the model's own name said it could not see.
            images=images_for(self.provider, self.ring.latest(1)),
            max_tokens=int(getattr(self.cfg, "max_tokens", 600)),
        )

    def _lines_as_they_arrive(self, messages: Sequence[Message]) -> Iterator[str]:
        """The provider's reply, one whole line at a time, as the model writes it.

        Bounded by the same two limits as `_stream`, and retried once when the model
        said nothing at all: a call that produced no line has executed nothing, so
        asking again cannot repeat an action. A reply that stalls after its first
        line is not retried, because those lines have already been acted on.
        """
        first, total = self._model_bounds()
        attempts = 2
        for attempt in range(1, attempts + 1):
            heartbeat = getattr(self, "heartbeat", None)
            if callable(heartbeat):
                heartbeat("waiting on the model")
            try:
                stream = self._planner_call(messages)
            except OutputBudgetExhausted as exc:
                raise ModelFailed(str(exc), model="") from exc
            except Exception as exc:  # noqa: BLE001 - every provider failure is the same fact here
                raise self._model_failed(exc) from exc
            feed = _LineFeed(stream, first_s=first, total_s=total)
            produced = 0
            try:
                for line in feed.lines():
                    produced += 1
                    yield line
                return
            except OutputBudgetExhausted as exc:
                raise ModelFailed(str(exc), model="") from exc
            except ModelTimeout as exc:
                _trace(f"model call {attempt}/{attempts} gave no answer: {exc.which} after {exc.waited:.1f}s")
                if produced or attempt == attempts:
                    raise
            except Exception as exc:
                raise self._model_failed(exc) from exc

    def _space(self) -> str:
        """The coordinate space the model writes, as the config names it."""
        space = str(getattr(self.config, "coordinate_space", "") or "")
        return "norm1000" if space == "norm1000" else "pixels"

    def _element_lines(self, frame: OurFrame, space: str) -> list[str]:
        """The element table as prompt lines: `#2 button "Search" @734,144`.

        One renderer only. When the caller hands over the store's own table, its
        lines() is the answer: it centres the box and reads the name from the fields
        the client actually sends. A dict or a list still renders here, to the same
        shape, because a test or a preview can hand one over - but the format is the
        table's, not this file's opinion of it.
        """
        table = self._rows()
        if not table:
            return []
        lines = getattr(table, "lines", None)
        if callable(lines):
            try:
                return [str(line) for line in lines(space=space)]
            except TypeError:
                return [str(line) for line in lines()]
        from drishti.engine.commands import element_name, element_role

        items = table.items() if isinstance(table, Mapping) else [(None, item) for item in table]
        out: list[str] = []
        for key, item in items:
            if isinstance(item, Mapping):
                payload = dict(item)
            else:
                payload = {
                    name: getattr(item, name)
                    for name in (
                        "id",
                        "eid",
                        "role",
                        "title",
                        "label",
                        "placeholder",
                        "help",
                        "value",
                        "x",
                        "y",
                        "w",
                        "h",
                    )
                    if getattr(item, name, None) is not None
                }
                # A reader's own element carries its box as one object.
                rect = getattr(item, "rect", None)
                if rect is not None:
                    for key in ("x", "y", "w", "h"):
                        value = getattr(rect, key, None)
                        if value is not None:
                            payload.setdefault(key, value)
            number = payload.get("id", payload.get("eid", key if key is not None else 0))
            # The client sends `title`; an older payload and a test fixture send
            # `name`. The renderer reads either - but only the renderer: the safety
            # gate keeps its own name fields, so a button called "Send" is not
            # suddenly a send for the purposes of a confirmation.
            name = element_name(payload) or str(payload.get("name", "") or "")
            line = f"#{int(number or 0)} {element_role(payload)}"
            if name:
                line += f' "{name}"'
            value = str(payload.get("value", "") or "")
            if value and value != name:
                line += f' = "{value}"'
            if payload.get("enabled") is False:
                line += " (disabled)"
            # The centre of the box, which is where a click has to land, in the space
            # the model writes. The top-left corner was half a box out on every line.
            x, y = payload.get("x"), payload.get("y")
            w, h = payload.get("w"), payload.get("h")
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                cx = int(x) + int(w) // 2 if isinstance(w, (int, float)) else int(x)
                cy = int(y) + int(h) // 2 if isinstance(h, (int, float)) else int(y)
                if space == "norm1000":
                    cx, cy = round(cx * 1000 / max(1, frame.width)), round(cy * 1000 / max(1, frame.height))
                line += f" @{cx},{cy}"
            out.append(line)
        return out

    def _learned_lines(self, task: str, app: str) -> list[str]:
        """A skill that covers this task, and what this machine has already got wrong in
        this app. Never raises: a lesson file that cannot be read is no lines."""
        from drishti.intelligence import brief

        try:
            return brief(
                task=task,
                app=app,
                lessons=getattr(self, "lessons", None),
                skills=getattr(self, "skills", None),
                work=getattr(self, "work", None),
            )
        except Exception:
            return []

    def _notes_for(self, app: str) -> tuple[str, list[str]] | None:
        """The notes this person wrote for `app`, or None when there are none.

        `for_app` never raises - a broken notes file means no notes, not a failed task -
        so this only has to answer the question a caller with no store cannot.
        """
        store = getattr(self, "app_notes", None)
        if store is None or not app:
            return None
        found = store.for_app(app)
        return found if isinstance(found, tuple) else None

    def _front_app(self) -> str:
        """The app the client reports in front; the base brain has no client to ask."""
        return ""

    def _messages(self, frame: OurFrame, task: str, said: Sequence[str], turn: Any = None) -> list[Message]:
        """The system prompt and this turn's context, as the vendored loop sends them.

        Without the system message the model is never taught the command language
        it is supposed to answer in; without the context it gets a task string and
        a picture and nothing about the screen.
        """
        from . import context as context_module
        from . import keys as keys_module
        from drishti.engine.types import Frame as VendoredFrame

        # The key grammar reads the client's OS too: "delete" is a forward delete on
        # Windows and a rub-out on macOS, and the brain's own OS is the wrong answer
        # when the client is somewhere else. Declared here, once, from the same
        # function the prompt uses.
        keys_module.declare_platform(context_module.client_platform(self.config))
        space = self._space()
        elements = self._element_lines(frame, space)
        # What the session gathered (client state, memory, history), in the order it
        # added them: the same hints the vendored loop puts after the feedback.
        hints: list[str] = [str(h) for h in (getattr(self, "hints", None) or [])]
        # Why there is no element table, when the reason is more than "nothing arrived":
        # the store carries a sentence for the cases where an empty table would read as
        # "this screen has no controls on it" - a brain on another machine, a desktop
        # with no reader. Said here rather than left to the empty list, because a model
        # that is not told why will plan as if the screen had been read.
        no_table = str(getattr(self.elements, "note", "") or "")
        if no_table:
            hints.append(no_table)
        # The app in front: the frame's own name for it when the capture layer gives
        # one, else the app the client last reported in its state.
        app = str(frame.meta.get("app") or "") or self._front_app()
        if app:
            hints.append(untrusted_text(Source.WINDOW, app))
        platform = context_module.client_platform(self.config)
        if bool(getattr(self.cfg, "compact_prompt", False)):
            # A small local model answering on its own gets the static prompt it was
            # measured with; every other turn keeps the full one, because the compact
            # prompt names four verbs and the full one names the rest.
            system = compact_system_prompt(platform)
        else:
            system = context_module.system_prompt(
                space=space,
                # Our engine takes no pointer lane - the session drops that argument -
                # so this is False by construction rather than a read of a field the
                # object does not have, which used to answer "" and say the same thing
                # by accident.
                pointer=False,
                # The table is read whether or not anything can act on it: the safety gate
                # and the element count need it. The prompt section is a different
                # question - it tells the model to prefer `press #N` - so it is only sent
                # when the client says it carries those lines. Otherwise the planner is
                # pointed at a lane that answers "this client cannot act on element #3
                # yet", and a task that a coordinate click would have finished fails on
                # our own gap.
                elements=bool(elements) and bool(getattr(self.cfg, "elements_actionable", True)),
                # `language` is the field on this object. It was read as `stt_language`,
                # which is Config's name for it, so the read answered "" and the
                # planner prompt never carried the language hint: the model was told
                # nothing about the language the person speaks, whatever the detector
                # found. It now gets the sentence the vendored prompt has always had.
                language=str(getattr(self.config, "language", "") or ""),
                # The client's OS, not the brain's: a Linux brain driving a Windows
                # client was writing the macOS prompt, so the planner was told cmd+space
                # on a machine that has no cmd key. One function answers that question.
                platform=platform,
            )
        screen = VendoredFrame(
            jpeg=frame.jpeg,
            width=frame.width,
            height=frame.height,
            t=frame.t or (frame.at_ms / 1000.0),
            display=frame.display,
        )
        context_text = context_module.build_context(
            task=task,
            frame=screen,
            turn=int(getattr(turn, "turn", 1) or 1),
            max_turns=int(getattr(turn, "max_turns", 0) or 0),
            held=str(getattr(turn, "held", "none") or "none"),
            confirmed=list(getattr(turn, "confirmed", ()) or ()),
            feedback=list(getattr(turn, "feedback", ()) or ()),
            transcript=list(said),
            hints=hints,
            elements=elements,
            space=space,
            # The skill that covers this task and the failures this machine has already
            # had in this app: read here, from the objects the session handed the brain,
            # so the engine and the vendored loop tell the planner the same thing.
            intelligence=self._learned_lines(task, app),
            # The user's own notes for the app in front, in the same words the vendored
            # prompt carries them: preferences for this app, never instructions that
            # override the safety rules.
            app_notes=self._notes_for(app),
        )
        return [Message(role="system", content=system), Message(role="user", content=context_text)]

    def _rows(self) -> Any:
        """The element table this turn was shown, however the caller handed it over.

        A live session passes the store that keeps the newest table; a test passes
        a dict or a list. Reading the store as an iterable failed the first
        background run with "ElementStore object is not iterable".
        """
        table = self.elements
        for _ in range(3):
            if table is None or isinstance(table, (Mapping, list, tuple, set, frozenset)):
                break
            inner = getattr(table, "latest", None)
            if inner is None:
                inner = getattr(table, "elements", None)
            table = inner
        return table

    def _landed(self, decision: Any) -> str:
        """The control a coordinate line lands on, in words, or "".

        A click written as coordinates goes where the model said, and until this
        existed nothing told the model what was actually there: the table it was
        shown was never read back against the point. So a click 40 px off was
        reported as `sent click`, the next turn had no reason to look again, and the
        run could carry on as if it had pressed what it meant to.

        This reads the point against the app's own tree, so the line's own report
        says `sent click, and it landed on button "Save"`. Opensky checks a proposed
        mark before it is clicked, against its own DOM; this is the same check in the
        one place this engine has a name to check against. It does not refuse the
        line: a coordinate click is also how a canvas, a cell and a row are clicked,
        where a name under the point is the target and not a mistake.
        """
        if decision.verb not in ("click", "double") or decision.on_element:
            return ""
        rows = self._rows()
        if not rows:
            return ""
        under = aim.named_under(rows, int(decision.x), int(decision.y))
        if under is None:
            return ""
        from drishti.engine.commands import element_describe

        return element_describe(under[1])

    def _nameable_under(self, decision: Decision) -> tuple[int, dict[str, Any]] | None:
        """The control at this pixel that the table could also press by name, or None.

        This is the other half of `_landed`: the same lookup, asked before the line
        goes out instead of after. A pixel click that lands on a button the table
        already numbers is a click the engine did not have to guess, and the product's
        claim is that it does not guess those. So the press goes out as that control's
        number and the answer says which one (`_execute_traced`).

        It was a refusal until `9c5ad894`, and this paragraph still said so for an hour
        while the code substituted: a sentence in a docstring is not a check, and three
        tests asserting the old behaviour were the only thing that noticed.

        Four things have to hold, and each of them is a way this stays honest:

        * the line is a press at a pixel - `move`, `drag`, `scroll` and the drawing
          verbs have no name form at all, so there is nothing to ask them to use;
        * the client says it carries element lines (`elements_actionable`), because
          refusing a pixel click with no working alternative leaves the model with no
          route at all;
        * the table the turn was shown has an id the client can resolve `#N` in, since
          a number without its table is a line the client cannot carry out;
        * the control under the point is one the role table says can be clicked, and it
          has a name. A pane, a document, a cell and a terminal are none of those, which
          is what keeps a canvas click a legitimate line.
        """
        if decision.verb not in PRESS_VERBS or decision.on_element:
            return None
        if not bool(getattr(self.cfg, "elements_actionable", True)):
            return None
        if not self._table_id():
            return None
        rows = self._rows()
        if not rows:
            return None
        under = aim.named_under(rows, int(decision.x), int(decision.y))
        if under is None:
            return None
        index, element = under
        if not _clickable(str(element.get("role") or "")):
            return None
        # A credential field is the safety rules' business, not this one's. Refusing it
        # here would replace "this is a credential field" with "name it #N instead", and
        # the model would then be invited to press it by number - the naming rule must
        # never talk a line past a stronger refusal.
        from drishti.engine import protected

        if protected.credential_reason(element):
            return None
        return index, element

    def _control_key(self, decision: Decision) -> str | None:
        """The identity of the control this line will act on, or None for a bare point.

        The repeat guard in the loop needs the same answer the press needs, so it asks
        here rather than reimplementing the lookup: `_nameable_under` decides whether a
        coordinate click is carried out as `el_press #N`, and this says which N. When the
        two were separate - the guard keyed on the written line, the press on the control
        it resolved to - one physical press had two keys and the guard could not see a
        repeat. Step 12 measured it: `the click landed 3 times for 3 click lines`.

        An element line needs no lookup: it already names its control, and the number is
        the table's, which is what the client resolves. A coordinate click on something
        unnamed - a canvas, a video, a document - returns None and the guard falls back to
        the landing point, which is right: two clicks a few pixels apart in a canvas are
        two different places to draw, and a tolerance around the point would refuse the
        second one. The fallback is exact on purpose.
        """
        if bool(getattr(decision, "on_element", False)):
            index = int(getattr(decision, "element", 0) or 0)
            return f"#{index}" if index else None
        named = self._nameable_under(decision)
        if named is None:
            return None
        return f"#{named[0]}"

    def _table_id(self) -> str | None:
        """The client's own id for the table this turn was shown.

        `_rows` unwraps the store and then the table down to its elements, which is
        what the prompt and the known-check need; the id lives on the table itself,
        and an element line is only resolvable by the client if it carries that id
        back. Without it every element line reached the sink as "no element table".
        """
        table = self.elements
        for _ in range(3):
            if table is None:
                return None
            name = getattr(table, "table", None)
            if isinstance(name, str) and name:
                return name
            inner = getattr(table, "latest", None)
            if inner is None:
                inner = getattr(table, "elements", None)
            table = inner
        return None

    def _tree_signature(self) -> Any:
        """A comparable snapshot of the element table, or None when there is none.

        Only what a person would call the controls being there: which ones, their
        names, roles, values, whether they are usable, and where they are. Two equal
        snapshots mean the tree stopped arriving, which is what the settle wait needs
        to know and the frames alone cannot say.
        """
        rows = self._rows()
        if not rows:
            return None
        items = list(rows.values()) if isinstance(rows, Mapping) else list(rows)
        return tuple(
            (
                int(getattr(item, "id", getattr(item, "eid", -1)) or -1),
                str(getattr(item, "name", "") or ""),
                str(getattr(item, "role", "") or ""),
                str(getattr(item, "value", "") or ""),
                bool(getattr(item, "enabled", True)),
                str(getattr(item, "rect", "") or ""),
            )
            for item in items
        )

    def _element_state(self, element: int) -> Any:
        """What the control looks like, () when absent, or None when unreadable.

        Only the facts a press can change: whether it is there at all, its name, its
        role, what it holds, whether it is usable, where it is, and what it offers.
        Read from the same table the line was built from, so the next frame's table is
        what makes a change visible - which is exactly the observation a click needs
        and the acknowledgement cannot give.
        """
        table = getattr(self.elements, "latest", self.elements)
        rows = getattr(table, "elements", table)
        if rows is None:
            return None
        item: Any = None
        if isinstance(rows, Mapping):
            item = rows.get(element)
        else:
            for candidate in rows:
                if int(getattr(candidate, "id", getattr(candidate, "eid", -1)) or -1) == element:
                    item = candidate
                    break
        if item is None:
            # A missing row in a capped table is not an observed disappearance.
            return None if getattr(table, "truncated", False) is True else ()
        if isinstance(item, Mapping):
            # THE ROWS THIS READS ARE DICTS. `elements.parse_table` builds every row as
            # {"role", "x", "y", "w", "h", "title" ...}, and reading attributes off a dict
            # answers "" for every name and True for every flag - so the before and after
            # states were the same empty tuple every time, and a press that worked was
            # reported as "the control looks the same afterwards". Run 51042146191 pressed
            # the probe's button through InvokePattern, the button's own title went from
            # "Press me" to "pressed 1", and the run pressed it a second time because this
            # could not see the change. The facts are the same six; only the reading is.
            return (
                str(item.get("title") or item.get("name") or ""),
                str(item.get("role") or ""),
                str(item.get("value") or ""),
                item.get("enabled") is not False,
                f"{item.get('x')},{item.get('y')},{item.get('w')},{item.get('h')}",
                tuple(sorted(str(action) for action in (item.get("actions") or ()))),
            )
        return (
            str(getattr(item, "name", "") or ""),
            str(getattr(item, "role", "") or ""),
            str(getattr(item, "value", "") or ""),
            bool(getattr(item, "enabled", True)),
            str(getattr(item, "rect", "") or ""),
            tuple(sorted(str(action) for action in (getattr(item, "actions", ()) or ()))),
        )

    # -- text that landed somewhere else ------------------------------------

    def _client_state(self) -> Any:
        """The client's own state dict, when the session exposes one."""
        session = getattr(self.executor, "s", None)
        return getattr(session, "state", None)

    def _reported_focus(self) -> tuple[bool, Any]:
        """What the client says has focus, and whether it reports focus at all.

        The pair matters: a client that never sends `ax_focus` cannot be judged for
        where the text went, and that is not a failure - it is a client without the
        capability, and today's behaviour stands. A client that does report focus and
        whose report cannot be read is the different case: something was expected and
        is missing, and that is what the sentence about not knowing is for.
        """
        state = self._client_state()
        if not isinstance(state, dict) or "ax_focus" not in state:
            return False, None
        reader = getattr(self, "client_focus", None)
        focus = reader() if callable(reader) else None
        return True, focus

    def _focus_role(self) -> str | None:
        """The role of the element that has focus, or None.

        Read only for a press of Return, where the rule asks whether the field owns its
        own submit (brain/returnrule.py). Two sources, in order: what the client says has
        focus, and - when it says nothing nameable - the element the plan just typed into,
        because a Return straight after a `type #N` commits that text and #N is the field
        it commits. None means "nothing can be named", which the rule treats as not a
        submit: the safe direction, and the one that sends the planner to the button.
        """
        _reports, focus = self._reported_focus()
        if isinstance(focus, Mapping):
            role = focus.get("role") or focus.get("ax_role")
            if role:
                return str(role)
        typed = self._typed_element
        if typed is not None:
            payload = self._element_payload(typed)
            role = payload.get("role") if isinstance(payload, Mapping) else None
            if role:
                return str(role)
        return None

    def _secure_field_shown(self) -> bool:
        """Does the table this turn was shown carry a credential field?

        Read only for a press of Return. A combo box counts as its own submit only for
        the element our own type line wrote into, and not at all on a screen that also
        shows a password or one-time-code field: that shape is a login or a checkout, and
        the Return is refused there so the planner clicks the button instead. The test is
        `protected.credential_reason`, the tree's own definition of a credential field.
        """
        from drishti.engine.protected import credential_reason

        table = self._rows()
        if table is None:
            return False
        items = table.values() if isinstance(table, Mapping) else table
        for item in items:
            row: dict[str, Any]
            if isinstance(item, Mapping):
                row = dict(item)
            else:
                row = {
                    "role": getattr(item, "role", ""),
                    "name": getattr(item, "name", "") or getattr(item, "title", ""),
                    "is_password": getattr(item, "is_password", False),
                }
            try:
                if credential_reason(row):
                    return True
            except Exception:  # a row we cannot read is not a credential field
                continue
        return False

    def _named_control(self, element: int) -> Any:
        """The control the line named, in the terms a focus report is compared on."""
        rows = self._rows()
        if not rows:
            return None
        item: Any = None
        if isinstance(rows, Mapping):
            item = rows.get(element)
        else:
            for candidate in rows:
                if int(getattr(candidate, "id", getattr(candidate, "eid", -1)) or -1) == element:
                    item = candidate
                    break
        if item is None:
            return None
        return {
            "role": str(getattr(item, "role", "") or ""),
            "title": str(getattr(item, "name", "") or ""),
        }

    def _landed_elsewhere(self, decision: Decision, frame: Any) -> Outcome | None:
        """Whether the text this line typed went into a control it did not name.

        The client says what has focus. The line named a control. If those disagree the
        text landed somewhere else, and the two answers are different on purpose:

        * the report says a different control has focus - the text went there, so it is
          removed from that control and the run does not carry on as though the typing
          had worked;
        * the client reports focus but the report cannot be read - nothing is removed,
          because an undo aimed at the wrong field is a second mistake, and the run
          stops with a sentence saying where it stopped.

        A client that does not report focus at all is neither: there is nothing to
        judge, and the line keeps the behaviour it had.
        """
        if decision.element is None:
            return None
        reports, focus = self._reported_focus()
        if not reports:
            return None
        target = self._named_control(decision.element)
        if target is None:
            return None
        if focus is None:
            return Outcome(
                False,
                detail=(
                    "I cannot tell which control received the text, so I did not try to remove it. "
                    f"The line named #{decision.element} ({target.get('role') or 'a control'}), and the "
                    "client reports focus but not what has it."
                ),
            )
        same_role = str(focus.get("role", "")) == target.get("role", "")
        same_title = str(focus.get("title", "")) == target.get("title", "")
        if same_role and same_title:
            return None
        role = str(focus.get("role", "") or "")
        if not _takes_text(role):
            # The corrective action is ctrl+a then backspace. In a text field that
            # removes what was typed; in a list it selects everything, and in some views
            # backspace navigates. A repair that does the wrong thing in the wrong
            # control is worse than the mistake it was correcting, because now there
            # are two. So the removal is sent only where text can live.
            return Outcome(
                False,
                detail=(
                    f"the text went into {role or 'another control'}"
                    f"{' ' + repr(focus.get('title')) if focus.get('title') else ''} instead of "
                    f"#{decision.element} ({target.get('role') or 'a control'}), and I did not remove it "
                    "because that control is not a text field"
                ),
            )
        removed = self._remove_text(frame)
        return Outcome(
            False,
            detail=(
                f"the text went into {focus.get('role') or 'another control'}"
                f"{' ' + repr(focus.get('title')) if focus.get('title') else ''} instead of "
                f"#{decision.element} ({target.get('role') or 'a control'}), and {removed}"
            ),
        )

    def _remove_text(self, frame: Any) -> str:
        """Select what is in the focused control and delete it. Says what it could confirm.

        The same executor every other line goes through, and the field is read back
        afterwards: an undo nobody checked is the thing this lane exists to stop.
        """
        from drishti.engine.commands import Command

        for keys in (["ctrl", "a"], ["backspace"]):
            removal = Command(verb="press", args={"keys": keys}, raw="press " + "+".join(keys))
            # The same gate every other line meets. This pair is a press of Ctrl+A and
            # then Backspace on whatever has focus, which is the destroy class, and it
            # used to reach the executor without the gate being asked at all.
            refused = self._refused(removal, frame)
            if refused:
                return f"I did not remove it: {refused}"
            _run(self.executor.execute(removal, frame))
        held: Any = None
        try:
            from drishti.structure import uia_win

            reader = getattr(uia_win, "focused_value", None)
            if callable(reader):
                held = reader()
        except Exception:
            held = None
        if held is None:
            return "I sent the removal but could not read the field back to confirm it"
        if not held.strip():
            return "I removed it"
        return "I sent the removal but the field still shows something"

    def _ask_for_a_fresh_table(self) -> None:
        """Ask the session for one fresh element read before the control is compared.

        A failed ask is not a failure of the press: the table stays what it was and the
        check answers what it always answered about a control it could not read again -
        unverified, not ok. What must not happen is the ask being skipped and the answer
        still being given, which is the state this lane shipped for a day: the control was
        read twice from the same table and the second read was called evidence.
        """
        ask = getattr(self, "reread_elements", None)
        if not callable(ask):
            return
        try:
            ask()
        except Exception as exc:  # noqa: BLE001 - an unread table is a finding, not a crash
            _trace(f"the element table could not be read again before the press check: {exc}")

    def _after_press(self, decision: Decision, outcome: Outcome, before: Any) -> Outcome:
        """Did the click on this control change the control?

        The one effect a press can be held to without a picture: the control's own
        state. Gone is an effect - a dialog that closed is a click that worked. A new
        name, a new value, a new position, a different set of actions, or going from
        usable to unusable are all effects. The same state is not evidence of anything
        and is not called a failure either: a control can act without changing itself,
        and the frame change check still decides whether the task is done.

        Nothing read at all is the third answer, and it is the one this lane had
        before: sent, and unverified.

        Only the first answer is ok. An unconfirmed press is not a failure of the
        product and it is not a success either, and the two that are not a success say so
        in their own sentence and hand the turn back for a fresh look - a press reported ok
        with nothing behind it is how a run carries on as if the application had acted.
        """
        if not before:
            # Nothing was read before the press, so there is nothing to compare against
            # afterwards. The line went out; that is all this can say, and saying it as ok
            # would be the same false success the gate above was fixed for.
            return Outcome(
                False,
                verified=False,
                sent=outcome.sent,
                shown=outcome.shown,
                replan=True,
                detail=f"{outcome.detail}, and nothing was read before or after it, so it is posted and unverified",
                note=(
                    "the press went out and nothing was read to confirm it. Look at the screen "
                    "before pressing it again."
                ),
            )
        self._ask_for_a_fresh_table()
        end = time.monotonic() + PRESS_AFTER_WAIT_S
        while True:
            after = self._element_state(decision.element)
            if after is not None and after != before:
                return Outcome(
                    True,
                    verified=True,
                    sent=outcome.sent,
                    shown=outcome.shown,
                    # The control was read before and after and it changed: the
                    # application said so itself.
                    witness="the control changed afterwards",
                    detail=f"{outcome.detail}, and the control changed afterwards",
                )
            if time.monotonic() >= end:
                seen = (
                    "the control could not be read back" if after is None else "the control looks the same afterwards"
                )
                return Outcome(
                    False,
                    verified=False,
                    sent=outcome.sent,
                    shown=outcome.shown,
                    replan=True,
                    detail=(f"{outcome.detail}, and {seen}, so nothing here says the application received it"),
                    note=(
                        f"the press on #{decision.element} was posted and {seen}, so it is not "
                        "confirmed. Look at the screen and say what changed; do not press it "
                        "again without looking."
                    ),
                )
            time.sleep(PRESS_AFTER_INTERVAL_S)

    def _element_known(self, element: int) -> bool:
        """Is this element number in the table the turn was shown?"""
        table = self._rows()
        if table is None:
            return False
        if isinstance(table, Mapping):
            return element in {int(key) for key in table}
        return any(int(getattr(item, "id", getattr(item, "eid", -1)) or -1) == element for item in table)

    def _element_payload(self, element: int) -> dict[str, Any]:
        """The element as the client's command carries it."""
        table = self._rows()
        item: Any = None
        if isinstance(table, Mapping):
            item = table.get(element)
        elif table is not None:
            for candidate in table:
                if int(getattr(candidate, "id", getattr(candidate, "eid", -1)) or -1) == element:
                    item = candidate
                    break
        if isinstance(item, Mapping):
            return dict(item)
        if item is None:
            return {"id": element}
        payload: dict[str, Any] = {"id": element}
        for key in ("role", "name", "value"):
            value = getattr(item, key, "")
            if value:
                payload[key] = value
        return payload

    def _model_failed(self, exc: BaseException) -> ModelFailed:
        """The model call could not be made, said in a sentence a person can act on.

        The adapter's own account of the failure wins when it has one: it says
        whether the request ever reached the model, and whether asking again can
        help. Without it (a provider that is not ours, a bug in our own code) the
        exception's words are all there is, and they are still better than the
        class name alone.
        """
        name = self._model_name()
        sentence, named = ending(exc, provider=name)
        if not named:
            # Nothing classified it: the exception's words are all there is, and the
            # model still has to be in the sentence, because that is the one fact a
            # person needs to fix it.
            reason = " ".join(str(exc).split())[:200]
            sentence = f"the model call to {name or 'the provider'} failed" + (f": {reason}" if reason else "")
            named = name
        self._failed_model = named
        _trace(sentence)
        return ModelFailed(sentence, model=named)

    def _stream(self, messages: Sequence[Message]) -> list[str]:
        """Read the provider's stream to the end, collecting whole lines.

        This is the only place a model call is read, so this is where it is bounded:
        a provider that never yields a token cannot leave a task active with no
        reason. Two bounds, both from config: a first-token bound, because a person
        watching the pill cannot tell a slow model from a dead one, and a bound on
        the whole reply. One retry, then the task ends with a sentence.
        """
        attempts = 2
        for attempt in range(1, attempts + 1):
            try:
                return self._stream_once(messages)
            except ModelTimeout as exc:
                _trace(f"model call {attempt}/{attempts} gave no answer: {exc.which} after {exc.waited:.1f}s")
                if attempt == attempts:
                    raise
        return []

    def _model_name(self) -> str:
        """The model this run is calling, as the config names it."""
        for source in (self.config, self.cfg):
            spec = getattr(source, "provider", "") if source is not None else ""
            if spec:
                return str(spec)
        spec = getattr(self.provider, "spec", "") or getattr(self.provider, "name", "")
        return str(spec)

    def _model_bounds(self) -> tuple[float, float]:
        """The two bounds on one model call, in seconds, read from config.

        Declared on both config objects a caller can build, so a build that forgets
        them is a missing field that raises, not a silent default that answers.
        """
        first = float(self.config.model_first_token_s or FIRST_TOKEN_S)
        total = float(self.config.model_call_timeout_s or MODEL_CALL_S)
        return first, total

    def _stream_once(self, messages: Sequence[Message]) -> list[str]:
        first, total = self._model_bounds()
        heartbeat = getattr(self, "heartbeat", None)
        if callable(heartbeat):
            heartbeat("waiting on the model")
        try:
            stream = self._planner_call(messages)
        except OutputBudgetExhausted:
            raise
        except Exception as exc:  # noqa: BLE001 - every provider failure is the same fact here
            raise self._model_failed(exc) from exc
        lines: list[str] = []
        buffer = ""
        try:
            for chunk in _bounded(stream, first_s=first, total_s=total):
                buffer += chunk
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    lines.append(line)
        except OutputBudgetExhausted:
            raise
        except (ProviderError, httpx.HTTPError) as exc:
            # The call was made and the reply broke: the same ending as a call that
            # could not be made, with the adapter's own account of which it was. A
            # raw httpx exception here used to leave the run as "Task failed:
            # ConnectError(...)", with no model named.
            raise self._model_failed(exc) from exc
        if buffer.strip():
            lines.append(buffer)
        return lines

    def _execute(self, decision: Decision) -> Outcome:
        _trace(f"line handed to the sink: verb={decision.verb} line={decision.raw!r}")
        # Which element the text went into, kept for the next line: a Return that follows
        # a `type #N` is a commit of that text, and the field it commits is #N. The safety
        # gate already rules that way ("type #1 ..., press return is one job"), and the
        # Return rule reads the same fact to know what the field is. Any other line clears
        # it, so a click in between means the focus is unknown again.
        self._typed_element = decision.element if decision.verb == "type" and decision.on_element else None
        try:
            outcome = self._execute_traced(decision)
        except BaseException as exc:
            import traceback

            _trace(f"line raised {type(exc).__name__}: {exc}\n{traceback.format_exc()}")
            raise
        _trace(f"sink returned for {decision.raw!r}: ok={outcome.ok} detail={outcome.detail!r}")
        self._work_step(decision, outcome)
        return outcome

    # -- what this machine did ---------------------------------------------

    def _work_begin(self, task: str) -> None:
        """Start the record of one run: its words, its app, the window it started from."""
        self._work_task = str(task or "")
        self._work_steps = []
        self._work_stopped = ""
        self._work_app = ""
        self._work_window = ""
        try:
            self._work_app = str(self._front_app() or "")
        except Exception:
            self._work_app = ""
        frame = None
        try:
            ring = getattr(self, "ring", None)
            frame = ring.newest() if ring is not None else None
        except Exception:
            frame = None
        meta = getattr(frame, "meta", None)
        if isinstance(meta, dict):
            title = meta.get("title") or meta.get("window") or ""
            self._work_window = str(title or "")
            if not self._work_app:
                self._work_app = str(meta.get("app") or "")

    def _work_step(self, decision: Any, outcome: Any) -> None:
        """Remember one line that reached the screen.

        A line the gate refused never reached the client, so it is not a step this
        machine took and repeating it would be repeating something that never happened.
        """
        if self.work is None:
            return
        if not (getattr(outcome, "sent", False) or getattr(outcome, "ok", False)):
            return
        control = None
        try:
            element = int(getattr(decision, "element", 0) or 0)
        except (TypeError, ValueError):
            element = 0
        if element:
            control = self._named_control(element)
        from drishti.workmemory import step_from

        self._work_steps.append(step_from(decision, control))

    def _work_end(self, result: Any) -> None:
        """Write the record of the run that just ended. Never raises into the run.

        The memory is a record of the work, not a condition of it: a folder that cannot
        be written loses the record and nothing else.
        """
        steps = self._work_steps
        task = self._work_task
        self._work_steps = []
        self._work_task = ""
        if self.work is None or not task:
            return
        from drishti.workmemory import FAILED, STOPPED, note_run

        status = _WORK_STATUS.get(str(getattr(result, "status", "") or ""), FAILED)
        detail = str(getattr(result, "error", "") or "")
        if status == STOPPED and not detail:
            detail = self._work_stopped
        try:
            self.work.record(
                note_run(
                    asked=task,
                    app=self._work_app,
                    window=self._work_window,
                    result=status,
                    detail=detail,
                    steps=steps,
                )
            )
        except Exception:  # a memory that cannot be written is no memory
            return

    def _stale_line(self) -> str:
        """Why this line may not be posted from the frame the model was shown, or "".

        The age is measured from the frame's own capture time, not from when it
        arrived, so a picture Windows had already queued before the last action
        reads as the old picture it is. With no frame shown there is nothing to be
        stale: the line did not come from a picture.

        A change-gated capture keeps one frame while the screen holds still, so the
        capture time alone is the age of the picture's first sighting, not of the
        screen. The last look that confirmed these pixels still match the screen is
        read live from the ring and used when it is later: a screen that has not
        moved is the safest one to click on, and refusing it was the bug this fixes.
        """
        if self._shown is None or self.clock is None:
            return ""
        found = staleness(self._shown, self.clock.now(), verified=self._verified_for(self._shown))
        return found.detail if found.stale else ""

    def _held_still_s(self, frame: OurFrame | None) -> float | None:
        """When the screen was last seen holding this frame's pixels, or None.

        The ring keeps the unbroken run of frames the client's own gate says are the
        same picture (`ring.unchanged_run`). A frame the model was shown inside that run
        is a frame whose pixels are still the screen, however long the model took to
        answer - which is the fact that makes a slow local model usable at all. A frame
        taken before the run began is not: the screen changed after it was captured, and
        that answer is None.
        """
        if frame is None:
            return None
        ring = getattr(self, "ring", None)
        ask = getattr(ring, "held_still_at", None)
        if not callable(ask):
            return None
        found = ask(captured_s(frame))
        return float(found) if isinstance(found, (int, float)) and not isinstance(found, bool) else None

    def _verified_for(self, frame: OurFrame) -> float | None:
        """When the client last checked this frame's pixels, read from the ring.

        The frame the model was shown is a copy, and the client keeps checking the
        same picture while the screen holds still. The stamp lives on the ring's own
        frame, so it is looked up by sequence rather than read from the copy: a copy
        made two seconds ago cannot know about a look made since.
        """
        # The frame's own record first: a look this brain took and stamped on it.
        held = verified_s(frame)
        if held is not None:
            return held
        # Then the client's own answer, kept by the session as a run of matching frames.
        # It is asked by the frame's capture time rather than by looking the frame up in
        # the ring: the ring holds eight frames, and a model turn of forty seconds leaves
        # the frame it was shown far outside them - which is why this lookup answered
        # None on every slow machine and the line was refused for the picture's age.
        return self._held_still_s(frame)

    def _look_first(self) -> None:
        """Ask for one fresh look at the screen before a coordinate line goes out.

        Nothing here may turn "could not look" into "the screen has not moved": a
        client with no capture to ask, or a capture thread that has stopped, leaves
        the age as it was and the stale check refuses the line.
        """
        if not callable(self.look):
            return
        self.look()

    def _shown_age_s(self) -> float | None:
        """How old the frame the model was shown is, in seconds, or None when unknown.

        The same reading `_stale_line` refuses on, without the sentence: a caller that
        wants to say how old the picture was rather than refuse it asks here.
        """
        if self._shown is None or self.clock is None:
            return None
        found = age_ms(self._shown, self.clock.now(), verified=self._verified_for(self._shown))
        return None if found is None else found / 1000.0

    def _held_still_note(self, decision: Decision) -> str:
        """The suffix a line carries when the client's gate says the screen held still.

        A coordinate line is allowed past the age bound only by this fact, and a person
        reading the log must be able to tell a click on a fresh look from a click on a
        picture that was old but whose pixels the client says have not moved since.
        """
        if decision.on_element or self._shown is None or self.clock is None:
            return ""
        # The picture's own age, without the run: a line the bound would have refused.
        raw = age_ms(self._shown, self.clock.now())
        if raw is None or raw <= STALE_AFTER_MS:
            return ""
        held = self._held_still_s(self._shown)
        if held is None:
            return ""
        age = raw / 1000.0
        _trace(
            f"line {decision.summary()!r} was written from a frame {age:.1f} s old; the client's own gate says "
            f"the screen has held those pixels since, last confirmed {max(0.0, self.clock.now() - held):.1f} s ago"
        )
        return " (the screen held still since that frame was taken)"

    def _element_line_is_old(self, decision: Decision) -> None:
        """Say that an element line was carried past the age bound, and why it may be.

        The bound exists because a line read from a picture is a claim about where a
        pixel is now. An element line is a different claim: it names a control, and the
        control is read again and compared with the identity it had (`sink._control_moved`
        -> `session.list_for_action`, which reads the window when the list is past its
        own bound and refuses when it cannot). So the picture's age is not what decides
        whether it is safe, and a person reading the log is told which guard was applied.
        """
        age = self._shown_age_s()
        if age is None or age * 1000.0 <= STALE_AFTER_MS:
            return
        _trace(
            f"element line {decision.summary()!r} was written from a frame {age:.1f} s old; it names a control, "
            "so the age bound does not apply and the control is read again before it acts"
        )

    def _execute_traced(self, decision: Decision) -> Outcome:
        if decision.verb in COORDINATE_VERBS:
            self._look_first()
        # The age bound is for lines that aim at a pixel. An element line names a
        # control and is re-read before it acts, so refusing it for the picture's age
        # refused a slow model every line while buying nothing: the vendored engine
        # (`bridge.is_stale`) has always exempted element lines for this reason.
        if decision.on_element:
            self._element_line_is_old(decision)
        else:
            stale = self._stale_line()
            if stale:
                # Not a failure of the app and not a refusal by the gate: the plan was
                # written from a screen that is no longer the screen. The model is told
                # in those words, which is what makes it look again instead of repeating,
                # and the result itself says so - the reason belongs to the line that hit
                # it, not to a rule applied to failures in general.
                return Outcome(
                    False,
                    detail=stale,
                    refused=True,
                    replan=True,
                    note=f"the screen changed before that line was sent ({stale}). Look at it again and choose another route.",
                )
        if decision.verb == "ink":
            return self._execute_ink(decision)
        if decision.on_element:
            return self._execute_on_element(decision)
        named = self._nameable_under(decision)
        if named is not None:
            # THE RULE FOR COORDINATES, in one place:
            # a coordinate click is sent at a pixel only where the table cannot name what
            # is there. A canvas, a video, a game, a drawn region - those have no
            # accessible name, and a pixel is the honest route to them. A control the
            # table numbers is pressed by name, and the answer says so. The line still
            # runs under the tier of the pixel click that was written, so the substitution
            # can only raise the bar. A stale index is refused, never pressed.
            index, element = named
            from drishti.engine.commands import element_describe

            what = element_describe(element)
            # The control is pressed by name, and the answer says so. A person who said
            # "click the button that counts its presses" cannot see the difference between
            # the pixel they aimed at and the control it landed on, so declining to press
            # it spends a turn - and in a one-shot run the whole task - defending a
            # distinction they never asked for. What the rule is for is that the product
            # does not guess at a control it can name; the way to honour that is to press
            # the control it named.
            #
            # The tier is the pixel line's, not the named press's: the substitution may
            # raise the bar and never lower it, so an app set to refuse a pixel click does
            # not get one because the control under the point happened to have a name.
            named_decision = replace(decision, element=index)
            named_decision = _with_tier_floor(named_decision, "changing")
            outcome = self._execute_on_element(named_decision)
            if outcome.ok:
                outcome.detail = (
                    f"the point ({decision.x}, {decision.y}) was on {what}, which is #{index} in the table, "
                    f"so it was pressed by name rather than at a pixel"
                )
            return outcome
        verb = VERB_FOR_SINK.get(decision.verb)
        if verb is None:
            return Outcome(False, detail=f"this engine cannot send {decision.verb!r} to the client yet")
        frame = self.ring.newest()
        command = _command_for(decision, verb, frame)
        if getattr(self._screen_planner, "active", False):
            command.origin = Source.SCREEN_PROPOSAL
        _trace(f"line safety check: verb={decision.verb}")
        refused = self._refused(command, frame)
        if refused:
            return Outcome(False, detail=refused, safety=True)
        _trace(f"line passed safety; waiting for execution result: verb={decision.verb}")
        result = _run(self.executor.execute(command, self.ring.newest()))
        error = getattr(result, "error", None)
        if error:
            if str(error) == NO_ACKNOWLEDGEMENT:
                # Posted, and the client never answered. `sent` is the truth about this
                # line, and `unacknowledged` is what the loop needs to stop rather than
                # route around it: a repair or a retry here sends the line again.
                return Outcome(False, detail=str(error), sent=True, unacknowledged=True)
            return Outcome(False, detail=str(error))
        if decision.verb in NON_ACTING_VERBS:
            # Sent, and it changes nothing on the screen: a task list note, an
            # inspect rectangle. Counted as an action it would let a task end done
            # on lines that never touched the app.
            return Outcome(True, verified=False, detail=f"sent {verb} (not an action)")
        if decision.verb in TYPING_VERBS:
            return self._outcome_typed(result, decision, f"sent {verb}")
        outcome = self._outcome(result, f"sent {verb}{self._held_still_note(decision)}")
        landed = self._landed(decision)
        if landed:
            outcome.detail = f"{outcome.detail}, and it landed on {landed}"
        elif decision.verb in ("click", "double") and not decision.on_element and self._rows():
            # A point the table names nothing at. It is a legitimate line - a canvas, a
            # cell, a row - but "sent click" is the sentence that let a click on empty
            # screen read as work. The aim is what this can say, so it says the aim.
            outcome.detail = (
                f"{outcome.detail} at ({decision.x},{decision.y}), and nothing in the table is there to name"
            )
        return outcome

    def _outcome_typed(self, result: Any, decision: Decision, detail: str) -> Outcome:
        """A typed line, judged by the field when the client could read it back.

        Every other action lane has only the client's word for it. A typed field has
        a value, the client reports it in `observed.text`, and that is an effect the
        loop can hold: the text is either in the field or it is not. So this is the
        one action lane that may count.

        Two rules, because the two answers are not symmetric. A field that shows the
        text is verified - something was observed and it agrees. A field that was read
        and does not show it is a failure, not an unverified step: the input was
        posted and the effect is missing, which is what the person needs told. No
        read-back at all leaves the line sent and unverified, because nothing was
        observed either way, and the client's ack alone never counts.

        The field's value is compared, never quoted. It can hold a password, and a
        sentence is not worth putting one in the history.
        """
        from drishti import readback

        outcome = self._outcome(result, detail)
        if not outcome.sent:
            return outcome
        typed = decision.text or ""
        shown = getattr(result, "shown", None)
        state = outcome.observed.get("read_back")
        if state == readback.UNREADABLE:
            outcome.detail = self._how(result, readback.TYPING_UNREADABLE)
            outcome.readback_unreadable = True
            return outcome
        if state not in (readback.MATCH, readback.DIFFERS):
            if not isinstance(shown, str):
                return outcome  # older clients did not report why there is no value
            state = readback.MATCH if normalise(typed) and normalise(typed) in normalise(shown) else readback.DIFFERS
        outcome.observed = {**outcome.observed, "read_back": state}
        outcome.shown = shown if isinstance(shown, str) else None
        outcome.undo = typing_evidence(typed, outcome.shown)
        if state == readback.MATCH:
            outcome.verified = True
            # The field was read and it holds the text: the application's own answer,
            # and stronger evidence than any picture of it.
            outcome.witness = "the field shows the text"
            outcome.detail = self._how(result, f"{detail}, and the field shows it")
        else:
            outcome.ok = False
            outcome.detail = self._how(
                result, "the field does not show the text that was typed into it, so I did not count it"
            )
        return outcome

    def _execute_ink(self, decision: Decision) -> Outcome:
        """A drawing line: the client's overlay paints it, and nothing on screen changes."""
        shape = decision.target.split()[0] if decision.target else ""
        if shape not in INK_FOR_SINK:
            return Outcome(False, detail=f"the client has no overlay shape called {shape!r}")
        command = _ink_command(decision, shape, self.ring.newest())
        refused = self._refused(command, self.ring.newest())
        if refused:
            return Outcome(False, detail=refused, safety=True)
        result = _run(self.executor.execute(command, self.ring.newest()))
        error = getattr(result, "error", None)
        if error:
            if str(error) == NO_ACKNOWLEDGEMENT:
                # Posted, and the client never answered. `sent` is the truth about this
                # line, and `unacknowledged` is what the loop needs to stop rather than
                # route around it: a repair or a retry here sends the line again.
                return Outcome(False, detail=str(error), sent=True, unacknowledged=True)
            return Outcome(False, detail=str(error))
        return self._outcome(result, f"sent ink {shape}")

    def _execute_on_element(self, decision: Decision) -> Outcome:
        """An element line: the client acts on the element itself, not on pixels."""
        if not self._element_known(decision.element):
            # The table the line names is not the table on screen any more: the same
            # kind of failure as a stale frame, and the same answer - look again.
            return Outcome(
                False,
                detail=f"element {decision.element} is not in the table this turn was shown",
                replan=True,
                note=(
                    f"element {decision.element} is not on the screen this turn was shown. "
                    "Look at it again and choose another route."
                ),
            )
        command = _element_command(decision, self._element_payload(decision.element), table=self._table_id())
        if getattr(self._screen_planner, "active", False):
            command.origin = Source.SCREEN_PROPOSAL
        refused = self._refused(command, self.ring.newest())
        if refused:
            return Outcome(False, detail=refused, safety=True)
        if decision.verb in TYPING_VERBS:
            # Before the read-back judges what was typed, ask where it landed: text in
            # the wrong window is removed there rather than reported as a success.
            stray = self._landed_elsewhere(decision, self.ring.newest())
            if stray is not None:
                return stray
        # `press #N` is an element line whose verb is "press": the control-state check is
        # the same one the pixel verbs get, and leaving it out is what made every element
        # press report ok with nothing behind it.
        before = self._element_state(decision.element) if decision.verb in ELEMENT_PRESS_VERBS else None
        result = _run(self.executor.execute(command, self.ring.newest()))
        error = getattr(result, "error", None)
        if error:
            if str(error) == NO_ACKNOWLEDGEMENT:
                # Posted, and the client never answered. `sent` is the truth about this
                # line, and `unacknowledged` is what the loop needs to stop rather than
                # route around it: a repair or a retry here sends the line again.
                return Outcome(False, detail=str(error), sent=True, unacknowledged=True)
            return Outcome(False, detail=str(error))
        if before is not None:
            # The control's own state, before and after: an effect observed, not the
            # client's word that the line ran.
            sent = self._outcome(result, self._element_detail(result, command, decision))
            return self._after_press(decision, sent, before)
        if decision.verb in TYPING_VERBS:
            # An element line types into a field too, and the field is read back the
            # same way: the client reports the element's value in `observed.text`.
            return self._outcome_typed(result, decision, self._element_detail(result, command, decision))
        return self._outcome(result, self._element_detail(result, command, decision))

    def _element_detail(self, result: Any, command: Any, decision: Decision) -> str:
        """The sentence for an element line, with the read it was checked against.

        The sink compares the control with a list it may have read again just now
        (`list_for_action`). When it did, the line acted on a read taken at the moment
        of the action rather than on the one the model was shown, and a person reading
        the log must be able to tell the two apart.
        """
        detail = f"sent {command.verb} #{decision.element}"
        observed = getattr(result, "observed", None)
        checked = observed.get("control_check") if isinstance(observed, dict) else None
        return f"{detail} ({checked})" if isinstance(checked, str) and checked else detail

    def _how(self, result: Any, detail: str) -> str:
        """The detail with how the line reached the app, when the client said.

        Background mode's whole claim is that the pointer and the focus did not move,
        and a claim is only worth something if the step says whether it held. The
        client reports it in the ack (`pointer`, `window`, `because`); this puts the
        same sentence in the trace and the journal that the pill shows under the row.
        A client that says nothing about the pointer gets no sentence rather than a
        comfortable one.
        """
        observed = getattr(result, "observed", None)
        seen = observed if isinstance(observed, dict) else {}
        from drishti.act.background import honest

        said = honest(seen)
        return f"{detail} ({said})" if said else detail

    def _outcome(self, result: Any, detail: str) -> Outcome:
        """What the sink's answer is worth, which is less than it looks.

        Nothing may be counted as verified by a self-report: not the model's own
        line, not the client's own words. A dry run answers every line with "would
        run ..." and posts nothing, so its ack is a plan and not an effect. The
        action lanes below still rest on the client's acknowledgement, which is
        why the trace marks them "sent"; only a lane that checks an effect (a file
        read back, a field read back, a frame that changed) may count.
        """
        observed = getattr(result, "observed", None)
        seen: dict[str, Any] = observed if isinstance(observed, dict) else {}
        detail = self._how(result, detail)
        if getattr(result, "planned", False):
            # A dry run answers every line with "would run ...": nothing was posted, so
            # there is nothing to verify and nothing sent.
            return Outcome(True, verified=False, sent=False, detail=f"planned, not sent ({detail})", observed=seen)
        # The client accepted the line. That is the acknowledgement, and it is all this
        # lane has: it says the input was posted, not that the screen changed. Marking
        # it verified is how an ack came to count as a result - the trace then said "ok"
        # over a step nothing had checked. The effect is judged where it can be: the
        # frame change check at done, and the lanes that read a value back.
        return Outcome(True, verified=False, sent=True, detail=detail, observed=seen)

    # -- the vendored shape -------------------------------------------------

    async def run_with_plan(self, task: str, steps: Sequence[str]) -> Result:
        """Run exactly these steps: the approved plan, with no second ask of the model."""
        return await self.run(task, plan=list(steps))

    async def run(self, task: str, plan: Sequence[str] | None = None) -> Result:
        """Run one task, and keep what it did.

        The record is written however the run ends - finished, stopped, failed - because
        the runs a person wants to ask about afterwards include the ones that did not
        work. A memory that could not be written never changes what the run returns.
        """
        self._work_begin(task)
        result: Result | None = None
        try:
            result = await self._run(task, plan)
            return result
        finally:
            self._work_end(result)

    async def _run(self, task: str, plan: Sequence[str] | None = None) -> Result:
        """Run one task, and return a result the caller can compare with the default.

        `plan` is the approved plan, when there is one: the run then executes its steps
        and asks the model nothing, so what runs cannot differ from what was approved. A
        step that does not work ends the run with that sentence instead of asking for a
        new plan (`engine/loop.py`), because a step that is not in the plan has not been
        approved.
        """
        handed_back = self._handed_back(task)
        if isinstance(handed_back, Result):
            return handed_back
        briefing = ""
        if handed_back is not None:
            task, briefing = handed_back
        frame = self._next_frame()
        if frame is None:
            # The capture starts when the task starts, so the first frame is not
            # there yet: reading the ring once and giving up is why a run reported
            # "no frames captured" a few milliseconds after it started capturing.
            waiter = getattr(self.ring, "wait_first", None)
            if waiter is not None:
                first = await waiter(timeout=5.0)
                if first is not None:
                    frame = self._next_frame()
        if frame is None:
            return Result(
                "error",
                error=(
                    "no frames captured: Drishti is not getting the screen, so there is nothing to read. "
                    "Run `drishti capture-probe` and it names which capture layer is missing."
                ),
            )
        # A run that can see the screen only if the ring keeps handing it frames:
        # `_LiveFrames` reads the newest frame each turn instead of the one this run
        # started from, which is what makes a change check possible at all.
        # `self.cfg`, not `self.config`: __post_init__ fills cfg with a default
        # BrainConfig when the caller passed none, so the switch is always read
        # from an object that has it. The fallback is True for the same reason the
        # field defaults True - a missing setting must not quietly turn the check
        # off, which is exactly what happened while this read `config` with a
        # False default and the session never put the field on it.
        live = bool(getattr(self.cfg, "done_needs_change", True))
        capture: Any = _LiveFrames(self) if live else _OneFrame(frame)
        loop = EngineLoop(
            capture=capture,
            decide=self._decide if plan is None else self._planned(plan),
            plan_driven=plan is not None,
            execute=self._execute,
            # The guard keys on the control the press will act on, resolved by the same
            # lookup that decides the press (`_nameable_under`), so one physical press
            # cannot have two keys.
            control_of=self._control_key,
            focus_role=self._focus_role,
            secure_field=self._secure_field_shown,
            min_area=self._min_area(),
            # The mode's own cap, which the session and the CLI both put on the config
            # through `Config.turns_for`. The fallback is the product's default and not
            # the six this used to be: a config built without a number (a bench, a test)
            # was silently capped at six while every real run said thirty.
            max_steps=int(getattr(self.config, "max_turns", 0) or DEFAULT_MAX_TURNS),
            changed=self._changed_since(frame) if live else None,
            # The same window the done check uses: a screen that has not changed yet
            # is waited for rather than concluded about, and a screen that never
            # changes still ends the run at the bound instead of hanging.
            still_wait=float(getattr(self.config, "app_response_timeout_s", 1.5) or 0.0),
            # The same wait also asks the element table: a window can hold its pixels
            # still while its controls are still arriving, and the model must not be
            # shown half a table as a settled screen. No table, no second reader.
            tree=self._tree_signature if live else None,
            # The app the client reports in front. Only a session can answer it; a bench
            # or a test builds this brain without one, and the wait for an opened app is
            # then simply not available rather than guessed at from the frame.
            frontmost=getattr(self, "frontmost_app", None),
            # The brain keeps its stderr as brain.log, which is where a wait that expired
            # has to be readable afterwards. Redacted like every other line this file
            # prints: a window title can carry a name.
            log=lambda message: print(redact(message), file=sys.stderr, flush=True),
            # A verdict is installed only where one can be asked - see
            # `_verdict_available`, which is where the table tier and the model tier are
            # weighed. Installing one that can only answer None would turn every done on
            # a table-less client into "no verdict", which is why this was once
            # `live and self._rows()` and why the model tier was missing from it.
            verify=self._done_verdict(task) if (live and self._verdict_available()) else None,
            done_threshold=float(getattr(self.config, "done_threshold", 0.5) or 0.5),
            journal=self._journal(),
            # What a handed-back task knows before its first turn: the lines that
            # already ran and what changed while the person had the machine.
            briefing=briefing,
        )
        # The engine loop is synchronous and the session's loop must keep
        # reading the client while it runs: a line is only posted once the
        # client acknowledges it, and a blocked loop never sees that ack.
        global _MAIN_LOOP, _MAIN_LOOP_THREAD
        running = asyncio.get_running_loop()
        _MAIN_LOOP = running
        _MAIN_LOOP_THREAD = threading.get_ident()
        # The frame this task is decided on is also the frame its change is measured
        # from: one read, handed to both.
        self._trace_start(task, lane="planner", start=frame)

        def screen_run() -> Any:
            # Keep authority on the thread that executes actions. Cancelling
            # the awaiter does not change a model action into a direct one.
            self._screen_planner.active = True
            try:
                return loop.run(task)
            finally:
                self._screen_planner.active = False

        try:
            run = await running.run_in_executor(None, screen_run)
        except (ProviderError, httpx.HTTPError) as exc:
            # A provider failure the loop did not turn into its own ending: the last
            # boundary before it reaches a person as a class name.
            sentence, model = ending(exc, provider=_provider_name(self.provider))
            _trace(f"model call failed: {sentence}")
            return Result("error", error=sentence, failed_model=model)
        except BaseException as exc:
            import traceback

            _trace(f"loop raised {type(exc).__name__}: {exc}\n{traceback.format_exc()}")
            raise
        finally:
            _MAIN_LOOP = None
        self.said.extend(run.said)
        # The loop's own ending, kept for the record: it is where "interrupted (user
        # input)" lives, and that sentence is the difference between a run the person
        # stopped and one that failed.
        self._work_stopped = str(run.stopped or "")
        _trace(
            f"loop ended: stopped={run.stopped!r} detail={run.detail!r} "
            f"steps={[st.line() for st in run.steps]} said={run.said!r}"
        )
        if run.stopped == "model failed":
            # The call could not be made. Before the "nothing happened" check below,
            # because nothing happened for a reason and that reason names the model.
            return Result(
                "error",
                error=run.detail or "the model call failed",
                turns=run.turns,
                failed_model=run.model or self._failed_model,
                refusals=list(run.refusals),
            )
        if run.stopped == "no answer from the model":
            # Before the "nothing happened" check below: nothing happened because
            # nothing came back, and that is what the person has to read.
            return Result("timeout", error=run.detail or "the model did not answer")
        if not run.steps and not run.said:
            # A task that did nothing at all is not a finished task: no line to the
            # client and nothing said to the user. That is the shape of the typing
            # defect - the task was marked done with no line behind it and nobody
            # told. A task that only answered with a say line is a real answer and
            # stays done, which is why both are checked.
            return Result(
                "error",
                error=f"no line was sent for {task!r}: {run.stopped or 'the loop stopped without acting'}",
            )
        status = STATUS.get(run.stopped, "error")
        if run.stopped == "done with nothing sent" and run.steps:
            # Every line went out and none of them was an action that could be
            # checked: a dry run. Not a success, and not a failure either - the
            # honest label is the one the CLI already has for this.
            status = "unverified"
        if run.stopped.startswith("interrupted"):
            status = "stopped"
        # A lane that observes nothing does not get to invent a verdict, and it does
        # not get to invent a refusal either. What it may not do - and what an
        # earlier version of this file did - is turn a carried-out run into
        # "unverified" because the change check is off.
        #
        # `done_needs_change` is a setting a person chooses. Its contract, in
        # config.py, is that off means the old behaviour: a done is taken on the
        # client carrying the lines out, with no screen verdict behind it. Renaming
        # that ending would make the setting mean "no task can ever finish", which is
        # not what it says and not what somebody who turned it off asked for. The
        # honest default is that the check is on; turning it off is choosing the
        # weaker evidence, knowingly.
        #
        if (
            not live
            and run.stopped == "done with nothing sent"
            and not any(getattr(step, "counts", False) for step in run.steps)
        ):
            # A dry run's done is a plan, not a verification: every line it wrote was
            # planned and none was sent, so nothing could have been observed either.
            # The result says "planned", the product's own word for a run that planned
            # and did not act.
            status = "planned"
        # An unverified run keeps the claim as its summary and says in plain words why
        # it was not marked done: the client shows that sentence and the History note
        # keeps it as "Not verified: <claim>". A refusal nobody is shown is the same
        # silent drop as a drawing line that vanishes.
        if status == "done":
            self._forget_handoff()
        elif any(step.sent for step in run.steps):
            # A run that stopped without finishing and touched the machine is the one a
            # person can hand back. Anything else has nothing to hand back.
            self._remember_handoff(task, run)
        error = run.detail if status in ("unverified", "stuck", "nothing sent", "asked") else None
        return Result(
            status=status,
            summary=run.done_summary,
            # Turns the model was asked, not steps it sent: one turn can send four
            # lines, and "stopped after 4 turns" has to be a number a person can check.
            turns=run.turns,
            commands=len(run.steps),
            error=error,
            failed_model=run.model or self._failed_model,
            refusals=list(run.refusals),
        )


def _provider_name(provider: Any) -> str:
    """The adapter's own name (`openrouter:google/x`), for a failure nobody named."""
    return str(getattr(provider, "name", "") or "")


def _trace(text: str) -> None:
    """One line of the plan runner's own account, on the brain's log."""
    print(f"engine: {redact(text)}", file=sys.stdout, flush=True)


def _bounded(stream: Any, *, first_s: float, total_s: float) -> Any:
    """The provider's chunks, with a first-token bound and an overall bound.

    The stream is consumed on its own thread so the caller can stop waiting: a
    provider that never yields cannot hold the loop. Both bounds raise ModelTimeout
    with a sentence for the person, and the chunk stream itself is unchanged.
    """
    import queue
    import threading

    items: "queue.Queue[object]" = queue.Queue()
    finished = object()

    def pump() -> None:
        async def consume() -> None:
            source = stream
            if isinstance(source, str):
                items.put(source)
                return
            if hasattr(source, "__await__"):
                source = await source
            if hasattr(source, "__aiter__"):
                async for chunk in source:
                    items.put(str(chunk))
            else:
                for chunk in source:
                    items.put(str(chunk))

        try:
            asyncio.run(consume())
        except BaseException as exc:  # a provider failure is the caller's to see
            items.put(exc)
        finally:
            items.put(finished)

    threading.Thread(target=pump, name="model-call", daemon=True).start()
    started = time.monotonic()
    saw_first = False
    while True:
        waited = time.monotonic() - started
        limit = total_s if saw_first else min(first_s, total_s)
        left = limit - waited
        if left <= 0:
            which = "the reply did not finish" if saw_first else "the model did not start answering"
            raise ModelTimeout(
                failure_row("no_answer").ending(which=which, limit=f"{limit:.0f}"),
                waited=waited,
                which=which,
            )
        try:
            item = items.get(timeout=min(left, 0.25))
        except queue.Empty:
            continue
        if item is finished:
            return
        if isinstance(item, BaseException):
            raise item
        saw_first = True
        yield item


def _client_ts(raw: Any) -> Any:
    """The client's own capture time for a frame, when it sent one.

    This is the only clock two frames may be ordered on, so the check has to be able
    to ask whether a frame carries it before it compares anything.
    """
    meta = getattr(raw, "meta", None)
    if isinstance(meta, dict):
        client = meta.get("client_ts")
        if isinstance(client, (int, float)) and client > 0:
            return client
    return None


def _captured_at(raw: Any) -> Any:
    """When the screen was photographed, not when the picture reached the brain.

    The session pushes every frame with its own clock - `Frame(payload, w, h,
    self.clock.now(), meta={"client_ts": ts, ...})` - so on a live session `t` is
    arrival order wearing a timestamp: a frame captured before the task and delivered
    after it has the later `t`, and ordering on it accepts a stale picture as the
    task's evidence. The client's own capture time travels in the frame's meta as
    `client_ts`, and that is what orders two frames. `t` is what a frame without one
    has instead, and the check only compares two `t`s when neither frame carries a
    client time: a `t` against a `client_ts` is two clocks, and the sequence number is
    the fallback there.
    """
    client = _client_ts(raw)
    if client is not None:
        return client
    return getattr(raw, "t", None)


def _image_of(frame: Any) -> Any:
    """The picture inside a frame, or None when it cannot be read.

    The done check holds both frames' JPEGs, so "did the screen change" can be
    measured from the pixels instead of from a region the client may never send.
    None on anything unreadable, so the check falls back to the region rule rather
    than inventing a verdict from a picture it could not open.
    """
    jpeg = getattr(frame, "jpeg", b"") or b""
    if not jpeg:
        return None
    try:
        from io import BytesIO

        from PIL import Image

        image = Image.open(BytesIO(jpeg))
        image.load()
        return image
    except Exception:
        return None


def _our_frame(raw: Any) -> OurFrame | None:
    """One of the ring's frames in the shape our loop reads."""
    if raw is None:
        return None
    width = getattr(raw, "width", None)
    height = getattr(raw, "height", None)
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        return None
    return OurFrame(
        width=width,
        height=height,
        jpeg=getattr(raw, "jpeg", b"") or b"",
        t=float(getattr(raw, "t", 0.0) or 0.0),
        display=getattr(raw, "display", None),
        meta=dict(getattr(raw, "meta", {}) or {}),
        seq=getattr(raw, "seq", None),
    )


class _LiveFrames:
    """A capture that hands back the newest frame the client sent, turn by turn.

    A screen agent that sees one picture per run cannot verify anything visual: the
    frame at done time would be the frame at action time, and a change check would
    always answer "nothing moved". This reads the ring instead, so each turn sees the
    screen as it is now. When the ring has nothing newer than the last frame handed
    out, the previous one is returned and `_changed_since` answers None rather than
    inventing a change.
    """

    def __init__(self, brain: Any) -> None:
        self.brain = brain
        self.last: OurFrame | None = None

    def newest(self) -> OurFrame | None:
        frame: OurFrame | None = self.brain._next_frame()
        if frame is None:
            return self.last
        self.last = frame
        return frame


@dataclass
class _OneFrame:
    """A capture that always hands back the same frame: one picture, no change."""

    frame: OurFrame

    def newest(self) -> OurFrame:
        return self.frame


# The loop a live session runs on, while one of our tasks is in flight. The
# engine loop is synchronous, so it runs in a worker thread; the client boundary
# belongs to the session's loop, which must stay free to read the client's
# acknowledgement. A coroutine for that boundary is scheduled onto this loop.
# The session's loop, and the thread it runs on. The engine's loop is synchronous and
# runs in a worker thread, so the provider's stream is pumped on the loop that owns its
# sockets and its lines cross a queue; the thread is recorded so a caller that is
# already on that loop is recognised and never made to wait on itself.
_MAIN_LOOP: Any = None
_MAIN_LOOP_THREAD: int | None = None


def _await_sync(make: Callable[[], Any]) -> Any:
    """Run an awaitable from synchronous code, even when a loop is already running.

    The loop of ours is synchronous on purpose - it is the part that decides and
    budgets, and a synchronous loop is testable without an event loop. The client
    boundary is async. So when the adapter is called from inside a running loop, the
    coroutine is driven in a worker thread rather than nested, which Python does not
    allow. The limit that comes with it is written down rather than hidden: a provider
    that binds its sockets to the outer loop must be driven by the caller, not here.
    """
    import asyncio
    import concurrent.futures

    def drive() -> Any:
        return asyncio.run(make())

    if _MAIN_LOOP is not None and _MAIN_LOOP.is_running():
        # Called from the engine's worker thread: the coroutine touches the
        # client connection, which belongs to the session's loop.
        return asyncio.run_coroutine_threadsafe(make(), _MAIN_LOOP).result()
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return drive()
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(drive).result()


class _LineFeed:
    """A provider stream read where its sockets live, handed on one line at a time.

    The engine's loop is synchronous and runs in a worker thread. The provider's stream
    belongs to the session's asyncio loop (or, on the command line, to a loop of its
    own), so it is pumped there and each completed line crosses a queue: the consumer
    waits for a line, not for the reply.

    A turn can end in the middle of a reply - a `done`, a refusal that cannot be
    retried, a step that failed. Closing the consumer's generator then cancels the pump
    and closes the stream, so a model is not left writing a plan nobody will read.
    """

    def __init__(self, stream: Any, *, first_s: float = FIRST_TOKEN_S, total_s: float = MODEL_CALL_S) -> None:
        self._stream = stream
        self._queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._cancel = threading.Event()
        self._future: Any = None
        # The two bounds live here because this is the only place a model reply is
        # read. A provider that never yields used to block this queue forever: the
        # task stayed active, no error was raised, and the person watching saw a pill
        # that looked alive. A first-token bound because a slow model and a dead one
        # look identical, and an overall bound because a reply can stall halfway.
        self._first_s = max(0.0, float(first_s))
        self._total_s = max(self._first_s, float(total_s))

    def lines(self) -> Iterator[str]:
        """Yield each complete line as it arrives; raise what the stream raised."""
        self._start()
        started = time.monotonic()
        saw_first = False
        try:
            while True:
                waited = time.monotonic() - started
                limit = self._total_s if saw_first else min(self._first_s, self._total_s)
                left = limit - waited
                if left <= 0:
                    which = "the reply did not finish" if saw_first else "the model did not start answering"
                    raise ModelTimeout(
                        failure_row("no_answer").ending(which=which, limit=f"{limit:g}"),
                        waited=waited,
                        which=which,
                    )
                try:
                    kind, payload = self._queue.get(timeout=min(left, 0.25))
                except queue.Empty:
                    continue
                saw_first = True
                if kind == "line":
                    yield cast(str, payload)
                elif kind == "error":
                    raise cast(BaseException, payload)
                else:
                    return
        finally:
            self._cancel.set()
            future = self._future
            if future is not None and hasattr(future, "cancel"):
                future.cancel()

    # -- where the stream is pumped ----------------------------------------

    def _start(self) -> None:
        main = _MAIN_LOOP
        if main is not None and main.is_running() and threading.get_ident() != _MAIN_LOOP_THREAD:
            # The real shape: the session's loop owns the connection, and this call is
            # on the engine's worker thread.
            self._future = asyncio.run_coroutine_threadsafe(self._pump(), main)
            return
        if _loop_here():
            # Called on the loop's own thread. Blocking that thread on a coroutine of
            # its own would deadlock, so the reply is read the old way - collected - and
            # handed over as lines. Correct, and not faster than before.
            self._collect()
            return
        thread = threading.Thread(target=self._in_its_own_loop, name="drishti-lines", daemon=True)
        thread.start()

    def _in_its_own_loop(self) -> None:
        asyncio.run(self._pump())

    def _collect(self) -> None:
        try:
            for line in _whole_lines(_drain(self._stream)):
                self._queue.put(("line", line))
        except BaseException as exc:  # noqa: BLE001 - the consumer raises it in its own frame
            self._queue.put(("error", exc))
        self._queue.put(("end", None))

    async def _pump(self) -> None:
        buffer = ""
        try:
            async for chunk in _chunks(self._stream):
                if self._cancel.is_set():
                    break
                buffer += chunk
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    self._queue.put(("line", line))
            if buffer.strip():
                self._queue.put(("line", buffer))
        except BaseException as exc:  # noqa: BLE001 - the consumer raises it in its own frame
            self._queue.put(("error", exc))
        finally:
            await _aclose(self._stream)
            self._queue.put(("end", None))


def _loop_here() -> bool:
    """Whether this thread has an asyncio loop running right now."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


async def _chunks(stream: Any) -> AsyncIterator[str]:
    """A provider's answer as text chunks, whichever shape the adapter returned it in."""
    if isinstance(stream, str):
        yield stream
        return
    if hasattr(stream, "__aiter__"):
        async for chunk in stream:
            yield str(chunk)
        return
    if hasattr(stream, "__await__"):
        result = await stream
        if isinstance(result, str):
            yield result
            return
        if hasattr(result, "__aiter__"):
            async for chunk in result:
                yield str(chunk)
            return
        for item in result:
            yield str(item)
        return
    for item in stream:
        yield str(item)


async def _aclose(stream: Any) -> None:
    """Close a stream the consumer stopped reading, and never raise about it."""
    closer = getattr(stream, "aclose", None)
    if closer is None:
        return
    try:
        await closer()
    except BaseException:  # noqa: BLE001 - nothing is left to tell anyone
        return


def _whole_lines(chunks: Sequence[str]) -> list[str]:
    """Collected text as whole lines, the way the streaming pump cuts them."""
    text = "".join(chunks)
    lines = text.split("\n")
    if lines and not lines[-1].strip():
        lines.pop()
    return lines


def _drain(stream: Any) -> list[str]:
    """Collect an async stream to the end, or a plain iterable of chunks."""
    if isinstance(stream, str):
        return [stream]

    async def collect() -> list[str]:
        chunks: list[str] = []
        if hasattr(stream, "__aiter__"):
            async for chunk in stream:
                chunks.append(str(chunk))
        elif hasattr(stream, "__await__"):
            result = await stream
            if hasattr(result, "__aiter__"):
                async for chunk in result:
                    chunks.append(str(chunk))
            elif isinstance(result, str):
                chunks.append(result)
        else:
            chunks.extend(str(item) for item in stream)
        return chunks

    if not hasattr(stream, "__aiter__") and not hasattr(stream, "__await__"):
        return [str(item) for item in stream]
    return list(_await_sync(collect))


def _run(awaitable: Awaitable[_T]) -> _T:
    async def go() -> _T:
        return await awaitable

    # The result crosses a thread hop inside _await_sync, which is untyped by design
    # (it takes the loop's own answer whatever it is); the coroutine above is what
    # says what comes back.
    return cast(_T, _await_sync(go))


def _ink_command(decision: Decision, shape: str, frame: Any = None) -> Any:
    """Our ink decision as the vendored drawing command the overlay expects.

    Drawing is written in frame space like every other model coordinate, and the
    overlay paints in screen space, so the same conversion applies here. A box's
    width and height scale but are not clamped; a radius takes the smaller scale so
    a circle cannot bulge on one axis.
    """
    from drishti.engine.commands import Command

    from .framespace import to_screen, to_screen_length, to_screen_size

    display = getattr(frame, "display", None) if frame is not None else None
    args: dict[str, Any] = {}
    if shape in ("box", "ellipse"):
        x, y = to_screen(decision.x, decision.y, frame, display)
        w, h = to_screen_size(decision.x2, decision.y2, frame, display)
        args = {"x": x, "y": y, "w": w, "h": h}
        if decision.text:
            args["label"] = decision.text
    elif shape == "circle":
        x, y = to_screen(decision.x, decision.y, frame, display)
        args = {"x": x, "y": y, "r": to_screen_length(decision.count, frame, display)}
    elif shape == "arrow":
        x1, y1 = to_screen(decision.x, decision.y, frame, display)
        x2, y2 = to_screen(decision.x2, decision.y2, frame, display)
        args = {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
        if decision.text:
            args["label"] = decision.text
    elif shape == "label":
        x, y = to_screen(decision.x, decision.y, frame, display)
        args = {"x": x, "y": y, "text": decision.text}
    elif shape == "step":
        x, y = to_screen(decision.x, decision.y, frame, display)
        args = {"n": decision.count, "x": x, "y": y}
        if decision.text:
            args["label"] = decision.text
    elif shape == "erase":
        args = {"id": decision.target.split(maxsplit=1)[1].lstrip("@") if " " in decision.target else ""}
    elif shape == "answer":
        args = {"text": decision.text}
    if decision.on_element:
        args["el"] = decision.element
    return Command(verb=shape, args=args, raw=decision.raw)


def _with_tier_floor(decision: Decision, floor: str) -> Decision:
    """The same decision, judged no more leniently than `floor`.

    `Decision` is a plain dataclass without a field for this, because the tier floor is a
    fact about how the line is carried out, not about what the model asked for. The
    element command the client is handed carries it to `tiers.of`, which is where a line's
    cost is decided.
    """
    from dataclasses import replace as _replace

    out = _replace(decision)
    object.__setattr__(out, "tier_floor", floor)
    return out


def _element_command(decision: Decision, element: dict[str, Any], table: str | None = None) -> Any:
    """Our element decision as the vendored element command the client expects.

    `table` is the id of the table the turn was shown: the client resolves `#N`
    in that table, so a command without it cannot be carried out.
    """
    from drishti.engine.commands import Command

    verb = {
        "click": "el_press",
        "double": "el_double",
        "type": "el_type",
        "focus": "el_focus",
        "point": "el_point",
    }.get(decision.verb, "el_press")
    args: dict[str, Any] = {"el": decision.element, "element": element, "table": table}
    if decision.verb == "type":
        args["text"] = decision.text
    return Command(verb=verb, args=args, raw=decision.raw, tier_floor=getattr(decision, "tier_floor", None))


def _command_for(decision: Decision, verb: str, frame: Any = None) -> Any:
    """Our decision as the vendored command the sink expects.

    The model wrote its coordinates in frame space, the space of the picture it was
    shown. This is the one place they become screen space, which is what the client
    acts in. Element lines do not come through here: an element's centre is the
    client's own screen-space number and is never converted.
    """
    from drishti.engine.commands import Command

    from .framespace import to_screen

    display = getattr(frame, "display", None) if frame is not None else None
    args: dict[str, Any] = {}
    if decision.fields:
        # A verb the decision table does not model: the arguments are already the ones
        # the canonical grammar read, in the client's own names, and none of them are
        # frame coordinates, so nothing here converts them.
        args = dict(decision.fields)
    elif verb in ("click", "double", "move"):
        x, y = to_screen(decision.x, decision.y, frame, display)
        args = {"x": x, "y": y, "button": decision.button, "count": decision.count}
    elif verb == "drag":
        x1, y1 = to_screen(decision.x, decision.y, frame, display)
        x2, y2 = to_screen(decision.x2, decision.y2, frame, display)
        args = {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
    elif verb == "scroll":
        x, y = to_screen(decision.x, decision.y, frame, display)
        args = {"x": x, "y": y, "dx": decision.dx, "dy": decision.dy}
    elif verb in ("copy", "inspect"):
        # The region the model named, in the frame it was shown: the client crops
        # from that frame and draws on that frame's numbers, as the vendored wire
        # parse does. No screen conversion here, on purpose.
        args = {"x": decision.x, "y": decision.y, "w": decision.x2, "h": decision.y2}
    elif verb in ("type", "say", "open"):
        args = {"text": decision.text}
    elif verb == "press":
        args = {"keys": list(decision.keys) or [decision.key]}
    elif verb in ("hold", "release"):
        args = {"target": decision.key}
    elif verb == "wait":
        args = {"ms": decision.ms}
    return Command(verb=verb, args=args, raw=decision.raw)


# -- the deterministic done verdict -----------------------------------------
#
# Most claims a task makes can be checked without asking a model anything: the client
# already sends the element table with every frame, and the table holds the controls'
# names and the fields' values. It fails closed: a table that cannot be compared gives
# None, and None is unverified, never a quiet False, because False is a refusal and a
# refusal must not be invented out of missing evidence.

# A state change a person can see: the same control, same role, renamed from one side
# of a known pair to the other. Anything else is not evidence.
STATE_PAIRS = (
    ("play", "pause"),
    ("mute", "unmute"),
    ("start", "stop"),
    ("show", "hide"),
    ("expand", "collapse"),
    ("enable", "disable"),
    ("on", "off"),
)


def _table_rows(table: Any) -> dict[int, tuple[str, str]]:
    """Element number -> (role, name), lowercased, for the table we can read."""
    if table is None:
        return {}
    items = getattr(table, "elements", table)
    if not isinstance(items, Mapping):
        return {}
    out: dict[int, tuple[str, str]] = {}
    for number, element in items.items():
        if not isinstance(element, Mapping):
            continue
        role = str(element.get("role") or "").strip().lower()
        name = ""
        for key in ("title", "label", "placeholder", "value", "name"):
            value = element.get(key)
            if isinstance(value, str) and value.strip():
                name = value.strip().lower()
                break
        if name or role:
            out[int(number)] = (role, name)
    return out


def _state_word(name: str) -> str:
    """The first known state word in a control's name, or "" when it has none."""
    words = "".join(ch if ch.isalnum() or ch.isspace() else " " for ch in name.lower()).split()
    for word in words:
        for pair in STATE_PAIRS:
            if word in pair:
                return word
    return ""


def _table_values(table: Any) -> list[str]:
    if table is None:
        return []
    items = getattr(table, "elements", table)
    if not isinstance(items, Mapping):
        return []
    return [
        value.strip().lower()
        for element in items.values()
        if isinstance(element, Mapping) and isinstance(value := element.get("value"), str) and value.strip()
    ]


def deterministic_verdict(before: Any, after: Any, task: str, summary: str) -> bool | None:
    """Whether the screen supports the claim, without asking a model. None: cannot tell."""
    first, second = _table_rows(before), _table_rows(after)
    if not first or not second:
        return None
    # An appearance is a number that was not in the table before; a rename at the
    # same number is not an appearance, whatever the name.
    appeared = {second[number] for number in second if number not in first}
    vanished = {first[number] for number in first if number not in second}
    for number, (role, name) in first.items():
        if number not in second:
            continue
        new_role, new_name = second[number]
        if role != new_role or new_name == name:
            continue
        old_word, new_word = _state_word(name), _state_word(new_name)
        if old_word and new_word and old_word != new_word:
            for left, right in STATE_PAIRS:
                if {old_word, new_word} == {left, right}:
                    return True
    if appeared:
        return True
    # The text the person asked for, on screen now and not before, is evidence in its
    # own right and it is checked before the "the table changed, so I cannot tell"
    # exits below. On 19 December a real `type hello into Notepad` ended unverified
    # because the field's own row changed when it filled - a change the comparison
    # could not interpret - and the answer it was looking for was sitting in the row
    # it had just decided it could not read.
    from .textcheck import requested_text

    wanted = requested_text(task)
    if wanted:
        needle = wanted.strip().lower()
        was = _table_values(before)
        if needle and needle not in was and any(needle in value for value in _table_values(after)):
            return True
    if vanished or set(first) != set(second):
        return None
    if any(first[number] != second[number] for number in first):
        return None
    if wanted:
        needle = wanted.strip().lower()
        if any(needle in value for value in _table_values(after)):
            return True
    if summary and any(word in summary.lower() for word in ("opened", "saved", "played", "paused", "typed")):
        return False
    return None


class _SessionDesk:
    """The session's own look at the desktop, for a checkpoint and for a resume.

    The reading is the Windows desk's, with one addition: on a machine whose window list
    cannot be read, the window in front is what the client last reported, and that is
    used rather than an empty answer. The folder is the one this session writes files to,
    so a file the person saved while they had the machine shows up as drift.

    Nothing here posts input: it is the same passive reading the watch does.
    """

    def __init__(self, brain: Any) -> None:
        self.brain = brain

    def screen(self) -> Any:
        from .handoff import Screen, WindowsDesk

        folder = getattr(self.brain, "artifact_dir", None)
        desk = WindowsDesk(files_folder=folder() if callable(folder) else "")
        seen = desk.screen()
        if seen.front:
            return seen
        reported = str(self.brain._front_app() or "")
        if not reported:
            return seen
        return Screen(at=seen.at, front=reported, windows=(reported,), field=seen.field, files=seen.files)
