"""A lock a person opens, that nothing a model writes can open.

The confirmation already asks: `confirmwire` puts the question on the desktop pill,
`answered` decides what the reply is worth, and `confirmation` holds the rules an
answer has to meet. All of that decides whether one question was answered. This
module answers a different question, which no test used to ask: **is there any path
from a plan to an approval?**

A model writes command lines. Its output is parsed into verbs and arguments, and
that grammar has no verb for answering a question - `tests/test_model_cannot_approve.py`
holds the verb list to that. But "no verb today" is a promise about today's parser.
The lock is the same promise made structural:

* **Only the answer path mints.** `mint()` is called from one place: the moment a
  person's answer arrives and `answered.verdict` has already judged it. Nothing that
  reads a plan, an observation, a clipboard or a model's sentence calls it.
* **A token names the exact line.** It carries `Command.as_written` - the bytes the
  person was shown - so an approval for "press Send" cannot be spent on a different
  press that arrived later.
* **One answer, one use.** `take()` removes the token. A second line, a replay, or a
  line that differs by one character finds nothing and is refused.
* **A field question stands for the field.** The first Return in a composing field
  asks; later Returns in the same field, in the same task, are the same question and
  find the same token. That is the gate's ask-once rule, and this is where it is
  recorded as authority rather than as a flag.
* **No answer, no token, no line.** A commitment-class line that reaches the end of
  the gate without a token is refused, whatever said "allow" - a preference, a
  per-app level, a bug in a decider, or a sentence on the screen claiming the person
  already agreed.

What this lock cannot do, said rather than implied: it runs in the same process as
the model loop, so it is not a security boundary against code execution inside the
brain - only against the model's *output*, which is all a model controls. A hostile
local process, a patched build, or a client that lies about its own input is outside
it; `docs/THREAT-MODEL.md` says so in the same words.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from . import committing
from .commands import Command

# How a person can have answered. Anything else is not an answer, and `mint` refuses
# it: a caller that says "none" is saying nobody answered.
ATTESTED = "attested"
REMOTE = "remote"
TERMINAL = "terminal"
WAYS = (ATTESTED, REMOTE, TERMINAL)

# How long an unused token stays good. A token is spent within the same turn it was
# minted in the ordinary case; the bound exists so a token left behind by a crash is
# not authority an hour later.
TOKEN_LIFETIME_S = 300.0


@dataclass(frozen=True)
class Token:
    """One person's yes, bound to one line."""

    command: str
    verb: str
    how: str
    confirm_id: str
    at: float
    expires_at: float
    # A field question stands for every later Return in that field, in that task.
    scope: str = ""

    def covers(self, cmd: Command, at: float, scope: str = "") -> bool:
        if at > self.expires_at:
            return False
        if self.scope:
            # A field question: the same verb, in the same field, in the same task.
            return cmd.verb == self.verb and bool(scope) and scope == self.scope
        return cmd.as_written == self.command


@dataclass
class PersonLock:
    """The tokens a person's answers have minted, and nothing else."""

    lifetime_s: float = TOKEN_LIFETIME_S
    _tokens: list[Token] = field(default_factory=list)

    # -- what needs a person ------------------------------------------------

    def needs(
        self,
        cmd: Command,
        *,
        field: str = "",
        targets: Sequence[dict[str, Any]] = (),
        under: str = "",
        keys: Iterable[str] = (),
        irreversible: bool = False,
    ) -> committing.Commitment | None:
        """The commitment this line is, or None when it needs nobody.

        The word lists are `committing`'s own, so this cannot drift from the gate:
        a line the gate asks about is a line the lock wants a token for. An
        irreversible line (a send, a spend, a delete, a shell command) is asked
        about for that reason even when no control name matched.
        """
        found = committing.commitment(cmd, keys=set(keys), targets=targets, under=under, field=field)
        if found is not None:
            return found
        if irreversible:
            return committing.Commitment(
                committing.MONEY if cmd.verb in {"run", "write"} else committing.SEND, cmd.raw[:80]
            )
        return None

    # -- the answer path ----------------------------------------------------

    def mint(
        self,
        cmd: Command,
        *,
        how: str,
        confirm_id: str = "",
        scope: str = "",
        at: float | None = None,
    ) -> Token | None:
        """Record a person's yes for this line. The only way a token is created.

        `how` is what `answered.verdict` said the answer was worth. A caller that
        cannot say how a person answered - "none", an empty string, a word this
        module does not define - mints nothing.
        """
        if how not in WAYS:
            return None
        now = time.monotonic() if at is None else float(at)
        token = Token(
            command=cmd.as_written,
            verb=cmd.verb,
            how=how,
            confirm_id=confirm_id,
            at=now,
            expires_at=now + self.lifetime_s,
            scope=scope,
        )
        self._tokens.append(token)
        return token

    def take(self, cmd: Command, *, scope: str = "", at: float | None = None) -> Token | None:
        """Spend the token for this line, if there is one. One answer, one line."""
        now = time.monotonic() if at is None else float(at)
        self._tokens = [t for t in self._tokens if now <= t.expires_at]
        for index, token in enumerate(self._tokens):
            if token.covers(cmd, now, scope):
                if not token.scope:
                    # A line's yes is spent by the line it named. A field's yes is
                    # not: it answered "send what is in this field", and the gate asks
                    # that question once per field per task, so it stands until the
                    # task ends or the token expires.
                    del self._tokens[index]
                return token
        return None

    def held(self) -> int:
        """How many unspent tokens there are, for a log line or a test."""
        return len(self._tokens)

    def clear(self) -> None:
        """Drop every token. A new task starts with nobody having answered anything."""
        self._tokens.clear()

    def standing(self, cmd: Command, *, scope: str = "", at: float | None = None) -> bool:
        """Whether a token for this line exists, without spending it."""
        now = time.monotonic() if at is None else float(at)
        return any(t.covers(cmd, now, scope) for t in self._tokens)


def scope_of(commitment: committing.Commitment | None, field: str, epoch: int) -> str:
    """The scope a token minted for this question covers.

    A Return in a field is the one question whose answer stands for the field: the
    gate asks once and the person's yes is about "send what is in this field", not
    about one keystroke. Every other commitment is one line and one use.
    """
    if commitment is not None and commitment.once:
        return f"{epoch}:{commitment.target}"
    return ""


def needs_answer(
    cmd: Command,
    *,
    field: str = "",
    targets: Sequence[dict[str, Any]] = (),
    under: str = "",
    keys: Iterable[str] = (),
    irreversible: bool = False,
) -> bool:
    """A one-line form of `PersonLock.needs` for callers that only want the answer.

    Nothing calls it: the gate asks `PersonLock.needs` directly (`engine/safety.py`), and
    a second call site for the same rule is a second place for it to be read differently.
    Kept as the short form to reach for if a caller ever appears that must not build a
    lock, not wired today.
    """
    return (
        PersonLock().needs(cmd, field=field, targets=targets, under=under, keys=keys, irreversible=irreversible)
        is not None
    )
