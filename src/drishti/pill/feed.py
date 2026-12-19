"""What the pill shows while a task runs, from the task itself.

The pill has always been able to show a plan and mark which step is running. What
it never had was the data: the session posts a line to the client and the client
acknowledges it, and nobody turned those two events into the pill's state. So the
running step on screen would have been decoration.

This is the wire between them. Every step the pill shows is a line the engine
actually sent, and a step is ticked only when the client acknowledged that line.
A refused line marks the step failed and stops the plan there, because a pill that
ticks a step the desktop refused is lying to the person watching it.
"""

from __future__ import annotations

import time

from typing import Sequence

from .model import PillModel, Step


def _same(planned: str, line: str) -> bool:
    """Whether a planned step and a sent line are the same instruction."""
    strip = str.maketrans("", "", "\"'`")
    a = " ".join(planned.translate(strip).lower().split())
    b = " ".join(line.translate(strip).lower().split())
    return a == b or a.startswith(b) or b.startswith(a)


class PillFeed:
    """Session events in, pill state out. No screen, so it is tested as data."""

    def __init__(self, model: PillModel | None = None) -> None:
        self.model = model if model is not None else PillModel()
        self._running = -1

    # -- the task ----------------------------------------------------------
    def started(self, title: str) -> PillModel:
        """The task the user asked for, before any line is sent."""
        self._running = -1
        return self.model.plan([title])

    def plan_shown(self, steps: Sequence[str]) -> PillModel:
        """The engine showed a plan: the pill shows the steps before any of them runs.

        Nothing is marked running yet, because nothing is: the plan is waiting for
        the user's go. That is the difference between a preview and a progress
        bar, and it is the whole point of showing it first.
        """
        self.model.plan([str(step) for step in steps])
        for step in self.model.steps:
            step.state = "pending"
        self._running = -1
        return self.model

    def queued(self, titles: Sequence[str]) -> PillModel:
        """The instructions waiting behind the one running, in the order they run."""
        self.model.queue = [str(title) for title in titles if str(title).strip()]
        return self.model

    def titled(self, title: str) -> PillModel:
        """The task's own name, in the user's words, for the header."""
        self.model.title = " ".join(str(title).split())
        return self.model

    def expect(self, seconds: float) -> PillModel:
        """The running step will act in this many seconds: the countdown on its row."""
        if 0 <= self._running < len(self.model.steps):
            self.model.steps[self._running].due_at = time.monotonic() + max(0.0, seconds)
        return self.model

    def _begin(self, step: Step) -> None:
        step.started = time.monotonic()
        if self.model.task_started is None:
            self.model.task_started = step.started

    def _end(self, step: Step) -> None:
        if step.started is not None and step.took is None:
            step.took = time.monotonic() - step.started
        step.due_at = None

    def command(self, line: str) -> PillModel:
        """A line the engine sent to the client: it is the step running now."""
        text = str(line).strip()
        if not text:
            return self.model
        if self.model.phase != "plan" or not self.model.steps:
            self.model.plan([text])
            self._running = 0
            self._begin(self.model.steps[0])
            return self.model
        # A step the plan already names is the step that is running now: the plan
        # is what the engine said it would do, and this line is it being done.
        for index, step in enumerate(self.model.steps):
            if step.state == "pending" and _same(step.text, text):
                step.state = "running"
                self._running = index
                self._begin(step)
                return self.model
        if 0 <= self._running < len(self.model.steps):
            # The previous line is finished, because the engine moved on to this one.
            self.model.steps[self._running].state = "done"
            self._end(self.model.steps[self._running])
        self.model.steps.append(Step(text=text, state="running"))
        self._running = len(self.model.steps) - 1
        self._begin(self.model.steps[-1])
        return self.model

    def result(self, ok: bool) -> PillModel:
        """The client's answer: the running step is done, or it failed."""
        if 0 <= self._running < len(self.model.steps):
            self.model.steps[self._running].state = "done" if ok else "failed"
            self._end(self.model.steps[self._running])
        # Answered: nothing is running until the engine sends the next line. A
        # refused line also ends the plan there, so nothing after it is shown.
        self._running = -1
        return self.model

    def note(self, text: str) -> PillModel:
        """One line under the step that just ran, about how it ran.

        Background mode's answer to "did that take my mouse" belongs on the row that
        took it, or did not, rather than in a summary at the end: the person is
        watching that row while the next step runs. The row keeps its mark and its
        time; this is a third thing, and it is the one the mode's promise rests on.
        """
        words = " ".join(str(text or "").split())
        if not words:
            return self.model
        for step in reversed(self.model.steps):
            if step.state in ("running", "done"):
                step.note = words
                break
        return self.model

    def finished(self, *, ok: bool = True) -> PillModel:
        """The task is over: no step is left marked as running."""
        for step in self.model.steps:
            if step.state == "running":
                step.state = "done" if ok else "failed"
                self._end(step)
            elif ok and step.state == "pending" and step.text.strip().lower().startswith("done"):
                # The plan's own closing `done` step is never sent as a line, so it
                # would stay unticked on a task that has finished.
                step.state = "done"
        self._running = -1
        return self.model

    def unverified(self, reason: str = "") -> PillModel:
        """The task ended with nothing to vouch for its effect.

        The row keeps the mark for what the line actually did - it ran, so it is the
        settled mark - and says the word where a measured time would be. Nothing is
        turned red: this is not a failure, it is the honest third answer.
        """
        for step in reversed(self.model.steps):
            if step.state == "done":
                step.unverified = True
                break
        self._running = -1
        return self.model

    # -- the states around it ----------------------------------------------
    def listening(self) -> PillModel:
        self._running = -1
        return self.model.listening()

    def heard(self, transcript: str) -> PillModel:
        return self.model.heard(transcript)

    def say(self, text: str) -> PillModel:
        return self.model.say(text)

    def failed(self, reason: str) -> PillModel:
        for step in self.model.steps:
            if step.state == "running":
                step.state = "failed"
                step.reason = reason
                self._end(step)
        self._running = -1
        self.model.reason = reason
        if self.model.phase == "plan" and self.model.steps:
            # A task with a list stays a list: the failed row carries the reason and
            # the header says it stopped, so the person sees which step and why
            # instead of the list collapsing into one line. A step that was never
            # running (nothing was sent) takes the reason on the first one left.
            # The reason goes on the failed row itself: a stopped row with no
            # reason is the pill saying something went wrong and nothing more.
            if not any(step.state == "failed" and step.reason for step in self.model.steps):
                for step in self.model.steps:
                    if step.state == "failed":
                        step.reason = reason
                        break
                else:
                    for step in self.model.steps:
                        if step.state == "pending":
                            step.state = "failed"
                            step.reason = reason
                            break
            return self.model
        self.model._enter("error")  # noqa: SLF001 - the model owns the phase change
        return self.model

    # -- what is on screen -------------------------------------------------
    def running_step(self) -> str:
        """The step the pill is showing as running, or "" when none is."""
        if 0 <= self._running < len(self.model.steps):
            return self.model.steps[self._running].text
        return ""

    def ticked(self) -> list[str]:
        """The steps the client acknowledged, in order."""
        return [step.text for step in self.model.steps if step.state == "done"]
