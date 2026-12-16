"""A mistake journal: the route that failed, the route that worked, remembered.

Fixing a mistake is good; not making it twice is better. This is a small store that
lives in the user's own app-data folder, outside the repository and outside the
installed program, so it survives a restart and a reinstall of the binary. When a
command fails on one route and then works on another, that is recorded, and the next
time the same *shape* of command comes up the working route is tried first.

Two limits, both deliberate:

* **It never keeps what the user typed or what was on screen.** A command is stored
  as a shape - the verb, the kind of thing, and the app - with quoted text, numbers
  and names stripped. The journal is a routing memory, not a transcript, and a
  journal that quietly held his messages would be a different and much worse thing.
* **It is capped and evicted.** Old, rarely useful entries go first, so the file
  cannot grow without limit and the preferences it holds stay recent.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .repair import ROUTES

MAX_ENTRIES = 200
VERSION = 1

# Words that carry no routing information: politeness, filler, pronouns.
_FILLER = frozenset(
    "please the a an this that it me my to for on in and then also just now "
    "chey cheyyi cheyandi karo kijiye kar do".split()
)

# The vocabulary a routing shape is allowed to keep. Anything outside it is the
# user's own content - a track, a filename, a message - and becomes <text>.
_VOCAB = frozenset(
    """
    open close click type press search find go send make cut trim join export render
    play pause resume stop next previous mute volume up down song music video track
    file folder window screen button menu tab app error message mail inbox email reply
    draft caption captions vertical reel photo image sheet deck document note
    circle box arrow label point annotate draw highlight try again fix correct undo
    redo retry into onto from with at by first last seconds
    spotify youtube vlc chrome notepad excel word edge firefox whatsapp telegram
    """.split()
)

_VERBS = frozenset(
    """
    open close click type press search find go send make cut trim join export render
    play pause resume stop next previous mute circle box arrow label point annotate
    draw highlight try fix correct undo redo retry
    """.split()
)


def journal_path() -> Path:
    """Where the journal lives: the user's app data, never the working tree."""
    override = os.environ.get("DRISHTI_JOURNAL")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":  # pragma: no cover - not this box
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "Drishti" / "mistakes.json"


def command_shape(command: str, *, app: str = "") -> str:
    """The routing shape of a command, with everything personal taken out.

    "play kesariya on spotify" becomes "play spotify <text>": the shape says what
    kind of command it was and which app it was for, and keeps none of what the
    user actually said. The first word is always kept, because in Telugu and
    Tenglish the verb can be last and the first word is all there is to hold on to.
    """
    text = (command or "").strip().lower()
    text = re.sub(r"'[^']*'|\"[^\"]*\"", "<text>", text)
    text = re.sub(r"\b[\w.-]+\.(mp4|mov|docx|pptx|xlsx|csv|png|pdf|txt)\b", "<file>", text)
    text = re.sub(r"\b\d+(?:\.\d+)?\b", "<n>", text)
    words = [word for word in re.split(r"[^a-z<>\u0c00-\u0c7f\u0900-\u097f]+", text) if word]
    kept: list[str] = []
    dropped = False
    for index, word in enumerate(words):
        if word in _FILLER:
            continue
        if word in _VERBS or word in _VOCAB or word in ("<text>", "<file>", "<n>"):
            kept.append(word)
        elif index == 0:
            kept.append(word)
        else:
            dropped = True
    if dropped:
        kept.append("<text>")
    shape = " ".join(kept[:5]) or "<empty>"
    if app:
        shape += f" @{app.strip().lower()}"
    return shape


@dataclass
class Entry:
    """One remembered routing outcome."""

    shape: str
    app: str = ""
    failed_route: str = ""
    worked_route: str = ""
    count: int = 1
    last_seen: str = ""

    def key(self) -> tuple[str, str, str, str]:
        return (self.shape, self.app, self.failed_route, self.worked_route)


@dataclass
class MistakeJournal:
    """The store itself: load, record, ask, and save atomically."""

    path: Path = field(default_factory=journal_path)
    entries: list[Entry] = field(default_factory=list)
    _loaded: bool = False

    def load(self) -> MistakeJournal:
        if self._loaded:
            return self
        self._loaded = True
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.entries = []
            return self
        items = raw.get("entries") if isinstance(raw, dict) else None
        if not isinstance(items, list):
            self.entries = []
            return self
        self.entries = []
        for item in items:
            if not isinstance(item, dict) or "shape" not in item:
                continue
            try:
                self.entries.append(
                    Entry(
                        shape=str(item.get("shape") or ""),
                        app=str(item.get("app") or ""),
                        failed_route=str(item.get("failed_route") or ""),
                        worked_route=str(item.get("worked_route") or ""),
                        count=int(item.get("count") or 1),
                        last_seen=str(item.get("last_seen") or ""),
                    )
                )
            except (TypeError, ValueError):
                continue
        return self

    def record(
        self,
        command: str,
        *,
        failed_route: str,
        worked_route: str,
        app: str = "",
        now: str = "",
    ) -> Entry:
        """Remember that this shape failed on one route and worked on another."""
        self.load()
        shape = command_shape(command, app=app)
        for entry in self.entries:
            if entry.shape == shape and entry.failed_route == failed_route and entry.worked_route == worked_route:
                entry.count += 1
                entry.last_seen = now or entry.last_seen
                self.save()
                return entry
        entry = Entry(
            shape=shape,
            app=app,
            failed_route=failed_route,
            worked_route=worked_route,
            count=1,
            last_seen=now,
        )
        self.entries.append(entry)
        self._evict()
        self.save()
        return entry

    def preferred(self, command: str, *, app: str = "") -> list[str]:
        """The route order to try for this command: what worked last time first."""
        self.load()
        shape = command_shape(command, app=app)
        routes: list[str] = []
        relevant = [entry for entry in self.entries if entry.shape == shape and entry.worked_route]
        relevant.sort(key=lambda entry: entry.count, reverse=True)
        for entry in relevant:
            if entry.worked_route not in routes:
                routes.append(entry.worked_route)
        avoid = {entry.failed_route for entry in relevant}
        for route in ROUTES:
            if route in routes:
                continue
            if route in avoid:
                # A route that failed for this shape goes after the untried ones.
                continue
            routes.append(route)
        for route in ROUTES:
            if route in avoid and route not in routes:
                routes.append(route)
        return routes

    def forget(self, command: str, *, app: str = "") -> int:
        """Drop what is known about one command shape. Returns how many entries went."""
        self.load()
        shape = command_shape(command, app=app)
        before = len(self.entries)
        self.entries = [entry for entry in self.entries if entry.shape != shape]
        removed = before - len(self.entries)
        if removed:
            self.save()
        return removed

    def _evict(self) -> None:
        """Keep the cap: the least useful entries go first."""
        if len(self.entries) <= MAX_ENTRIES:
            return
        # Least seen, then oldest. A tie on both goes in file order.
        self.entries.sort(key=lambda entry: (entry.count, entry.last_seen))
        self.entries = self.entries[len(self.entries) - MAX_ENTRIES :]

    def save(self) -> None:
        """Write atomically, so a crash mid-write cannot corrupt the journal."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": VERSION, "entries": [asdict(entry) for entry in self.entries]}
        handle, temp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".mistakes-", suffix=".json")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=1)
            os.replace(temp, self.path)
        except OSError:
            Path(temp).unlink(missing_ok=True)
            raise
