"""Taking back what the agent did, and saying plainly when it cannot.

The journal records what happened; this reads it back and undoes the last action, or
the last few, through the same client the actions went through. Every reversal is
written into the same journal as its own line, so the log tells the whole truth: what
the agent did, and what was taken back.

Three answers, and the difference between them is the point:

* **reversible** - a typed line, when the field can still be read. The text was at the
  end of the field, the field still shows it, the caret is still at the end, and the
  reversal is one backspace per character, each one checked by reading the field again
  and finding exactly one character gone from the end. A reversal that reads back is
  the only kind this calls done.
* **nothing to put back** - an action that changed nothing on screen, or that typed
  nothing. Said, and the next older action is what "the last action" then means.
* **cannot be reversed** - a click, a key press, a drag, a scroll, an open. Each says
  why. A click on Send has sent the mail; Ctrl+S has saved the file; no program that
  did not write the app can take those back, and a product that says it can is lying
  to the person using it.

What this never does: delete text the agent did not type. Before the first backspace
the focused field is read and compared with what the journal says it held after the
typing, and the caret is required to be at the end of it. Anything else - a different
field, a person's edit, an app that cleared itself, a caret someone moved - and
nothing is sent, with the reason written down.

The one action that cannot be undone is an undo: undoing an undo is a redo, and this
does not do that.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from drishti.redact import redact

__all__ = [
    "BACKSPACE",
    "CLIENT_TEXT_LIMIT",
    "Entry",
    "Field",
    "Nothing",
    "Plan",
    "Refusal",
    "SILENT",
    "Taken",
    "Undoer",
    "entries",
    "plan",
    "typing_evidence",
]

# What the client reports of a field's text. The actor caps what it hands back
# (`shown[:200]` in drishti/actor.py), so a field at this length may be truncated and
# where the typed text starts cannot be known from it. Undo refuses rather than
# guessing a prefix off the end of a cut string.
CLIENT_TEXT_LIMIT = 200

# One press of the key that rubs out, named the way the client names it.
BACKSPACE = "backspace"

# Verbs that say something to the person or draw on their screen and change nothing in
# their apps. They are not actions to take back, and they do not use up a `--last`.
SILENT = frozenset({"say", "note", "done", "ink", "point", "inspect", "wait", "el_point", "el_focus", "el_inspect"})


@dataclass(frozen=True)
class Field:
    """What the focused field holds, and where the caret is in it.

    The caret is what makes a backspace safe: at the end of the text, a backspace
    removes the last character of the string that was just read, which is the only
    thing this program can know it is removing. `caret` is None when the control could
    not say, and None is a refusal rather than an assumption.
    """

    text: str
    caret: int | None = None


@dataclass(frozen=True)
class Entry:
    """One journal record, as undo reads it."""

    number: int
    line: str
    verb: str
    screen_before: str = ""
    screen_after: str = ""
    action: dict[str, Any] = field(default_factory=dict)
    # A line that was only planned never touched the machine, so there is nothing to take
    # back and undo must not try: a reversal of a line that never ran is a press the
    # person did not ask for on a screen that never changed.
    planned: bool = False

    @property
    def typed_chars(self) -> int:
        try:
            return int(self.action.get("typed_chars") or 0)
        except (TypeError, ValueError):
            return 0

    @property
    def field_after(self) -> str | None:
        held = self.action.get("field_after")
        return held if isinstance(held, str) else None


@dataclass(frozen=True)
class Plan:
    """A reversal that will be sent, and what the field must read before and after."""

    entry: Entry
    keys: tuple[str, ...]
    expect_now: str
    expect_after: str
    sentence: str


# Both expectations are the journal's own text, which is redacted at the writer, so a
# live read is redacted the same way before it is compared with either of them.


@dataclass(frozen=True)
class Nothing:
    """An action with nothing to put back, and the reason."""

    entry: Entry
    sentence: str


@dataclass(frozen=True)
class Refusal:
    """An action this program will not pretend to take back, and the reason."""

    entry: Entry
    sentence: str


@dataclass(frozen=True)
class Taken:
    """What was done about one entry, for the person and for the report."""

    entry: Entry
    sentence: str
    sent: bool = False
    verified: bool = False

    @property
    def counts(self) -> bool:
        return self.sent and self.verified


def _undoable(entry: Entry) -> bool:
    """Whether undo may consider this line at all: not silent, and not only planned."""
    return entry.verb not in SILENT and not entry.planned


def _verb_of(row: dict[str, Any]) -> str:
    action = row.get("action")
    if isinstance(action, dict):
        named = action.get("verb")
        if isinstance(named, str) and named:
            return named
    line = str(row.get("line") or "")
    if line.startswith("undo:"):
        return "undo"
    head = line.strip().split(" ", 1)[0].lower()
    return head if head.isalpha() else ""


def typing_evidence(typed: str, shown: str | None) -> dict[str, Any]:
    """What undo will need to put one typed line back, read off the field it landed in.

    Three facts, and every one of them is only knowable at the moment of the typing:
    how many characters went in, whether they sit at the end of the field (the one place
    a backspace is certain to remove the right characters), and what the field held
    before them, which is a prefix of what the client reported.

    A field at the client's reporting limit may have been cut short, and then a prefix
    taken off its end is not where the text starts. That is recorded as capped, and undo
    refuses rather than deleting into the middle of somebody's text. The text itself is
    stored by the journal, which redacts it on the way out: the count is what a backspace
    needs, and it is a number, so it survives redaction intact.
    """
    if not isinstance(shown, str):
        # Nothing read the field back, so there is nothing to say about where the text
        # sits or what it was typed into.
        return {
            "typed_chars": len(typed),
            "text_at_end": False,
            "capped": False,
            "field_before": None,
            "field_after": None,
        }
    capped = len(shown) >= CLIENT_TEXT_LIMIT
    at_end = bool(typed) and shown.endswith(typed) and not capped
    return {
        "typed_chars": len(typed),
        "text_at_end": at_end,
        "capped": capped,
        "field_before": shown[: len(shown) - len(typed)] if at_end else None,
        "field_after": shown,
    }


def entries(rows: Iterable[dict[str, Any]]) -> list[Entry]:
    """Every journal record as an entry, oldest first, keeping the line numbers."""
    out: list[Entry] = []
    for number, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            continue
        action = row.get("action")
        out.append(
            Entry(
                number=number,
                line=str(row.get("line") or ""),
                verb=_verb_of(row),
                screen_before=str(row.get("before") or ""),
                screen_after=str(row.get("after") or ""),
                action=dict(action) if isinstance(action, dict) else {},
                planned=bool(row.get("planned")),
            )
        )
    return out


def _typing(entry: Entry) -> Plan | Nothing | Refusal:
    count = entry.typed_chars
    if count <= 0:
        return Nothing(entry, "that line typed nothing, so there was nothing to put back")
    if entry.field_after is None:
        return Refusal(
            entry,
            "nothing read the field back when this was typed, so I cannot tell what my text is sitting in",
        )
    if entry.action.get("capped"):
        return Refusal(
            entry,
            f"the client reports at most {CLIENT_TEXT_LIMIT} characters of a field and this one was longer, "
            "so I cannot tell where my text starts",
        )
    if not entry.action.get("text_at_end"):
        return Refusal(
            entry,
            "my text is not at the end of the field, so deleting at the caret could delete text I did not type",
        )
    before = entry.action.get("field_before")
    expect_after = before if isinstance(before, str) else ""
    presses = f"{count} backspace" + ("" if count == 1 else "s")
    return Plan(
        entry,
        keys=tuple([BACKSPACE] * count),
        expect_now=entry.field_after,
        expect_after=expect_after,
        sentence=f"press {presses}, which takes back the text this line typed",
    )


def plan(entry: Entry) -> Plan | Nothing | Refusal:
    """What undoing this entry would mean, decided from the journal alone."""
    verb = entry.verb
    if verb in ("type", "el_type"):
        return _typing(entry)
    if verb == "undo":
        return Refusal(entry, "that line is itself an undo, and undoing an undo is a redo; this does not do that")
    if verb in ("click", "double"):
        if entry.screen_before and entry.screen_before == entry.screen_after:
            return Nothing(entry, "that click changed nothing on screen, so there was nothing to put back")
        return Refusal(
            entry,
            "a click's effect belongs to the app it landed in; I cannot take back what it did there",
        )
    if verb in ("move", "point", "el_point"):
        return Nothing(entry, "moving the pointer changed nothing, so there was nothing to put back")
    if verb == "press":
        return Refusal(
            entry,
            "a key press goes to the app, and only a field this program typed into can be put back",
        )
    if verb == "scroll":
        return Refusal(entry, "the app moved its own view, and I cannot put it back where it was")
    if verb == "drag":
        return Refusal(entry, "a drag moves things inside the app, and I cannot put them back where they were")
    if verb == "open":
        return Refusal(entry, "closing again what I opened could lose work in it, so I will not")
    if verb in ("hold", "release"):
        return Refusal(
            entry,
            "a held button is the app's, and only a field this program typed into can be put back",
        )
    return Refusal(entry, f"I do not know how to take back {verb or 'that line'}")


Send = Callable[[str], "str | None"]
Read = Callable[[], "Field | None"]


class Undoer:
    """Takes back the last actions, through the caller's own client and journal.

    `send` posts one key and answers an error sentence or None. `read_field` reads the
    focused field, or answers None when nothing on this machine can. `book` is the
    journal to write the reversals into; None is a preview, which writes nothing.
    """

    def __init__(
        self,
        book: Any | None,
        send: Send,
        read_field: Read | None = None,
        *,
        report: Callable[[str], None] | None = None,
    ) -> None:
        self.book = book
        self.send = send
        self.read_field = read_field
        self.report = report

    # -- what the person is told -------------------------------------------

    def _say(self, sentence: str) -> None:
        if self.report is not None:
            self.report(sentence)

    def _write(self, entry: Entry, sentence: str, *, sent: bool, verified: bool) -> None:
        if self.book is None:
            return
        self.book.record(
            f"undo: {sentence}",
            sent=sent,
            verified=verified,
            detail=f"takes back: {entry.line}",
            action={"verb": "undo", "takes_back": entry.line, "journal_line": entry.number},
        )

    # -- the work ----------------------------------------------------------

    def _read(self) -> Field | None:
        if self.read_field is None:
            return None
        return self.read_field()

    def _carry_out(self, item: Plan) -> Taken:
        """Send one reversal, checking every press against the field it changed."""
        live = self._read()
        if live is None:
            sentence = (
                "nothing on this machine can read that field back, so I cannot tell whether my text is "
                "still there; nothing was touched"
            )
            self._write(item.entry, sentence, sent=False, verified=False)
            return Taken(item.entry, sentence)

        if redact(live.text) != item.expect_now:
            sentence = "the field does not read what this line left in it any more, so I did not delete anything"
            self._write(item.entry, sentence, sent=False, verified=False)
            return Taken(item.entry, sentence)

        if live.caret is None:
            sentence = (
                "I cannot tell where the caret is, so I cannot tell what a backspace would delete; nothing was touched"
            )
            self._write(item.entry, sentence, sent=False, verified=False)
            return Taken(item.entry, sentence)

        if live.caret != len(live.text):
            sentence = "the caret is not at the end of the field, so a backspace would delete text I did not type; nothing was touched"
            self._write(item.entry, sentence, sent=False, verified=False)
            return Taken(item.entry, sentence)

        held = live.text
        for sent_presses in range(1, len(item.keys) + 1):
            error = self.send(item.keys[sent_presses - 1])
            if error:
                sentence = f"the client refused a backspace ({error}); {sent_presses - 1} were sent before it"
                self._write(item.entry, sentence, sent=sent_presses > 1, verified=False)
                return Taken(item.entry, sentence, sent=sent_presses > 1, verified=False)
            after = self._read()
            if after is None:
                sentence = (
                    f"sent {sent_presses} backspace{'s' if sent_presses != 1 else ''}, and nothing could read the "
                    "field afterwards, so I cannot confirm it is back to what it was"
                )
                self._write(item.entry, sentence, sent=True, verified=False)
                return Taken(item.entry, sentence, sent=True, verified=False)
            if after.text != held[:-1]:
                sentence = (
                    "the field did not lose the character at the end of it, so I stopped rather than deleting "
                    "something I did not type"
                )
                self._write(item.entry, sentence, sent=True, verified=False)
                return Taken(item.entry, sentence, sent=True, verified=False)
            held = after.text

        verified = redact(held) == item.expect_after
        if verified:
            sentence = f"took it back: {len(item.keys)} backspace{'s' if len(item.keys) != 1 else ''}, and the field reads what it read before"
        else:
            sentence = (
                f"sent {len(item.keys)} backspace{'s' if len(item.keys) != 1 else ''}, and the field does not read "
                "what it read before the typing, so the reversal is not complete"
            )
        self._write(item.entry, sentence, sent=True, verified=verified)
        return Taken(item.entry, sentence, sent=True, verified=verified)

    def undo(self, last: int = 1) -> list[Taken]:
        """Take back the last `last` actions, newest first, and stop at the first wall.

        A refusal stops the walk: undoing an older action while a newer one still
        stands leaves the machine in a state neither the person nor the journal can
        describe. An action with nothing to put back does not stop it - nothing was
        left behind, so the last thing still on the machine is the one before it.
        """
        wanted = max(1, int(last))
        if self.book is None:
            return []
        from .journal import records

        chosen = [entry for entry in entries(records(self.book.path)) if _undoable(entry)][-wanted:]
        if not chosen:
            return []
        done: list[Taken] = []
        for entry in reversed(chosen):
            verdict = plan(entry)
            if isinstance(verdict, Nothing):
                self._write(entry, verdict.sentence, sent=False, verified=False)
                self._say(verdict.sentence)
                done.append(Taken(entry, verdict.sentence))
                continue
            if isinstance(verdict, Refusal):
                self._write(entry, verdict.sentence, sent=False, verified=False)
                self._say(verdict.sentence)
                done.append(Taken(entry, verdict.sentence))
                break
            taken = self._carry_out(verdict)
            self._say(taken.sentence)
            done.append(taken)
            if not taken.verified:
                break
        return done


def preview(book: Any, last: int = 1) -> Sequence[Plan | Nothing | Refusal]:
    """What `undo(last)` would do, decided without sending or writing anything."""
    from .journal import records

    chosen = [entry for entry in entries(records(book.path)) if _undoable(entry)][-max(1, int(last)) :]
    return [plan(entry) for entry in reversed(chosen)]
