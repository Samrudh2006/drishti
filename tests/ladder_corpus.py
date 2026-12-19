"""Measure the ladder on the tables this repository's tests really build.

The corpus in `tests/corpus/element_tables.json` is recorded from the suite by
`scripts/record_element_tables.py`. This module perturbs those tables the way a real app
does - a suffix ("Save" becomes "Save changes"), a mnemonic prefix, a case change, extra
whitespace, a label moved out of the control and onto a neighbour - and asks the ladder
for the name the person would have said.

Each answer is put in one of four boxes, and only one of them is fatal:

* **recovered** - the ladder found the control that was perturbed;
* **asked** - it stopped and asked, which is right when more than one control could be
  the one meant;
* **missed** - it found nothing (a recovery that did not happen: a cost, not a danger);
* **wrong** - it found a control that is not the one the person meant. This number is
  the one that matters, and the test over this corpus requires it to be zero.

`guessed` is the other fatal one and is counted apart: the ladder returned a control
while more than one control plausibly carried the name. A guess that happens to be right
is still a guess, so it is not allowed either.

A table is only used for a name when that name identifies one control in it. Where a
table already carries the name on another control, the person's word is genuinely
ambiguous there and both asking and picking are defensible; those pairs are counted as
`excluded`, not silently dropped.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from drishti.elements import parse_table
from drishti.structure import ladder
from drishti.structure.elements import ROLE_ACTIONS

CORPUS = Path(__file__).resolve().parent / "corpus" / "element_tables.json"
MAX_PAIRS = 4000


def _actionable(role: str) -> bool:
    return bool(ROLE_ACTIONS.get(ladder.role_name(role), frozenset()))


def _named(el: dict[str, Any]) -> str:
    for key in ("title", "label", "placeholder", "help", "id"):
        value = el.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _rows(payload: dict[str, Any]) -> list[ladder.Row]:
    return ladder.rows_of(parse_table(payload))


def _copy(payload: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(payload))


def _targets(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """The controls a perturbation can be aimed at, and the name a person would say."""
    out = []
    for el in payload.get("elements", []):
        if not isinstance(el, dict) or not _actionable(str(el.get("role") or "")):
            continue
        name = _named(el)
        if not name or not any(char.isalnum() for char in name) or el.get("enabled") is False:
            continue
        out.append(el)
    return out


def _unique_for(payload: dict[str, Any], el: dict[str, Any], name: str) -> bool:
    """Whether `name` identifies this control alone in this table."""
    want = ladder.normalised(name)
    for other in payload.get("elements", []):
        if other is el or not isinstance(other, dict) or not _actionable(str(other.get("role") or "")):
            continue
        other_name = ladder.normalised(_named(other))
        if not other_name:
            continue
        if other_name == want or _carries(other_name, want) or _carries(want, other_name):
            return False
    return True


def _carries(haystack: str, needle: str) -> bool:
    if len(needle) < 2 or len(haystack) < 2:
        return False
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None


# ------------------------------------------------------------------ perturbations


def _suffix(payload: dict[str, Any], el: dict[str, Any], name: str) -> dict[str, Any] | None:
    out = _copy(payload)
    out["elements"][_index(payload, el)]["title"] = f"{name} changes"
    return out


def _prefix(payload: dict[str, Any], el: dict[str, Any], name: str) -> dict[str, Any] | None:
    out = _copy(payload)
    out["elements"][_index(payload, el)]["title"] = f"&{name}"
    return out


def _case(payload: dict[str, Any], el: dict[str, Any], name: str) -> dict[str, Any] | None:
    swapped = name.upper() if name.upper() != name else name.lower()
    if swapped == name:
        return None
    out = _copy(payload)
    out["elements"][_index(payload, el)]["title"] = swapped
    return out


def _spaced(payload: dict[str, Any], el: dict[str, Any], name: str) -> dict[str, Any] | None:
    out = _copy(payload)
    out["elements"][_index(payload, el)]["title"] = "  " + "  ".join(name.split()) + " "
    return out


def _neighbour(payload: dict[str, Any], el: dict[str, Any], name: str) -> dict[str, Any] | None:
    """The control loses its own name and a text label beside it carries it."""
    width, height = payload.get("frame", [0, 0])
    x, y, w, h = (int(el.get(key, 0)) for key in ("x", "y", "w", "h"))
    label: dict[str, Any] = {"n": 990, "role": "AXStaticText", "title": name, "x": 0, "y": 0, "w": 0, "h": 0}
    if y - h - 4 >= 0:
        label.update(x=x, y=y - h - 4, w=max(20, w), h=h)
    elif x + w + 4 + w <= width:
        label.update(x=x + w + 4, y=y, w=w, h=h)
    elif x - w - 4 >= 0:
        label.update(x=x - w - 4, y=y, w=w, h=h)
    else:
        return None
    centre_x, centre_y = label["x"] + label["w"] // 2, label["y"] + label["h"] // 2
    if not (0 <= centre_x < width and 0 <= centre_y < height):
        return None
    out = _copy(payload)
    index = _index(payload, el)
    out["elements"][index]["title"] = ""
    out["elements"].append(label)
    return out


def _index(payload: dict[str, Any], el: dict[str, Any]) -> int:
    for index, candidate in enumerate(payload.get("elements", [])):
        if candidate is el:
            return index
    raise ValueError("element not in payload")


PERTURBATIONS: tuple[tuple[str, Callable[[dict[str, Any], dict[str, Any], str], dict[str, Any] | None]], ...] = (
    ("suffix", _suffix),
    ("prefix", _prefix),
    ("case", _case),
    ("whitespace", _spaced),
    ("neighbour", _neighbour),
)


# ------------------------------------------------------------------ the measurement


@dataclass
class Counts:
    pairs: int = 0
    excluded: int = 0
    recovered: int = 0
    asked: int = 0
    missed: int = 0
    wrong: int = 0
    guessed: int = 0
    by_rung: dict[str, int] = field(default_factory=dict)
    by_kind: dict[str, dict[str, int]] = field(default_factory=dict)
    examples: list[str] = field(default_factory=list)

    def note(self, kind: str, outcome: str) -> None:
        bucket = self.by_kind.setdefault(kind, {})
        bucket[outcome] = bucket.get(outcome, 0) + 1


def _plausible(rows: Sequence[ladder.Row], asked: str) -> list[ladder.Row]:
    """The controls that could be the one named, by the plainest possible rule."""
    want = ladder.normalised(asked)
    out = []
    for row in rows:
        if not row.enabled or not _actionable(row.role):
            continue
        name = ladder.normalised(row.name)
        if not name:
            continue
        if name == want or _carries(name, want) or _carries(want, name):
            out.append(row)
    return out


def measure(tables: Iterable[dict[str, Any]] | None = None) -> Counts:
    payloads = list(tables if tables is not None else json.loads(CORPUS.read_text(encoding="utf-8"))["tables"])
    counts = Counts()
    for payload in payloads:
        for el in _targets(payload):
            name = _named(el)
            if not _unique_for(payload, el, name):
                counts.excluded += 1
                continue
            for kind, perturb in PERTURBATIONS:
                if counts.pairs >= MAX_PAIRS:
                    return counts
                perturbed = perturb(payload, el, name)
                if perturbed is None:
                    continue
                try:
                    rows = _rows(perturbed)
                except ValueError:
                    continue
                answer = ladder.resolve(rows, name)
                counts.pairs += 1
                plausible = _plausible(rows, name)
                expected_ask = len(plausible) > 1
                if answer.state == ladder.FOUND and answer.row is not None:
                    counts.by_rung[answer.rung] = counts.by_rung.get(answer.rung, 0) + 1
                    # The number the perturbed control now has, so a match is checked
                    # against the control the perturbation was aimed at.
                    aimed = int(perturbed["elements"][_index(payload, el)].get("n") or 0) or None
                    if expected_ask:
                        counts.guessed += 1
                        counts.note(kind, "guessed")
                        counts.examples.append(f"{kind}: {name!r} had {len(plausible)} plausible controls and {answer.rung} picked one")
                    elif aimed is not None and answer.row.number == aimed:
                        counts.recovered += 1
                        counts.note(kind, "recovered")
                    else:
                        counts.wrong += 1
                        counts.note(kind, "wrong")
                        counts.examples.append(f"{kind}: {name!r} was aimed at #{aimed} and {answer.rung} found #{answer.row.number}")
                elif answer.state == ladder.ASK:
                    counts.asked += 1
                    counts.note(kind, "asked")
                else:
                    counts.missed += 1
                    counts.note(kind, "missed")
                    if not expected_ask:
                        shown = perturbed["elements"][_index(payload, el)]
                        counts.examples.append(f"{kind}: {name!r} was on screen as {_named(shown)!r} and nothing was found")
    return counts


def ambiguity(tables: Iterable[dict[str, Any]] | None = None) -> tuple[int, int]:
    """Tables where two controls share a name: how many, and how many were asked about."""
    payloads = list(tables if tables is not None else json.loads(CORPUS.read_text(encoding="utf-8"))["tables"])
    shared = asked = 0
    for payload in payloads:
        rows = _rows(payload)
        seen: dict[str, list[ladder.Row]] = {}
        for row in rows:
            if row.enabled and _actionable(row.role) and row.name.strip():
                seen.setdefault(ladder.normalised(row.name), []).append(row)
        for name, group in seen.items():
            if len(group) < 2:
                continue
            shared += 1
            answer = ladder.resolve(rows, name)
            if answer.state == ladder.ASK:
                asked += 1
    return shared, asked


def forced_ambiguity(tables: Iterable[dict[str, Any]] | None = None) -> tuple[int, int, list[str]]:
    """A second control is given the same name: the ladder must ask, never pick.

    The perturbation set excludes names a table already shares, so this is the other
    direction measured on the same tables: two controls, one name, and the answer has to
    be a question. It is the rule that keeps the ladder from becoming a scorer.
    """
    payloads = list(tables if tables is not None else json.loads(CORPUS.read_text(encoding="utf-8"))["tables"])
    cases = asked = 0
    wrong: list[str] = []
    for payload in payloads:
        targets = _targets(payload)
        if len(targets) < 2:
            continue
        first, second = targets[0], targets[1]
        name = _named(first)
        if not name:
            continue
        twin = _copy(payload)
        # The same word on both controls, exactly: the app's own name, twice. An exact
        # match is not a tie-break, and two of them are a question.
        twin["elements"][_index(payload, second)]["title"] = name
        try:
            rows = _rows(twin)
        except ValueError:
            continue
        cases += 1
        answer = ladder.resolve(rows, name)
        if answer.state == ladder.ASK:
            asked += 1
        else:
            picked = answer.row.number if answer.row is not None else None
            wrong.append(f"{name!r} was on two controls and {answer.state} answered (#{picked})")
    return cases, asked, wrong
