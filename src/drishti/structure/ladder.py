"""Finding the control a person named, when its name is not the one they said.

The product's claim is that Drishti presses a control by its name instead of guessing
a pixel. That claim is only true while the name matches. In a real app it often does
not: the button called "Save" is titled "Save changes", a mnemonic puts an "&" in
front of it, the app upper-cases it, or the word sits beside an icon button that has
no name of its own. Today those cases end in a refusal or, worse, a click at a
coordinate, and neither is good enough.

So a name is resolved by a ladder: a fixed sequence of recoveries, each one weaker
evidence than the one before, and the first rung that can answer does. The order is
the design, and it is:

1. ``exact`` - the control's name, trimmed, is the name the person used. Nothing was
   added, removed or re-spelled, so this is the app's own word for the control.
2. ``variant`` - the same name after normalising what a person cannot see and what a
   platform adds: NFKC, case folding, collapsed whitespace, a leading ``&`` mnemonic,
   a trailing colon or ellipsis, a trailing accelerator like ``(Ctrl+S)``. The
   difference is invisible on screen, so it is still the same name.
3. ``contained`` - one name carries the other, on word boundaries: asked "Save", the
   control is "Save changes"; asked "Save changes", the control is "Save". The app
   added a qualifier, or the person did. This is the first rung that is an inference
   about intent rather than about spelling, which is why it comes third.
4. ``beside`` - the control has no name of its own (an icon button, an unnamed edit)
   and the name is next to it: a text label in the same row or directly above or
   below, or the group around it when that group names exactly one actionable control.
   The layout says which control the word belongs to. Weakest of the name rungs,
   because it reads geometry instead of the tree's own word.
5. ``reread`` - nothing above found it, or the list is older than we will act on, so
   the frame is read again once and rungs 1-4 run on the fresh list. A control that
   appeared after the read (a dialog that opened, a list that rendered) is found here,
   and a stale list is never trusted: an exact match against a three-second-old table
   is an old answer, not an exact one.

Two rules hold on every rung, and they are the reason this module exists in the shape
it does:

* **It finds, it never guesses.** A rung that produces two or more plausible controls
  stops the ladder and returns ``ask`` with every candidate named. There is no score,
  no "best match", no ranking that always returns something. A caller that cannot ask
  a person must treat ``ask`` as "do not act".
* **It never decides what an action costs.** A recovered target is returned as a
  row, and the caller builds its line the ordinary way, so the gate, the tiers and the
  permission level see exactly the shape they see for an exact match. A recovered
  "Delete" is as irreversible as a typed one, and an unnamed recovered control is
  still a ``changing`` click. Nothing here can raise or lower a tier.

A disabled control is found and reported, not skipped: a rung that finds the only
"Save" greyed out stops with ``ask`` rather than letting a later rung route around it
to some other control.

Everything here is pure: rows in, an answer out, no clock, no Windows, no engine.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Any, Callable, Iterable, Sequence

from drishti.engine.letters import fold_lookalikes

FOUND = "found"
ASK = "ask"
NONE = "none"

EXACT = "exact"
VARIANT = "variant"
CONTAINED = "contained"
BESIDE = "beside"
REREAD = "reread"

# The four rungs that read names, in the order they are tried.
NAME_RUNGS = (EXACT, VARIANT, CONTAINED, BESIDE)
# Every rung, for a report that has to say what was tried.
RUNGS = NAME_RUNGS + (REREAD,)

# Geometry, in the frame's pixels. A label counts as beside a control when the two
# share at least half the smaller one's height (same row) or width (stacked), and the
# gap between them is no more than a few characters. The negative bound lets a label
# overlap its control slightly, which themed apps do.
ROW_OVERLAP = 0.5
BESIDE_GAP = 48
STACK_GAP = 24
OVERLAP_TOLERANCE = 8

MAX_NAME_CHARS = 80

# A trailing accelerator an app draws in the name: "Save (Ctrl+S)", "Print (⌘P)".
_ACCELERATOR = re.compile(r"\s*[\(\[](?:ctrl|control|alt|option|shift|cmd|command|win|⌘|⌥|⇧)[^\)\]]*[\)\]]\s*$", re.I)
# Trailing punctuation an app adds to a label: "Name:", "More…", "Loading...".
_TRAILING = re.compile(r"[:\uff1a]+$|[\u2026]+$|\.{3,}$")


def role_name(role: str) -> str:
    """The role as a person would say it: the accessibility prefix off, lower case."""
    text = (role or "").strip()
    if len(text) > 2 and text[:2].upper() == "AX":
        text = text[2:]
    return text.lower() or "element"


def normalised(text: str) -> str:
    """The name as a reader sees it, for the ``variant`` rung.

    Compatibility forms folded (so fullwidth and ligatures read as their letters),
    case folded, whitespace collapsed, a leading mnemonic ``&`` dropped, and the
    trailing punctuation and accelerator an app adds removed. Nothing is removed from
    the middle: two names that differ by a word are not the same name.

    Lookalike letters are read as the Latin ones they imitate, with the table the risk
    gate uses: a control titled "Ѕave" and one titled "Save" are the same word on
    screen, and a person who says "Save" means either. Folding here rather than at the
    ``exact`` rung is deliberate - an exact match still wins, so this only decides the
    case where no control is spelled the way the person said it.
    """
    out = unicodedata.normalize("NFKC", text or "")
    out = out.replace("\u00a0", " ")
    out = " ".join(out.casefold().split())
    out = _ACCELERATOR.sub("", out).strip()
    if out.startswith("&"):
        out = out[1:].strip()
    return fold_lookalikes(_TRAILING.sub("", out).strip())


def _carries(haystack: str, needle: str) -> bool:
    """``needle`` inside ``haystack`` on word boundaries, so "save" misses "saveas"."""
    if len(needle) < 2 or len(haystack) < 2:
        return False
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None


@dataclass(frozen=True)
class Row:
    """One control, as the ladder reads it.

    ``number`` is the id the caller's table uses (the element id for an engine table,
    the 1-based position for the client's list). ``ancestor`` is the nearest named
    group around a control that has no name of its own, and it is what the rung 4
    answer fills in when the name was found beside the control instead of on it.
    """

    number: int
    role: str
    name: str
    rect: tuple[int, int, int, int] | None = None
    enabled: bool = True
    ancestor: str = ""
    dialog: str = ""
    # Read from a picture rather than from the app's tree (`structure/ocr.py`). The row
    # has a role of `text` because a word in a picture has no other role, and the
    # vocabulary deliberately does not let `text` be pressed - so this flag is what
    # makes a word in a picture recoverable by name without making a label in a tree
    # pressable.
    ocr: bool = False

    def describe(self) -> str:
        """`button "Save changes"`, for a sentence a person reads."""
        name = " ".join(self.name.split())[:MAX_NAME_CHARS]
        return f"{role_name(self.role)} {name!r}" if name else role_name(self.role)


@dataclass(frozen=True)
class Answer:
    """What the ladder concluded: one control, a question, or nothing.

    ``state`` is the whole contract. ``FOUND`` carries exactly one ``row``; ``ASK``
    carries the ``candidates`` and a ``question`` for a person; ``NONE`` carries the
    ``alternatives`` worth naming so a miss is never silent. ``rung`` says which
    recovery answered, so a report can count them.
    """

    state: str
    rung: str = ""
    row: Row | None = None
    candidates: tuple[Row, ...] = ()
    question: str = ""
    alternatives: tuple[str, ...] = ()

    @property
    def found(self) -> bool:
        return self.state == FOUND and self.row is not None


# ------------------------------------------------------------------ the rows


def _rect_of(el: dict[str, Any]) -> tuple[int, int, int, int] | None:
    box = []
    for key in ("x", "y", "w", "h"):
        value = el.get(key)
        if type(value) is not int:
            return None
        box.append(value)
    return (box[0], box[1], box[2], box[3])


def _name_of(el: dict[str, Any]) -> str:
    """The control's own name, by the same keys the engine's element vocabulary uses."""
    for key in ("title", "label", "placeholder", "help", "id"):
        value = el.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def rows_of(table: Any) -> list[Row]:
    """The rows of an element table (`ElementTable.elements`) in the ladder's shape."""
    items = getattr(table, "elements", None)
    if not isinstance(items, dict):
        return []
    out: list[Row] = []
    for number, el in items.items():
        if not isinstance(el, dict):
            continue
        try:
            key = int(number)
        except (TypeError, ValueError):
            continue
        ancestor = el.get("ancestor")
        dialog = el.get("dialog")
        out.append(
            Row(
                number=key,
                role=str(el.get("role") or ""),
                name=_name_of(el),
                rect=_rect_of(el),
                enabled=el.get("enabled") is not False,
                ancestor=ancestor.strip() if isinstance(ancestor, str) else "",
                dialog=dialog.strip() if isinstance(dialog, str) else "",
                ocr=str(el.get("subrole") or "").strip().lower() == "ocr",
            )
        )
    return out


def element_for(row: Row, table: Any) -> dict[str, Any]:
    """The table's own row for a recovered control, carrying the evidence that found it.

    The ancestor a rung 4 answer fills in is copied onto the element because that is
    where every reader of an element looks for "the name this control goes by when it
    has none of its own": the safety gate's name floor, the tier rule and the sentence
    a person is shown. A recovered control must be described, and priced, by the word
    that identified it.
    """
    items = getattr(table, "elements", {})
    el = items.get(row.number) if isinstance(items, dict) else None
    out = dict(el) if isinstance(el, dict) else {"role": row.role, "title": row.name}
    if row.ancestor and not out.get("ancestor"):
        # A label found beside a control is written onto it only when it makes the
        # action cost more. A word is never used to prove a control ordinary: that
        # would let a recovery turn an unnamed click (``changing``) into a named one
        # (``local``), and the tiers are the one thing recovery may not soften. The
        # import is here rather than at the top so the client, which resolves names
        # too, does not carry the risk word lists for a path it never runs.
        from drishti.decide.local import risky

        if risky(row.ancestor):
            out["ancestor"] = row.ancestor
    if row.name and not _name_of(out):
        out["title"] = row.name
    return out


# ------------------------------------------------------------------ eligibility


def _actionable_role(role: str) -> bool:
    """A role that can be pressed, from the vocabulary's own action table."""
    from .elements import ROLE_ACTIONS

    return bool(ROLE_ACTIONS.get(role_name(role), frozenset()))


def _role_ok(row: Row, roles: frozenset[str] | None) -> bool:
    """Whether the caller's action can use this row's role.

    ``roles`` None means "a role that can be pressed": a static text label that happens
    to carry the name is not a control, and letting it be a candidate would turn every
    labelled button into a two-control question. A caller that needs a narrower set - a
    routine replaying the role it recorded - passes it.

    A row read from a picture is the exception, and it is the whole reason the flag
    exists: its role is ``text`` because that is all a picture can say, and without this
    a word in a canvas could be found by no recovery at all - on exactly the screens
    where recovery is the only way to find anything.
    """
    if roles is None:
        if row.ocr and role_name(row.role) == "text":
            return True
        return _actionable_role(row.role)
    return role_name(row.role) in roles


def _has_own_name(row: Row) -> bool:
    """Whether the control carries a word of its own, rather than a symbol or nothing."""
    return any(char.isalnum() for char in row.name)


# ------------------------------------------------------------------ the rungs


def _by_exact(rows: Sequence[Row], wanted: str, roles: frozenset[str] | None) -> list[Row]:
    return [row for row in rows if row.name.strip() == wanted and _role_ok(row, roles)]


def _by_variant(rows: Sequence[Row], wanted: str, roles: frozenset[str] | None) -> list[Row]:
    want = normalised(wanted)
    if not want:
        return []
    return [row for row in rows if row.name.strip() and normalised(row.name) == want and _role_ok(row, roles)]


def _by_contained(rows: Sequence[Row], wanted: str, roles: frozenset[str] | None) -> list[Row]:
    want = normalised(wanted)
    if len(want) < 2:
        return []
    out = []
    for row in rows:
        name = normalised(row.name)
        if not name or not _role_ok(row, roles) or not row.enabled:
            continue
        if _carries(name, want) or _carries(want, name):
            out.append(row)
    return out


def _overlap(a0: int, a1: int, b0: int, b1: int) -> int:
    return min(a1, b1) - max(a0, b0)


def _beside(control: tuple[int, int, int, int], label: tuple[int, int, int, int]) -> bool:
    """Whether ``label`` sits next to ``control``: same row, or directly above/below."""
    cx, cy, cw, ch = control
    lx, ly, lw, lh = label
    if cw <= 0 or ch <= 0 or lw <= 0 or lh <= 0:
        return False
    if _overlap(cy, cy + ch, ly, ly + lh) >= ROW_OVERLAP * min(ch, lh):
        left = cx - (lx + lw)
        right = lx - (cx + cw)
        if -OVERLAP_TOLERANCE <= left <= BESIDE_GAP or -OVERLAP_TOLERANCE <= right <= BESIDE_GAP:
            return True
    if _overlap(cx, cx + cw, lx, lx + lw) >= ROW_OVERLAP * min(cw, lw):
        above = cy - (ly + lh)
        below = ly - (cy + ch)
        if -OVERLAP_TOLERANCE <= above <= STACK_GAP or -OVERLAP_TOLERANCE <= below <= STACK_GAP:
            return True
    return False


def _group_names_it(row: Row, want: str) -> bool:
    """An unnamed control inside a group whose name is the word asked for.

    A group name cannot say which of its children was meant, so every unnamed control
    in that group is a candidate and the ordinary ambiguity rule decides: one is a
    recovery, two or more is a question. That is why the sibling count is not checked
    here - counting candidates is the same rule, applied once, in one place.
    """
    return bool(row.ancestor) and normalised(row.ancestor) == want


def _says(label: str, want: str) -> bool:
    """Whether a label is the word that was asked for, said once or more.

    OCR reads the same word twice on one line ("Save Save"), and the row is still the
    label beside the control. What this does not accept is a line that carries the word
    among others: "File Edit Save" is a toolbar, and naming a control after it would
    put a whole menu bar on a button.
    """
    said = normalised(label).split()
    words = want.split()
    return bool(said) and bool(words) and set(said) == set(words)


def _by_beside(rows: Sequence[Row], wanted: str, roles: frozenset[str] | None) -> list[Row]:
    want = normalised(wanted)
    if not want:
        return []
    labels = [
        row
        for row in rows
        if row.rect is not None and not _actionable_role(row.role) and row.name.strip() and _says(row.name, want)
    ]
    out = []
    for row in rows:
        if not row.enabled or not _actionable_role(row.role) or not _role_ok(row, roles):
            continue
        if _has_own_name(row):
            continue  # a control with a word of its own is never given a neighbour's
        beside = [
            label for label in labels if row.rect is not None and label.rect is not None and _beside(row.rect, label.rect)
        ]
        if beside:
            # The word that identified it is carried on the row, because it is the word a
            # person will be shown and the word the gate's name floor has to read.
            out.append(replace(row, ancestor=beside[0].name))
        elif _group_names_it(row, want):
            out.append(row)
    return out


def _rung(name: str, rows: Sequence[Row], wanted: str, roles: frozenset[str] | None) -> list[Row]:
    if name == EXACT:
        return _by_exact(rows, wanted, roles)
    if name == VARIANT:
        return _by_variant(rows, wanted, roles)
    if name == CONTAINED:
        return _by_contained(rows, wanted, roles)
    if name == BESIDE:
        return _by_beside(rows, wanted, roles)
    raise ValueError(f"unknown rung {name!r}")


# ------------------------------------------------------------------ the answer


def _candidates_question(wanted: str, candidates: Sequence[Row]) -> str:
    names = ", ".join(row.describe() for row in candidates[:4])
    more = "" if len(candidates) <= 4 else f", and {len(candidates) - 4} more"
    return f"{len(candidates)} controls could be {wanted!r} ({names}{more}), so I am asking which one"


def _nearest(rows: Sequence[Row], wanted: str) -> tuple[str, ...]:
    """Up to three names worth showing when nothing matched. Never a target."""
    want = normalised(wanted)
    words = [word for word in want.split() if len(word) > 2]
    out: list[str] = []
    for row in rows:
        if not row.name.strip():
            continue
        name = normalised(row.name)
        if words and any(_carries(name, word) for word in words):
            out.append(row.describe())
        if len(out) == 3:
            return tuple(out)
    if out:
        return tuple(out)
    for row in rows:
        if row.enabled and _actionable_role(row.role) and row.name.strip():
            out.append(row.describe())
        if len(out) == 3:
            break
    return tuple(out)


def _search(
    rows: Sequence[Row],
    wanted: str,
    roles: frozenset[str] | None,
    acting: bool,
    reread: Callable[[], Iterable[Row] | None] | None,
    prefix: str,
) -> Answer:
    """Rungs 1-4 on one list, then one re-read, then the answer."""
    for rung in NAME_RUNGS:
        found = _rung(rung, rows, wanted, roles)
        if not found:
            continue
        if len(found) > 1:
            return Answer(ASK, prefix + rung, candidates=tuple(found), question=_candidates_question(wanted, found))
        row = found[0]
        if acting and not row.enabled:
            return Answer(
                ASK,
                prefix + rung,
                candidates=(row,),
                question=f"{row.describe()} is greyed out, so I did not press it",
            )
        return Answer(FOUND, prefix + rung, row=row)
    got = reread() if reread is not None else None
    fresh = list(got) if got is not None else None
    if fresh is not None:
        return _search(fresh, wanted, roles, acting, None, REREAD + ":")
    return Answer(
        NONE,
        (prefix + REREAD).rstrip(":"),
        alternatives=_nearest(rows, wanted),
        question=f"no control is called {wanted!r}",
    )


def resolve(
    rows: Iterable[Row],
    wanted: str,
    *,
    roles: frozenset[str] | None = None,
    acting: bool = True,
    stale: bool = False,
    reread: Callable[[], Iterable[Row] | None] | None = None,
) -> Answer:
    """Find the control ``wanted`` names, or say why it cannot be found.

    ``roles`` narrows the search to the roles the caller's action can use (a recorded
    routine insists on the role it recorded; a press accepts anything pressable).
    ``acting`` False is for a line that only looks (focus, point): a greyed-out control
    can still be pointed at. ``stale`` says the list is older than the caller will act
    on, so rungs 1-4 are not run against it at all and ``reread`` is asked first: an
    exact match on an old list is an old answer. ``reread`` is called at most once per
    resolve, so a caller cannot be made to read the screen in a loop.
    """
    asked = " ".join((wanted or "").split())
    if not asked:
        return Answer(NONE, question="no control was named")
    if stale:
        got = reread() if reread is not None else None
        fresh = list(got) if got is not None else None
        if fresh is None:
            return Answer(
                ASK,
                REREAD,
                question="the list of controls I have is too old to act on, and I could not read the screen again",
            )
        return _search(fresh, asked, roles, acting, None, REREAD + ":")
    return _search(list(rows), asked, roles, acting, reread, "")
