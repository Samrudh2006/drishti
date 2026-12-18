"""Whether a person answered, or only a prompt was shown.

Row 30 of the audit is his own sentence: "A confirmation a person actually answers".
The path existed - the pill draws the question, the client reads the answer - but
what came back over the wire was `{"approved": true}` and nothing else, so the brain
could not tell a hardware click on the Yes button from a client that answered itself:
a headless runner, an unattended one, a timeout written down as a yes, or a reply
replayed from an earlier question. Every one of those shapes has approved an action
in some product; the point of this module is that none of them can here.

The evidence the desktop client can attest is strong because Windows attests it: the
click is only taken when `GetCurrentInputMessageSource` says the message came from a
hardware mouse (`IMO_HARDWARE`), was posted after the question was painted, and landed
inside the box the question drew for that answer. `pill/win.py` takes that reading;
this module decides what it is worth.

Three tiers, and the caller says which one it needs:

* **attested** - a hardware click, inside the named button, after the question was
  shown, on the question that is still open. This is what a mandatory approval needs.
* **remote** - a person answered somewhere else (the phone), which is a real answer
  but not a reading of this machine's input. It may approve an ordinary question and
  never a desktop-bound one.
* **none** - nobody answered: a timeout, a headless client, a reply with no evidence,
  an input that came before the question, or a reply for a different question.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

ATTESTED = "attested"
REMOTE = "remote"
NONE = "none"

# The ways a person can answer on this desktop. Anything else - "none", a missing
# field, a word nobody defined - is not an input and cannot be an answer.
WAYS = ("click", "key")


@dataclass(frozen=True)
class Evidence:
    """What the client can say about the input that produced an answer."""

    how: str = "none"
    attested: bool = False
    # The client's own monotonic clock, for the input and for the moment the question
    # was painted. Both are the same clock, so the comparison is meaningful; the brain
    # never compares them with its own clock, which is a different process.
    at: float | None = None
    shown_at: float | None = None
    point: tuple[int, int] | None = None
    inside: bool | None = None
    window: str = ""

    @classmethod
    def read(cls, data: Any) -> Evidence | None:
        if not isinstance(data, Mapping):
            return None
        point = data.get("point")
        at_point: tuple[int, int] | None = None
        if isinstance(point, (list, tuple)) and len(point) == 2 and all(type(n) is int for n in point):
            at_point = (int(point[0]), int(point[1]))
        return cls(
            how=str(data.get("how") or "none"),
            attested=data.get("attested") is True,
            at=_number(data.get("at")),
            shown_at=_number(data.get("shown_at")),
            point=at_point,
            inside=data.get("inside") if isinstance(data.get("inside"), bool) else None,
            window=str(data.get("window") or "")[:64],
        )

    def payload(self) -> dict[str, Any]:
        return {
            "how": self.how,
            "attested": self.attested,
            "at": self.at,
            "shown_at": self.shown_at,
            "point": list(self.point) if self.point else None,
            "inside": self.inside,
            "window": self.window,
        }

    def sentence(self) -> str:
        """How this answer reads in a log a person can follow."""
        if self.how == "none":
            return "no input was recorded"
        where = f" at {self.point[0]},{self.point[1]}" if self.point else ""
        return f"{self.how}{where}"


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def read(reply: Any) -> tuple[bool | None, Evidence | None, str]:
    """The answer, its evidence, and the question it claims to answer.

    A bare bool is what an older client sends: a person's answer with nothing behind
    it, which is a remote answer and never an attested one.
    """
    if isinstance(reply, Mapping):
        approved = reply.get("approved")
        if approved is None and "evidence" not in reply:
            return None, None, ""
        return (approved is True, Evidence.read(reply.get("evidence")), str(reply.get("confirm_id") or ""))
    if isinstance(reply, bool):
        return reply, None, ""
    return None, None, ""


def tier(approved: bool | None, evidence: Evidence | None, *, asked: str = "") -> tuple[str, str]:
    """Which kind of answer this is, and the sentence that says why."""
    if approved is None:
        return NONE, "nobody answered, so nothing was done"
    if evidence is None:
        return NONE, "the question was shown, but nothing shows a person answered it"
    if evidence.how not in WAYS:
        return NONE, "the question was shown, but nothing shows a person answered it"
    if not evidence.attested:
        return NONE, "that input was not from a person's mouse or keyboard, so it is not an answer"
    if evidence.inside is False:
        return NONE, "that click was outside the buttons I drew, so it is not an answer"
    if evidence.at is not None and evidence.shown_at is not None:
        if evidence.at < evidence.shown_at:
            return NONE, "that input came before I asked, so it was not an answer"
    if asked and evidence.window and evidence.window != asked:
        return NONE, "that answer belongs to a different question"
    return ATTESTED, "you confirmed it" if approved else "you did not confirm it, so nothing was done"


def verdict(reply: Any, *, confirm_id: str = "", require: str = ATTESTED) -> tuple[bool, str, str]:
    """Whether the action may run, the sentence that says why, and the tier.

    `require="any"` accepts a remote answer too (the phone, or a client that cannot
    attest its input); it still refuses an answer with no evidence at all when the
    reply says it came from a desktop, because that is the shape this module exists
    to refuse.
    """
    approved, evidence, claimed = read(reply)
    if confirm_id and claimed and claimed != confirm_id:
        return False, "that answer was for a different question, so nothing was done", NONE
    kind, why = tier(approved, evidence)
    if kind == NONE:
        # A bare bool from an older client is a person's word without a reading of the
        # input. It is allowed only where nothing stronger was asked for.
        if require != ATTESTED and approved is True and evidence is None:
            return True, "you confirmed it", REMOTE
        return False, why, NONE
    if require == ATTESTED and kind != ATTESTED:
        return False, "only an answer given on this desktop can approve that, so nothing was done", kind
    return approved is True, why, kind
