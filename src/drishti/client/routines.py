"""The routines this machine keeps: the file, and the rules the brain will apply to it.

`routines.set` is the one lane the client owns end to end. The brain holds the
catalogue for the session and replays a named plan on "run <name>", but it reads
no client files and writes none: what it can replay is exactly what this client
last sent it. So the file is the feature. A client that never sends the message
leaves the session's catalogue empty, and "run <name>" answers "unknown routine"
for every name there is - a lane that is wired at both ends it can see and open
in the middle.

What a routine is comes from the brain (`task.updated` carries one for a
successful, user-started task, as the protocol document describes), and this
module does not invent one. What it does own is the two ways the file can be
wrong:

* a row the brain would refuse. `routines.set` is answered with an error, and an
  error closes the session, so one hand-edited row would take the whole
  connection with it. Every row is checked against the same rules the brain
  applies before any of them is sent, and the ones that fail are named on the
  console and left out.
* a list longer than the brain accepts. It refuses more than [`CAP`] rows, so a
  file that grew past the cap is trimmed here, oldest first, rather than sent.

Nothing secret is in a routine: the brain keeps role and label, never a field
value, a typed word, an element number or a coordinate.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from drishti.engine.routines import Routine

from .firstrun import state_dir

# The brain refuses a longer list (`server/routines.py`), and a refusal there is
# an error that closes the session.
CAP = 32
MAX_NAME = 80


def path() -> Path:
    """Where the catalogue lives: the client's own state folder."""
    return state_dir() / "routines.json"


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _public(value: Any, limit: int) -> bool:
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable()


def plan_ok(plan: Any) -> bool:
    """Whether the brain would read this plan without refusing the message.

    The brain's own reader, not a copy of its rules: a plan this client keeps has to
    be one the brain accepts, and two definitions of that are two chances to drift.
    It is stricter than it looks - a request that reads as a sensitive field is
    refused, so "open my mail" is not a routine anybody can keep.
    """
    try:
        Routine.read(plan)
    except ValueError:
        return False
    return True


def row_ok(row: Any) -> bool:
    return (
        isinstance(row, dict)
        and set(row) == {"name", "plan"}
        and _public(row.get("name"), MAX_NAME)
        and plan_ok(row.get("plan"))
    )


def read_rows() -> tuple[list[dict[str, Any]], list[str]]:
    """The rows to send, and one sentence per row that was left out.

    A missing file is an empty catalogue, not a fault: a person who has never kept
    a routine has nothing to register. A file that is not JSON, or not this shape,
    is a fault, and it is said out loud instead of being read as empty - a
    catalogue that quietly emptied itself is worse than one that says it is broken.
    """
    file = path()
    try:
        text = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [], []
    except OSError as exc:
        return [], [f"could not read {file}: {exc}"]
    try:
        data = json.loads(text)
    except ValueError as exc:
        return [], [f"{file} is not JSON ({exc}); no routine is registered"]
    rows = data.get("routines") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return [], [f"{file} has no list of routines; none is registered"]
    kept: list[dict[str, Any]] = []
    complaints: list[str] = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        if not row_ok(row):
            complaints.append(f"routine {index + 1} in {file} is not one the brain accepts; left out")
            continue
        key = _key(row["name"])
        if key in seen:
            complaints.append(f"routine {index + 1} in {file} repeats the name {row['name']!r}; left out")
            continue
        seen.add(key)
        kept.append({"name": row["name"], "plan": row["plan"]})
    if len(kept) > CAP:
        complaints.append(f"{file} holds {len(kept)} routines; only the newest {CAP} are registered")
        kept = kept[-CAP:]
    return kept, complaints


def write_rows(rows: list[dict[str, Any]]) -> Path:
    """Replace the file with these rows, through a temporary so a half file is never read."""
    file = path()
    file.parent.mkdir(parents=True, exist_ok=True)
    temporary = file.with_name(file.name + ".tmp")
    temporary.write_text(json.dumps({"routines": rows}, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, file)
    return file


def name_for(plan: dict[str, Any]) -> str:
    """The name a routine takes: the words the person used, which is what they will say again."""
    request = plan.get("request") if isinstance(plan, dict) else None
    name = " ".join(request.split()) if isinstance(request, str) else ""
    return name[:MAX_NAME]


def remember(plan: Any) -> tuple[list[dict[str, Any]], str, bool]:
    """Keep this plan under its own name: the rows to send, the name, and whether it is new.

    A name already in the file is replaced, not duplicated: the brain refuses two
    rows with one name, and the person's most recent run of the same request is the
    one worth replaying. Past the cap the oldest row goes, so the file cannot grow
    into a list the brain refuses.
    """
    rows, _ = read_rows()
    name = name_for(plan) if plan_ok(plan) else ""
    if not name:
        return rows, "", False
    key = _key(name)
    fresh = not any(_key(row["name"]) == key for row in rows)
    kept = [row for row in rows if _key(row["name"]) != key]
    kept.append({"name": name, "plan": plan})
    return kept[-CAP:], name, fresh
