"""Who may answer a confirmation, and what an unanswered one means.

A confirmation is the one place a run stops and waits for a person, so it is the
one place where a bug silently approves something. Four invariants, each of them
a way a run has approved itself:

* **An unanswered question is a no.** The bound belongs to the question, and when
  it runs out the answer is no - not "still waiting", and not the next person's
  keystroke.
* **A client that cannot show the question answers no.** If the client has no
  screen, the person was never asked, and silence is not consent.
* **The question cannot answer itself.** The side that asked is not a side that
  may reply, whatever it says about its own identity.
* **A key pressed before the question opened is not an answer.** Type-ahead is
  the ordinary case on a busy keyboard: a person finishing the previous sentence
  must not approve the next action by accident.
* **A yes is about a control, not about the word yes.** When the question named a
  control, the answer is bound to that control's identity: it is read again when the
  yes arrives, and a control that moved, was renamed, was disabled or lost focus
  while the person was answering is refused instead of pressed. `controlguard` owns
  that comparison; this module only says when to ask it.

The answer comes back as whatever the transport delivered - a bare bool from an
older client, or a mapping carrying who answered and when. Both are read here, so
the rule lives in one place instead of in every caller.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

# How long a person has to answer. The pill shows the same number as a countdown,
# and the client's own read of the answer is bounded by it too: a bound only at
# the top of the stack leaves the read below it blocking for ever, holding the keys
# typed for the next question.
ANSWER_S = 60.0

ASKER = "brain"


def _field(reply: Any, name: str) -> Any:
    if isinstance(reply, Mapping):
        return reply.get(name)
    return getattr(reply, name, None)


@dataclass(frozen=True)
class Confirmation:
    """One question put to a person, and the rules its answer has to meet."""

    # Session time the question was put, or None when the caller has no clock.
    opened_at: float | None = None
    asker: str = ASKER
    # Whether the client can show the question at all.
    client_has_screen: bool = True
    answer_s: float = ANSWER_S
    # The control the question named, when it named one. A yes is bound to this
    # identity: the control is read again when the answer comes back, and a yes whose
    # control moved, was renamed, was disabled, or lost focus while the person was
    # answering is refused rather than applied to whatever is there now. A question
    # that names no control carries none, and then a yes means only itself.
    control: Any = None
    focus: str = ""
    # What kind of answer this question needs: "any" is the meaning it always had (a
    # person's word, from any surface), and "attested" is a reading of this desktop's
    # own input, which is what a mandatory approval needs. `engine/answered.py` owns
    # the rules; this field is how a caller says which ones apply.
    require: str = "any"
    # The id the question was asked under, so an answer for a different question cannot
    # be taken for this one.
    confirm_id: str = ""

    def answer(
        self,
        reply: Any,
        *,
        now: float | None = None,
        after: Any = None,
        focus_now: Any = None,
    ) -> tuple[bool, str]:
        """Whether the action may run, and the sentence that says why.

        `after` is the control read again when the answer arrived, and `focus_now` is
        what has focus then. Both are only consulted for a question that named a
        control, or a caller that hands one over: a question about nothing in
        particular keeps the meaning it always had.
        """
        if reply is None:
            return False, f"nobody answered within {self.answer_s:.0f} seconds, so nothing was done"
        if self.require != "any":
            from .answered import verdict

            ok, why, _ = verdict(reply, confirm_id=self.confirm_id, require=self.require)
            if not ok:
                return False, why
        source = _field(reply, "source")
        if source is not None and str(source) == self.asker:
            # Whatever the message says about itself, the side that asked is not the
            # side that answers.
            return False, "the question cannot answer itself, so nothing was done"
        if not self.client_has_screen:
            return False, "this client has no screen to show the question on, so nothing was done"
        typed_at = _field(reply, "typed_at")
        if typed_at is not None and self.opened_at is not None:
            try:
                early = float(typed_at) < float(self.opened_at)
            except (TypeError, ValueError):
                early = True  # a stamp nobody can read is not evidence of a person answering
            if early:
                return False, "that key was pressed before I asked, so it was not an answer"
        answered_at = _field(reply, "answered_at")
        if answered_at is not None and self.opened_at is not None:
            try:
                late = float(answered_at) - float(self.opened_at) > self.answer_s
            except (TypeError, ValueError):
                late = True
            if late:
                return False, f"the answer came after {self.answer_s:.0f} seconds, so nothing was done"
        approved = _field(reply, "approved")
        if approved is None:
            approved = reply if isinstance(reply, bool) else None
        if approved is True:
            if self.control is not None or after is not None:
                # The yes is about a control, so it has to still be that control.
                from .controlguard import Approval

                bound = Approval(self.control, self.focus, self.opened_at).covers(after, focus_now)
                if not bound.ok:
                    return False, bound.sentence
            return True, "you confirmed it"
        return False, "you did not confirm it, so nothing was done"

    def window(self) -> float:
        """How long the caller should wait for the answer."""
        return float(self.answer_s)
