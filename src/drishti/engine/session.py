"""Our engine as a session brain: the client's hooks, on top of our loop.

`SessionBrain` is the vendored loop plus the things a live session needs - a stop the
user can press, the app in front, the app being targeted, the recording a session
keeps. This is the same list on our engine, and it is deliberately explicit: each hook
below says what it answers and where the answer comes from.

It is the default: `drishti.engine.select.session_brain_class` builds this class unless
`DRISHTI_ENGINE=vendored` names the old loop in a checkout, a name the switch cannot
read is answered with this class, and only an import that fails falls back to the
vendored brain. The default moved in afa4b34, after our engine drove the packaged
client on a real Windows desktop twice.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import asyncio

from dataclasses import dataclass
from typing import Any

from drishti.redact import redact

from .adapter import OurBrain
from .flight import Flight
from .policy import StrokeBudget, guide_refusal
from .recover import Recovery
from .sink import reaches_client
from .wire import Wire


@dataclass
class _LineTiming:
    """What one line did, in the shape the session reads back."""

    line: str
    verdict: str
    detail: str = ""

    @property
    def extra(self) -> dict[str, Any]:
        out: dict[str, Any] = {"verdict": self.verdict, "detail": self.detail, "line": self.line}
        # The session's instant lane names the reason from "error" when it has
        # one, and only says "blocked by the safety gate" when the gate is what
        # stopped the line. Without this, a failed post reads as a gate denial.
        if self.verdict != "allow" and self.detail:
            out["error"] = self.detail
        return out


# Words that name a place on the screen. A request that uses one is asking for the
# screen even when the rest of it sounds like a document to write.
WINDOW_WORDS = (
    "window",
    "notepad",
    "chrome",
    "edge",
    "firefox",
    "explorer",
    "excel",
    "word",
    "powerpoint",
    "terminal",
    "browser",
)


_WINDOW = re.compile(r"\b(?:" + "|".join(WINDOW_WORDS) + r")\b", re.IGNORECASE)


def names_a_window(task: str) -> bool:
    """Whether the request names a window, so the screen answers it and not a file.

    Whole words, not substrings: "a report on knowledge work" is not a request for
    Word, "an excellent summary" is not Excel, and "a docx about password hygiene"
    is not Word either. Matching inside words sent all three to the screen.
    """
    text = " ".join((task or "").lower().split())
    if _WINDOW.search(text):
        return True
    return re.search(r"\binto\s+(?:the\s+)?[a-z0-9]", text) is not None


# The verb decides the lane. "Type", "enter", "fill in" and "write into" mean put
# these characters on the screen; a request for a file or a document uses other
# verbs ("draft", "make", "write a ..."). The shape of the rest of the sentence
# (a title, a name) says nothing about which one the person meant.
_SCREEN_VERB = re.compile(r"^\s*(?:please\s+)?(?:type|enter|fill\s+in|write\s+into)\b", re.IGNORECASE)

NO_SCREEN_SAID = (
    "I could not tell which window to type into, so I did not type anything. "
    "Click the window you want and say it again."
)


def asks_for_the_screen(task: str) -> bool:
    """Whether the instruction's verb is one that acts on the screen."""
    return _SCREEN_VERB.match(task or "") is not None


def _direct_result(timings: Any, moved: Any, stopped: str) -> Any:
    """How a batch of instant commands ended, in the shape the work memory records."""
    from drishti.failures import row as failure_row

    from .adapter import Result

    if stopped:
        return Result("stopped", error=f"interrupted ({stopped})")
    denied = next((item for item in timings if getattr(item, "verdict", "") == "deny"), None)
    if denied is not None:
        return Result("error", error=str(getattr(denied, "detail", "") or "a line was refused"))
    if moved is False:
        return Result("unverified", error=failure_row("no_change").sentence)
    return Result("done")


@dataclass
class SessionOurBrain(OurBrain):
    """Our engine with the session hooks the client needs."""

    # Arguments a session passes that our engine does not use. They are dropped here
    # rather than at the call site, so the session can build either engine with one
    # line and no branching.
    UNUSED = ("pointer", "telemetry", "cursor", "ax_chain", "user_idle")

    def __init__(self, **kwargs: Any) -> None:
        for key in self.UNUSED:
            kwargs.pop(key, None)
        # Read before the base constructor: our engine's fields are its own, and the
        # session hands these two in beside the arguments both engines share.
        self.lessons = kwargs.pop("lessons", None)
        self.skills = kwargs.pop("skills", None)
        super().__init__(**kwargs)
        # The vendored brain collects per-turn hints here and hands them to the
        # model. Our engine builds its own prompt, so it has never needed them -
        # until the client reports what is in front, which is what makes the
        # brain ask which element the user meant. Missing, that path raised
        # AttributeError and the task failed before a single line was posted.
        if not hasattr(self, "hints"):
            self.hints: list[str] = []
        if not hasattr(self, "private_hints"):
            self.private_hints: list[str] = []
        # A drawing budget per session; a turn resets it.
        if self.strokes is None:
            self.strokes = StrokeBudget()
        if self.recovery is None:
            self.recovery = Recovery()
        if self.flight is None:
            self.flight = Flight()
        # The vendored brain wires its stop check into the sink only when the
        # sink is the vendored class. Ours needs the same wire, or a stop that
        # lands while the label goes out still posts the line.
        # The gate asks this session for its mode rather than being told to assume
        # anything: a dry run has no focus to observe, and a live run keeps the strict
        # floor. Set here because this is the object that owns the mode.
        gate = getattr(self, "gate", None)
        if gate is not None and getattr(gate, "session_mode", None) is None:
            gate.session_mode = self.mode
        if hasattr(self.executor, "stopping"):
            # The sink keeps whatever stop check it already had (the client's),
            # and gains ours on top. Never self.stopping(): that one asks the
            # sink, and the sink asking back would be a loop.
            client_check = getattr(self.executor, "stopping", None)
            self.executor.stopping = lambda: bool(self._stopped) or (callable(client_check) and bool(client_check()))

    # What this machine has learned (lessons.Lessons) and the skills it can see (a list
    # of skills.Skill): handed in by the session that builds the brain. None in a test
    # that does not care, which is why nothing below assumes either is there.
    lessons: Any = None
    skills: Any = None
    # A session keeps a recording of what it ran; ours is the loop's own trace.
    recording: Any = None
    wire: Wire | None = None
    strokes: StrokeBudget = None  # type: ignore[assignment]
    recovery: Recovery = None  # type: ignore[assignment]
    flight: Flight = None  # type: ignore[assignment]
    _stopped: str = ""
    # One entry per line that ran, with the verdict the session reads after a
    # direct batch: the vendored brain keeps this list and the session's instant
    # lane stops on a deny.
    timings: Any = None
    # The session's instant lane reads these after a direct batch.
    # The lines the session confirmed, in order: its instant lane joins them
    # into a note, so this is a list of strings, not a flag.
    confirmed: Any = None
    stops_on_refused_line: bool = False

    # -- direct tools -------------------------------------------------------

    async def run(self, task: str, plan: Any = None) -> Any:
        """A task whose result is a file is built here, not clicked out on screen.

        Driving an app to produce a document is the slow, fragile way to do it.
        When the instruction names a file this build can write - a deck, a
        document, a sheet, an image, a clip, a script - it is written directly
        and the screen is never touched. Everything else goes to the screen
        agent as before.
        """
        if asks_for_the_screen(task):
            # A screen verb never reaches the file lanes. With a window to act on it
            # goes to the screen agent; without one it is refused, because building
            # something the person did not ask for is the plausible-but-wrong answer.
            if not (self.notes_app() or names_a_window(task)):
                from .adapter import Result

                await self._say_line(NO_SCREEN_SAID)
                return Result("error", error=NO_SCREEN_SAID, summary=NO_SCREEN_SAID)
            return await super().run(task, plan)
        answered = await self.direct(task)
        if answered is not None:
            return answered
        return await super().run(task, plan)

    async def direct(self, task: str) -> Any | None:
        """Answer the ask here, or None when it needs the screen.

        This is `run` without the fall-through to the screen agent, and the parallel
        lane is why it exists: an ask that is being carried beside another task must
        not start driving a window when its file cannot be built from the words, or
        two tasks would share one keyboard. None hands it back to the queue, which
        runs it in order with the rest of the screen work.
        """
        if asks_for_the_screen(task) or names_a_window(task):
            return None
        edited = await self.direct_edit(task)
        if edited is not None:
            print(f"engine: {redact(task)!r} answered by the direct edit lane, not the screen", flush=True)
            return edited
        served = await self.direct_api(task)
        if served is not None:
            print(f"engine: {redact(task)!r} answered by the api lane, not the screen", flush=True)
            return served
        built = await self.direct_artifact(task)
        if built is not None:
            print(f"engine: {redact(task)!r} answered by the artifact lane, not the screen", flush=True)
            return built
        return None

    async def direct_edit(self, task: str) -> Any | None:
        """Change a file that already exists, show the diff, keep it undoable.

        The diff is read back from the file after it was written, so the lines
        the user is shown are the lines on disk.
        """
        if not getattr(self.config, "direct_tools", True):
            return None
        from .. import codetool
        from .adapter import Result

        request = codetool.parse(task)
        if request is None:
            created = await self.create_file(task)
            if created is not None:
                return created
            return await self.model_edit(task)
        try:
            edit = codetool.apply(request)
        except codetool.EditRefused as exc:
            said = f"not edited: {exc}"
            await self._say_line(said)
            return Result("error", error=str(exc), summary=said)
        summary = f"{edit.summary}; the file as it was is at {edit.backup}"
        told = await self._say_line(edit.summary)
        told = await self._say_line(edit.diff.rstrip()) or told
        if not told:
            return self._undelivered(summary, what="the edit was applied")
        return Result("done", summary=summary, turns=0, commands=0)

    async def _say_line(self, text: str) -> bool:
        """Say a line to the client, and say whether it was actually delivered.

        The return value is the point. Every direct tool - an edit, a created file,
        a built artifact - has no command to acknowledge, so its only evidence that
        the person was told is this line. Swallowing a failed emit and reporting the
        task done is how a task ends with nothing on screen and nothing said, which
        is the same shape as the instant lane that raised into a done result.
        """
        self.said.append(text)
        session = getattr(self.executor, "s", None)
        emit = getattr(session, "emit", None)
        if emit is None:
            return False  # no client at all: the line exists only in memory
        if reaches_client(session) is False:
            # `emit` sends only when a websocket is attached and otherwise returns
            # as if it had sent. Without this the line is dropped, no exception is
            # raised, and the task reports the user was told.
            return False
        try:
            await emit("say", text=text)
        except Exception:  # a client that will not take it has not been told
            return False
        return True

    def _undelivered(self, said: str, *, what: str) -> Any:
        """The work happened and nobody was told: an error, not a done task."""
        from .adapter import Result

        return Result("error", error=f"{what}, but nothing reached the user: {said}", summary=said)

    def artifact_dir(self) -> Path:
        """Where a built file goes: the user's Documents, unless configured."""
        configured = getattr(self.config, "artifact_dir", "") or os.environ.get("DRISHTI_ARTIFACTS", "")
        return Path(configured) if configured else Path.home() / "Documents"

    async def create_file(self, task: str) -> Any | None:
        """A new file the instruction asks for, written whole and checked before it lands.

        A path that already exists is refused and named: replacing someone's file
        with a new one of the same name is an edit, and an edit is what should be
        asked for.
        """
        from .. import codetool
        from .adapter import Result, _provider_name
        from .provider.errors import ending
        from drishti.engine.types import Message

        wanted = codetool.parse_create(task)
        if wanted is None:
            return None
        path, goal = wanted
        if path.exists():
            said = f"not created: {path} already exists; change it instead of creating it"
            await self._say_line(said)
            return Result("error", error=said, summary=said)
        try:
            messages = [Message(role=role, content=text) for role, text in codetool.prompt_create(path, goal)]
            reply = "\n".join(self._stream(messages))
            edit = codetool.create(path, codetool.content(reply))
        except codetool.EditRefused as exc:
            said = f"not created: {exc}"
            await self._say_line(said)
            return Result("error", error=str(exc), summary=said)
        except Exception as exc:
            reason, model = ending(exc, provider=_provider_name(self.provider))
            said = f"could not write the file: {reason}"
            await self._say_line(said)
            return Result("error", error=reason, summary=said, failed_model=model)
        told = await self._say_line(f"created {edit.path.name}")
        told = await self._say_line(edit.diff.rstrip()) or told
        checked, line = await self._report_tests(edit)
        summary = f"created {edit.path}; {line or 'not checked'}"
        if not told:
            return self._undelivered(summary, what="the file was created")
        if not checked:
            return Result("error", error=line, summary=f"created {edit.path.name}; {line}", turns=1, commands=0)
        return Result("done", summary=summary, turns=1, commands=0)

    async def _report_tests(self, edit: Any) -> tuple[bool, str]:
        """Run the project's own tests after a change, and say exactly what they said."""
        from .. import codetool

        root = codetool.project_root(edit.path)
        if root is None:
            await self._say_line("no project around that file, so the change was not checked")
            return True, ""
        result = codetool.verify(root)
        line = f"tests ({result.source}): {result.summary}"
        await self._say_line(line)
        return result.ok, line

    async def model_edit(self, task: str) -> Any | None:
        """An edit the instruction describes but does not spell out.

        "change app.py so that total handles an empty list" needs the replacement
        written for us. The model writes it, and it goes through exactly the same
        checks as a stated replacement: it must name text that is in the file,
        exactly once, and the diff and the backup are made the same way.
        """
        from .. import codetool
        from .adapter import Result, _provider_name
        from .provider.errors import ending
        from drishti.engine.types import Message

        goal = codetool.parse_goal(task)
        if goal is None:
            return None
        path, want = goal
        try:
            content = codetool.read(path)
            messages = [Message(role=role, content=text) for role, text in codetool.prompt(path, content, want)]
            reply = "\n".join(self._stream(messages))
            proposed = codetool.proposals(reply, content)
            edit = codetool.apply_many(
                [codetool.EditRequest(path=path, old=item.old, new=item.new) for item in proposed]
            )
        except codetool.EditRefused as exc:
            said = f"not edited: {exc}"
            await self._say_line(said)
            return Result("error", error=str(exc), summary=said)
        except Exception as exc:  # a model that will not answer is a failed task
            # A provider failure names its adapter and says whether a retry can
            # help; anything else keeps its own sentence.
            reason, model = ending(exc, provider=_provider_name(self.provider))
            said = f"could not write the change: {reason}"
            await self._say_line(said)
            return Result("error", error=reason, summary=said, failed_model=model)
        told = await self._say_line(edit.summary)
        told = await self._say_line(edit.diff.rstrip()) or told
        checked, line = await self._report_tests(edit)
        if not checked:
            # The change is in and the tests disagree: he decides what happens
            # next, so nothing is reverted behind his back.
            return Result("error", error=line, summary=f"{edit.summary}; {line}", turns=1, commands=0)
        if not told:
            return self._undelivered(f"{edit.summary}; {line or 'not checked'}", what="the edit was applied")
        return Result("done", summary=f"{edit.summary}; {line or 'not checked'}", turns=1, commands=0)

    async def direct_api(self, task: str) -> Any | None:
        """The programmatic route, when this build has a provider for what the task is about.

        This is the place a provider plugs in, and the place the screen is spared. A row
        into a spreadsheet, a message sent, an event on a calendar: an API does that in
        seconds and does it exactly. Tonight no provider is registered, so this answers
        None for every task and the screen is the route - and the moment one is
        registered, an API-able task stops reaching the screen at all, which is what the
        test with a fake provider proves.
        """
        from .. import capabilities
        from .adapter import Result

        if not getattr(self.config, "direct_tools", True):
            return None
        # The screen is evidence the words do not have: a window in front means the
        # person is looking at it and meant it.
        if asks_for_the_screen(task) or names_a_window(task):
            return None
        route = capabilities.route_for(task)
        if route is None:
            return None
        said = f"{route.sentence}. The {route.provider} route is not wired into this build yet."
        if not await self._say_line(said):
            return self._undelivered(said, what="the api route was chosen")
        return Result("error", error=f"api_route: {route.provider}", summary=said, turns=0, commands=0)

    async def direct_artifact(self, task: str) -> Any | None:
        """Build the file the instruction asks for, or None to use the screen."""
        if not getattr(self.config, "direct_tools", True):
            return None
        # The screen is evidence the words do not have. A title-shaped instruction
        # ("type release notes, first draft") reads as a document to write, but if
        # there is a window in front, or the request names one, the person is
        # looking at that window and meant it. Words must not outvote the screen.
        if asks_for_the_screen(task) or names_a_window(task):
            return None
        from .. import deliver
        from .adapter import Result

        try:
            if deliver.route(task) != "artifact":
                return None
            kind = deliver.capability(task)
            if kind is None:
                return None
            artifact = deliver.build(task, out_dir=self.artifact_dir(), kind=kind, config=self.config)
        except deliver.Refusal as exc:
            # Not a failure: this lane will not answer the request wrongly, and the
            # sentence it wrote is the whole answer. "I made it" over a text card named
            # .png was the wrong answer; this is the honest one.
            if not await self._say_line(exc.said):
                return self._undelivered(exc.said, what="the request was refused")
            return Result("error", error=f"refused: {exc.said}", summary=exc.said)
        except Exception as exc:  # a failed build is a failed task, not a crash
            said = f"could not build that file: {exc}"
            await self._say_line(said)
            return Result("error", error=str(exc), summary=said)
        said = artifact.said or f"I made {artifact.path.name}."
        if artifact.kind == "image" and artifact.where and not getattr(self, "_picture_words_told", False):
            # Once per session, at the moment the person first uses it: the words left
            # this machine to be drawn, and where they went. The sentence that comes back
            # with every picture names the service; this is the one-time clause that says
            # the words went there, and it does not repeat.
            said += f" Your words went to {artifact.where} to be drawn, and nothing else did."
            self._picture_words_told = True
        front = self.frontmost_app()
        if front:
            said += f" If you meant to type it into {front}, say 'type it into {front}'."
        summary = said if artifact.said else f"{said} at {artifact.path}"
        if not await self._say_line(said):
            return self._undelivered(summary, what="the file was built")
        return Result("done", summary=summary, turns=0, commands=0)

    # -- the client's view --------------------------------------------------

    def client_focus(self) -> dict[str, Any] | None:
        """The element the client last reported as focused, as an element dict.

        `client.state` carries `ax_focus` as {role, title, context?}. The safety gate
        reads it for a line that does not name an element - a `type` or a `press`
        goes to whatever has focus, so this is what says whether that is a search box
        or a Delete button. None when the client has not reported one.
        """
        session = getattr(self.executor, "s", None)
        state = getattr(session, "state", None)
        if not isinstance(state, dict):
            return None
        focus = state.get("ax_focus")
        if not isinstance(focus, dict):
            return None
        role = focus.get("role")
        if not isinstance(role, str) or not role.strip():
            return None
        element: dict[str, Any] = {"role": role.strip()[:64]}
        title = focus.get("title")
        if isinstance(title, str) and title.strip():
            element["title"] = title.strip()[:200]
        context = focus.get("context")
        if isinstance(context, str) and context.strip():
            element["context"] = context.strip()[:200]
        if focus.get("is_password") is True:
            element["is_password"] = True
        if isinstance(focus.get("subrole"), str):
            element["subrole"] = focus["subrole"][:64]
        if focus.get("native_focus") is True:
            element["native_focus"] = True
        if isinstance(token := focus.get("native_focus_id"), str) and len(token) == 32:
            element["native_focus_id"] = token
        return element

    def frontmost_app(self) -> str | None:
        """The app the client last reported in front, or None before it reports."""
        session = getattr(self.executor, "s", None)
        state = getattr(session, "state", None)
        if not isinstance(state, dict):
            return None
        name = state.get("frontmost_app")
        return name if isinstance(name, str) else None

    def _front_app(self) -> str:
        return self.frontmost_app() or ""

    def notes_app(self) -> str | None:
        """The target app when the session has one, else the app in front."""
        session = getattr(self.executor, "s", None)
        target = getattr(session, "target_app", None)
        if isinstance(target, str) and target:
            return target
        return self.frontmost_app()

    def stopping(self) -> bool:
        """Has the user pressed stop? Asked before every line, not once per turn."""
        if self._stopped:
            return True
        check = getattr(self.executor, "stopping", None)
        if callable(check):
            try:
                return bool(check())
            except Exception:  # pragma: no cover - a client that cannot answer
                return False
        return False

    def stop(self, reason: str = "user input") -> None:
        """Record the stop, so nothing more is posted this run."""
        self._stopped = reason or "user input"

    # -- posting through the wire ------------------------------------------

    def _gate(self, command: Any, frame: Any) -> str | None:
        """The safety gate's answer for one line, asked before it is posted."""
        from .adapter import _await_sync

        check = getattr(self.gate, "check", None)
        if check is None:
            return None
        # The client's report of what has keyboard focus is the only evidence that a
        # line not naming an element is safe: a `type` into the box he is looking at
        # is not the same as a `type` that lands on a Delete button.
        focused = self.client_focus()
        targets = [focused] if focused else []
        if command.verb in {"click", "double", "drag"} and frame is not None:
            finder = getattr(self.elements, "for_frame", None)
            table = finder(frame.width, frame.height) if callable(finder) else None
            x = command.args.get("x2", command.args.get("x"))
            y = command.args.get("y2", command.args.get("y"))
            if table is not None and isinstance(x, (int, float)) and isinstance(y, (int, float)):
                targets = [
                    row
                    for row in table.elements.values()
                    if row["x"] <= x < row["x"] + row["w"] and row["y"] <= y < row["y"] + row["h"]
                ]
        if self._gate_takes_evidence():
            verdict = _await_sync(lambda: check(command, frame, targets=targets))
        else:
            # A gate that does not take the evidence - the vendored one, when the
            # engine is pointed at it - must still be called the way it expects.
            verdict = _await_sync(lambda: check(command, frame))
        action = getattr(verdict, "action", "allow")
        if action == "allow":
            if getattr(verdict, "fast", False):
                from .safety import restrict_approved_command

                restrict_approved_command(command, verdict)
            return None
        return str(getattr(verdict, "reason", "") or f"the safety gate said {action}")

    def _gate_takes_evidence(self) -> bool:
        """Whether this gate's `check` accepts the caller's evidence about focus."""
        cached = getattr(self, "_gate_evidence", None)
        if cached is None:
            import inspect

            check = getattr(self.gate, "check", None)
            try:
                params = inspect.signature(check).parameters if check is not None else {}
            except (TypeError, ValueError):  # pragma: no cover - a builtin or a stub
                params = {}
            cached = "targets" in params
            self._gate_evidence = cached
        return bool(cached)

    def _wire(self) -> Wire:
        if self.wire is None:
            self.wire = Wire(sink=self.executor, stopping=self.stopping)
        return self.wire

    def mode(self) -> str:
        """The session's mode: guide, dry-run, or a normal acting session."""
        session = getattr(self.executor, "s", None)
        return str(getattr(session, "mode", "") or "")

    def _execute(self, decision: Any) -> Any:
        """Refuse what must be refused, then post one line through the wire."""
        from .loop import Outcome

        refusal = guide_refusal(decision, mode=self.mode())
        if refusal:
            return Outcome(False, detail=refusal, safety=True)
        over_limit = self.strokes.check(decision)
        if over_limit:
            return Outcome(False, detail=over_limit, safety=True)
        # Point at the target before acting on it, so a line is never a click out of
        # nowhere. Nothing is aimed at when there is nothing to find.
        self.flight.show(decision, self.elements)
        wire = self._wire()
        sent, reason = wire.post(decision)
        if not sent:
            return Outcome(False, detail=reason)
        outcome = super()._execute(decision)
        if outcome.ok:
            return outcome
        # The client refused the line: retry once if it is the kind that can land on a
        # second look, and stop with the client's own words otherwise.
        verdict = self.recovery.judge(decision, str(outcome.detail))
        if not verdict.retry:
            self._learn(decision, str(outcome.detail))
            if outcome.sent:
                # Readable typing mismatches are observations after the input, not
                # pre-send refusals. Keep the journal evidence attached to the step.
                return outcome
            return Outcome(False, detail=verdict.reason)
        sent_again, reason_again = wire.post(decision)
        if not sent_again:
            self._learn(decision, str(outcome.detail))
            return Outcome(False, detail=reason_again)
        again = super()._execute(decision)
        if again.ok:
            # The retry worked: that is the best evidence there is about what fixes this
            # code, so it replaces the table's guess in the lesson.
            self._learn(decision, str(outcome.detail), retry_worked=True)
            return again
        self._learn(decision, str(outcome.detail))
        return Outcome(False, detail=verdict.reason)

    def lesson_app(self) -> str:
        """The app a lesson is filed under: the session's target app, else the one the
        client last reported in front. Empty when neither is known, and a lesson with no
        app to attach it to is not kept - it could never be read back in the right one."""
        session = getattr(self.executor, "s", None)
        name = getattr(session, "target_app", "") or ""
        if not name:
            state = getattr(session, "state", None)
            name = state.get("frontmost_app") if isinstance(state, dict) else ""
        return name if isinstance(name, str) else ""

    def _learn(self, decision: Any, detail: str, *, retry_worked: bool = False) -> None:
        """Write one failed line into the lessons file, if this session has one.

        The client's sentence is read for its error code and nothing else: the code is
        what the next plan can act on, and the sentence can carry what was typed. A
        lesson that cannot be written never fails the line that produced it.
        """
        if self.lessons is None:
            return
        try:
            from drishti.lessons import record_failure

            record_failure(
                self.lessons,
                self.lesson_app(),
                str(getattr(decision, "verb", "") or ""),
                detail,
                retry_worked=retry_worked,
            )
        except Exception:
            return

    async def raw(self, lines: Any) -> Any:
        """Run lines the owner wrote, with no planner and no provider.

        The session uses this lane for a direct instruction ("open Notepad" said
        on its own): every line is parsed and carried out here, and the first one
        that cannot run ends the batch. A batch that is not a batch of valid
        lines is refused rather than half-run.
        """
        from .decide import Decision, parse

        frame = self.ring.newest()
        if not frame or not lines:
            raise ValueError("need a frame and at least one command")
        decisions = []
        for line in lines:
            if "\n" in line or "\r" in line:
                raise ValueError("invalid command batch")
            parsed = parse(line, elements=self.elements)
            if not isinstance(parsed, Decision):
                raise ValueError("invalid command batch")
            decisions.append(parsed)
        # The batch runs in a worker thread, like the planner's loop: a client
        # line is only posted once the client acknowledges it, and a blocked
        # session loop never reads that acknowledgement.
        await self._in_worker(self._run_lines, decisions)
        return self.confirmed

    async def _in_worker(self, work: Any, *args: Any) -> Any:
        from . import adapter as _adapter

        running = asyncio.get_running_loop()
        previous = _adapter._MAIN_LOOP
        _adapter._MAIN_LOOP = running
        try:
            return await running.run_in_executor(None, work, *args)
        finally:
            _adapter._MAIN_LOOP = previous

    def _run_lines(self, decisions: Any) -> None:
        # What this batch is, for the record: the lines themselves are the request in
        # this lane, because the person said a command rather than a sentence about a job.
        self._work_begin(" and ".join(str(getattr(decision, "raw", "") or "") for decision in decisions))
        self.task = "Direct commands"
        self.timings = []
        self.confirmed = []
        # This lane hands lines to the sink without the planner's loop, so it says the
        # task started and checks the change itself. Left to the loop alone, an instant
        # instruction reached the client and left the trace with no start and no
        # verdict: three of five engine scenarios finished that way, reading clean.
        from . import adapter as _adapter

        raw = self._trace_start(self.task, lane="direct")
        # The change check compares OurFrame objects, which is what the planner's loop
        # hands it. The ring hands over its own frame, which has no `windows`, so the
        # check answered "could not read the ring" in every instant-lane scenario of
        # the first run this landed in. Converted here, the check has what it reads.
        start = _adapter._our_frame(raw) if raw is not None else None
        # `done_needs_change` is one setting with one meaning. The planner lane reads
        # it (adapter.run: `changed=... if live else None`); this lane ran the check
        # whatever it said, so a person who turned the check off still had instant
        # tasks refused for a screen that did not move.
        # The brain's own config first: that is where the session puts the setting
        # (server/session.py builds the brain with done_needs_change=cfg.done_needs_change).
        # `cfg` is the engine's fallback object and exists on a session that never
        # called the adapter's post-init, so both names are read rather than assumed.
        settings = getattr(self, "config", None)
        if not hasattr(settings, "done_needs_change"):
            settings = getattr(self, "cfg", None)
        live = bool(getattr(settings, "done_needs_change", True))
        check = self._changed_since(start) if (live and start is not None) else None
        if not live:
            _adapter._trace("engine: the change check is off (done_needs_change=0), so no verdict is taken")
        try:
            for decision in decisions:
                try:
                    outcome = self._execute(decision)
                except Exception as exc:
                    # A client that raises is a line that did not run. Left to escape,
                    # the batch ended half-recorded and the instant lane read an empty
                    # timings list as "nothing failed"; recorded here, it reads as the
                    # failure it is. The batch stops at this line: the next one was
                    # planned on this one having happened.
                    self.timings.append(
                        _LineTiming(decision.raw, "deny", f"the line did not run: {type(exc).__name__}: {exc}")
                    )
                    break
                self.timings.append(_LineTiming(decision.raw, "allow" if outcome.ok else "deny", outcome.detail))
                if not outcome.ok:
                    break
                self.confirmed.append(f"{decision.raw} (ok)")
        finally:
            # The verdict is printed however the batch went, including when it broke
            # on a line that did not run: a batch that stopped early still changed the
            # screen, and saying nothing about it is the defect this replaces.
            answer = check() if callable(check) else None
            if not live:
                # The check is off: the done is not refused for a screen that did not
                # move, which is what the setting means in the planner lane too.
                from .gate import ChangeCheck as _ChangeCheck

                answer = _ChangeCheck(True, "check-off", "the change check is off")
            moved = getattr(answer, "verdict", answer)
            # Kept, not just printed: the caller ends the task on this answer, so a
            # task that changed nothing does not report done. The line's own
            # acknowledgement is what the instant lane used to treat as evidence.
            self.change_verdict = moved
            # ... and the sentence that says what was measured, which the pill shows
            # instead of a guess about the screen.
            self.change_reason = str(getattr(answer, "detail", "") or "")
            # The sentence a person reads on the pill, in the product's voice. The
            # diagnostic one above stays for the trace.
            self.change_human = str(getattr(answer, "human", "") or "")
            _adapter._trace(
                f"task ended: {self.task!r} lane=direct moved={moved!r} state={getattr(answer, 'state', None)!r}"
            )
            # The batch is recorded whatever it did, so "do that again" can find an
            # instant command as well as a planned task, and a refusal is a run that
            # happened rather than one nobody can look at afterwards.
            self._work_end(_direct_result(self.timings or [], moved, self._stopped))

    # -- doing it again -----------------------------------------------------

    async def plan_repeat(self, run: Any) -> Any:
        """Turn a remembered run into the lines this screen allows, or the refusal.

        The record decides which app the work belongs to and which control each step
        named; this screen decides whether those controls are still there. Every control
        is resolved through the recovery ladder before a single line is posted, so a
        record that no longer fits is a sentence rather than a half-run. A step that typed
        is a gap: the control is found, and only the words are missing.
        """
        from drishti import workmemory

        frame = None
        try:
            ring = getattr(self, "ring", None)
            frame = ring.newest() if ring is not None else None
        except Exception:
            frame = None
        table = None
        if self.elements is not None and frame is not None:
            try:
                table = await self.elements.wait_for(frame.seq, frame.width, frame.height)
            except Exception:
                table = None
        return workmemory.plan(run, table, front_app=self._front_app())

    async def run_lines(self, run: Any, lines: Any) -> Any:
        """Post the lines a repeat resolved to, through the same gate every line takes."""
        from .adapter import Result

        lines = list(lines)
        await self._say_line(
            f'Repeating "{run.asked}" from {run.when()}: {len(lines)} step(s), every one checked on this screen.'
        )
        await self.raw(lines)
        failed = next((item for item in (self.timings or []) if item.verdict == "deny"), None)
        if failed is not None:
            return Result("stopped", error=failed.detail or "a step was refused", summary=failed.line)
        return Result("done", summary=f'repeated "{run.asked}"', commands=len(lines))

    # -- the run ------------------------------------------------------------

    def run_sync(self, task: str) -> Any:
        """Run one task synchronously, which is what a test or a script wants."""
        import asyncio

        return asyncio.run(self.run(task))
