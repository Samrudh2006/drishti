"""Work that happens on a clock, not when someone says it.

He asked for automations on Dec 18 ("Also automations undali mawa kavalisinavi").
What the tree had was a task queue: `scheduler.py` runs the asks of one utterance
in order, and a recorded routine is replayed by hand when he says its name. Nothing
read a clock, so "every morning at nine" had nowhere to live and did not survive
the session it was said in.

This module is that place. It keeps a small file of automations - a schedule, the
words of the ask, and when it last ran - and answers two questions: which of them
are due now, and when is the next one. The session asks it every half minute and
submits a due automation as an ordinary task, so an automation is queued behind
whatever the person is doing rather than fighting it for the screen.

Three rules that keep a clock from lying:

* **A missed slot fires once, not N times.** A laptop asleep for a day wakes to one
  "good morning", not twenty-four. The next slot is always computed from now.
* **A schedule that cannot be read is not saved.** A bad hour or a bad weekday is
  refused with a sentence, because a silently-never-firing automation is worse than
  no automation: the person believes it is running.
* **A fire that failed is recorded, and the next slot still comes.** A model that
  was down at nine does not stop the one at ten, and the person can see the failure
  in the row rather than guessing.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from drishti.private_dir import ensure_private

# How many automations one person can keep. Enough for a day's routines, small enough
# that the tick is cheap and a typo cannot fill the file.
MAX_AUTOMATIONS = 32

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

# The part of the day the person named, as an hour. "Every morning" is nine because
# that is when a morning starts for someone who says it.
_DAY_PARTS = {"morning": 9, "afternoon": 15, "evening": 18, "night": 21}


def _iso(when: datetime) -> str:
    return when.replace(microsecond=0).isoformat()


def _read_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


@dataclass(frozen=True)
class When:
    """A schedule: a time of day, a weekday, or a stretch of minutes."""

    kind: str  # "daily" | "weekly" | "interval"
    hour: int = 9
    minute: int = 0
    days: tuple[int, ...] = ()  # Monday is 0, as datetime.weekday() counts
    minutes: int = 0

    def __post_init__(self) -> None:
        if self.kind not in ("daily", "weekly", "interval"):
            raise ValueError(f"unknown schedule {self.kind!r}")
        if self.kind == "interval":
            if not 5 <= self.minutes <= 24 * 60:
                raise ValueError("an interval is between 5 minutes and a day")
            return
        if not (0 <= self.hour <= 23 and 0 <= self.minute <= 59):
            raise ValueError("that is not a time of day")
        if self.kind == "weekly" and (not self.days or any(not 0 <= d <= 6 for d in self.days)):
            raise ValueError("that is not a weekday")

    def next_after(self, now: datetime) -> datetime:
        """The first slot strictly after `now`.

        Strictly after, so a slot that already ran cannot run again, and a slot that
        was missed while the machine slept is not replayed: the next one is the next.
        """
        if self.kind == "interval":
            return now + timedelta(minutes=self.minutes)
        today = now.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
        if self.kind == "daily":
            return today if today > now else today + timedelta(days=1)
        for ahead in range(0, 8):
            day = today + timedelta(days=ahead)
            if day.weekday() in self.days and day > now:
                return day
        return today + timedelta(days=7)

    def describe(self) -> str:
        if self.kind == "interval":
            if self.minutes % 60 == 0:
                hours = self.minutes // 60
                return "every hour" if hours == 1 else f"every {hours} hours"
            return f"every {self.minutes} minutes"
        at = f"{self.hour:02d}:{self.minute:02d}"
        if self.kind == "daily":
            return f"every day at {at}"
        names = ", ".join(WEEKDAYS[d].capitalize() for d in self.days)
        return f"every {names} at {at}"

    def payload(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "hour": self.hour,
            "minute": self.minute,
            "days": list(self.days),
            "minutes": self.minutes,
        }

    @classmethod
    def read(cls, data: Any) -> When:
        if not isinstance(data, dict):
            raise ValueError("invalid schedule")
        days = data.get("days") or []
        if not isinstance(days, list) or any(type(day) is not int for day in days):
            raise ValueError("invalid weekday list")
        return cls(
            kind=str(data.get("kind", "")),
            hour=int(data.get("hour", 9)),
            minute=int(data.get("minute", 0)),
            days=tuple(int(day) for day in days),
            minutes=int(data.get("minutes", 0)),
        )


@dataclass
class Automation:
    """One ask, its schedule, and what happened the last time it ran."""

    id: str
    request: str
    when: When
    name: str = ""
    enabled: bool = True
    created: str = ""
    last_run: str = ""
    last_result: str = ""
    next_run: str = ""

    @property
    def title(self) -> str:
        return self.name or self.request[:80]

    def next_at(self) -> datetime | None:
        return _read_iso(self.next_run)

    def payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "request": self.request,
            "when": self.when.payload(),
            "enabled": self.enabled,
            "created": self.created,
            "last_run": self.last_run,
            "last_result": self.last_result,
            "next_run": self.next_run,
        }

    @classmethod
    def read(cls, data: Any) -> Automation:
        if not isinstance(data, dict):
            raise ValueError("invalid automation")
        request = data.get("request")
        if not isinstance(request, str) or not request.strip() or len(request) > 500 or not request.isprintable():
            raise ValueError("invalid automation request")
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex),
            request=request.strip(),
            when=When.read(data.get("when")),
            name=str(data.get("name") or ""),
            enabled=data.get("enabled", True) is not False,
            created=str(data.get("created") or ""),
            last_run=str(data.get("last_run") or ""),
            last_result=str(data.get("last_result") or ""),
            next_run=str(data.get("next_run") or ""),
        )


class AutomationStore:
    """The file of automations, saved atomically so a crash cannot empty it."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.items: list[Automation] = []
        self.load_error = ""
        self._load()

    # -- the file ------------------------------------------------------------

    def _load(self) -> None:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError as exc:
            self.load_error = f"the automations file could not be read ({exc.strerror or exc})"
            return
        try:
            data = json.loads(raw)
            rows = data["automations"] if isinstance(data, dict) else []
            self.items = [Automation.read(row) for row in rows]
        except (ValueError, KeyError, TypeError) as exc:
            # Kept aside rather than overwritten: one bad byte must not cost the
            # person every routine they set up, and the next save would otherwise
            # write an empty file over it.
            kept = self.path.with_name(self.path.name + ".corrupt")
            try:
                self.path.replace(kept)
            except OSError:
                pass
            self.items = []
            self.load_error = f"the automations file could not be used ({exc}); it was kept as {kept.name}"

    def save(self) -> None:
        ensure_private(self.path.parent)
        payload = {"automations": [item.payload() for item in self.items]}
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    # -- what is in it -------------------------------------------------------

    def all(self) -> list[Automation]:
        return list(self.items)

    def find(self, key: str) -> Automation | None:
        """By id, by name, or by the ask's own words - whatever the person said."""
        wanted = " ".join(str(key).split()).casefold()
        for item in self.items:
            if item.id == key:
                return item
        for item in self.items:
            if item.name and item.name.casefold() == wanted:
                return item
        for item in self.items:
            if item.request.casefold() == wanted:
                return item
        return None

    def add(self, request: str, when: When, *, name: str = "", now: datetime | None = None) -> Automation:
        """Save an automation, or hand back the one that already says this.

        The same ask on the same schedule twice is one automation: saying it again is
        how a person checks it is set, not a request for a second copy that fires
        twice.
        """
        if len(self.items) >= MAX_AUTOMATIONS:
            raise ValueError(f"there are already {MAX_AUTOMATIONS} automations; remove one first")
        wanted = " ".join(request.split())
        for item in self.items:
            if item.request.casefold() == wanted.casefold() and item.when == when:
                return item
        moment = now or datetime.now()
        item = Automation(
            id=uuid.uuid4().hex[:12],
            request=wanted,
            when=when,
            name=" ".join(name.split())[:80],
            created=_iso(moment),
            next_run=_iso(when.next_after(moment)),
        )
        self.items.append(item)
        self.save()
        return item

    def remove(self, key: str) -> bool:
        item = self.find(key)
        if item is None:
            return False
        self.items.remove(item)
        self.save()
        return True

    def enable(self, key: str, on: bool = True) -> Automation | None:
        item = self.find(key)
        if item is None:
            return None
        item.enabled = on
        if on:
            item.next_run = _iso(item.when.next_after(datetime.now()))
        self.save()
        return item

    # -- the clock -----------------------------------------------------------

    def due(self, now: datetime | None = None) -> list[Automation]:
        """The automations whose next slot has come, each at most once.

        A slot that was missed while the machine was off is due at the next tick and
        fires once: the next slot is computed from the moment it fired, so a day
        asleep is one "good morning" and not a day of them.
        """
        moment = now or datetime.now()
        ready: list[Automation] = []
        for item in self.items:
            if not item.enabled:
                continue
            next_at = item.next_at()
            if next_at is None:
                # A row from an older file, or one whose stamp could not be read: the
                # schedule is still good, so the next slot is worked out from now.
                item.next_run = _iso(item.when.next_after(moment))
                self.save()
                continue
            if next_at <= moment:
                ready.append(item)
        return ready

    def fired(self, item: Automation, *, ok: bool, summary: str, now: datetime | None = None) -> Automation:
        """Record one run and schedule the next slot from the moment it fired."""
        moment = now or datetime.now()
        item.last_run = _iso(moment)
        item.last_result = ("ok: " if ok else "failed: ") + " ".join(summary.split())[:300]
        item.next_run = _iso(item.when.next_after(moment))
        self.save()
        return item


# ------------------------------------------------------------------- the words


_TIME = re.compile(r"\b(?:at\s+)?(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<part>am|pm)?\b", re.IGNORECASE)
_EVERY_MINUTES = re.compile(
    r"\bevery\s+(?:(?P<count>\d{1,3})\s*)?(?P<unit>minutes?|mins?|hours?|hrs?)\b", re.IGNORECASE
)
_DAILY = re.compile(
    r"\b(?:every\s*day|every\s+single\s+day|daily)\b(?:\s+at\s+(?P<time>[0-9:.]+\s*(?:am|pm)?))?",
    re.IGNORECASE,
)
_DAY_PART = re.compile(
    r"\b(?:every\s+(?P<part>morning|afternoon|evening|night)|in\s+the\s+(?P<part2>morning|afternoon|evening))"
    r"\b(?:\s+at\s+(?P<time>[0-9:.]+\s*(?:am|pm)?))?",
    re.IGNORECASE,
)
_WEEKLY = re.compile(
    r"\bevery\s+(?P<day>monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
    r"(?:\s+and\s+(?P<more>(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)(?:\s*(?:,|and)\s*(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))*))?"
    r"\b(?:\s+at\s+(?P<time>[0-9:.]+\s*(?:am|pm)?))?",
    re.IGNORECASE,
)
_LEAD = re.compile(
    r"^(?:and|then|also|plus|please|ok|okay|hey|drishti|mawa|every\s+time|just)\b[\s,]*", re.IGNORECASE
)


def _clock_time(text: str) -> tuple[int, int] | None:
    """The hour and minute in "9", "9:30", "6.30 pm", "18:00" - None when unreadable."""
    found = _TIME.search(text)
    if found is None:
        return None
    hour = int(found.group("hour"))
    minute = int(found.group("minute") or 0)
    part = (found.group("part") or "").lower()
    if part == "pm" and hour < 12:
        hour += 12
    if part == "am" and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def _strip_lead(text: str) -> str:
    out = text.strip(" .,:;-")
    while True:
        new = _LEAD.sub("", out).strip(" .,:;-")
        if new == out:
            break
        out = new
    return out


def parse(text: str) -> tuple[When, str] | None:
    """The schedule and the ask in one sentence, or None when it is not one.

    "every morning at 9 open my mail" -> (daily 09:00, "open my mail")
    "every 30 minutes check the build" -> (interval 30, "check the build")
    """
    if not isinstance(text, str) or not text.strip():
        return None
    sentence = " ".join(text.split())
    when: When | None = None
    rest = ""

    if found := _EVERY_MINUTES.search(sentence):
        count = int(found.group("count") or 1)
        unit = found.group("unit").lower()
        minutes = count * 60 if unit.startswith(("hour", "hr")) else count
        when = When("interval", minutes=minutes)
        rest = sentence[: found.start()] + " " + sentence[found.end() :]
    elif found := _WEEKLY.search(sentence):
        days = [WEEKDAYS.index(found.group("day").lower())]
        for extra in re.findall(
            r"monday|tuesday|wednesday|thursday|friday|saturday|sunday", (found.group("more") or "").lower()
        ):
            if WEEKDAYS.index(extra) not in days:
                days.append(WEEKDAYS.index(extra))
        hour, minute = _clock_time(found.group("time") or "") or (9, 0)
        when = When("weekly", hour=hour, minute=minute, days=tuple(sorted(days)))
        rest = sentence[: found.start()] + " " + sentence[found.end() :]
    elif found := _DAY_PART.search(sentence):
        part = (found.group("part") or found.group("part2") or "morning").lower()
        hour, minute = _clock_time(found.group("time") or "") or (_DAY_PARTS[part], 0)
        when = When("daily", hour=hour, minute=minute)
        rest = sentence[: found.start()] + " " + sentence[found.end() :]
    elif found := _DAILY.search(sentence):
        hour, minute = _clock_time(found.group("time") or "") or (9, 0)
        when = When("daily", hour=hour, minute=minute)
        rest = sentence[: found.start()] + " " + sentence[found.end() :]

    if when is None:
        return None
    request = _strip_lead(rest)
    if not request:
        return None
    return when, request


def describe(store: AutomationStore) -> str:
    """One line per automation, for the person and for the model's context."""
    rows = []
    for item in store.all():
        state = "on" if item.enabled else "off"
        last = f"; last ran {item.last_run} ({item.last_result})" if item.last_run else ""
        rows.append(f"{item.title} - {item.when.describe()}, {state}, next {item.next_run}{last}")
    return "\n".join(rows) if rows else "no automations"


class Ticker:
    """Asks the store what is due, fires it, and records what happened.

    `fire(automation)` is the session's own submit: it returns (ok, summary) and is
    awaited, so a fire that queues behind a running task says so rather than claiming
    the work is done.
    """

    def __init__(
        self,
        store: AutomationStore,
        fire: Callable[[Automation], Any],
        *,
        interval: float = 30.0,
        clock: Callable[[], datetime] = datetime.now,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.store = store
        self._fire = fire
        self.interval = float(interval)
        self.clock = clock
        self._on_error = on_error
        self._stop = False
        self.fired = 0

    async def tick(self, now: datetime | None = None) -> list[Automation]:
        moment = now or self.clock()
        ran: list[Automation] = []
        for item in self.store.due(moment):
            try:
                answer = self._fire(item)
                if hasattr(answer, "__await__"):
                    answer = await answer
                ok, summary = answer if isinstance(answer, tuple) else (bool(answer), "ran")
            except Exception as exc:
                ok, summary = False, f"{type(exc).__name__}: {exc}"
            self.store.fired(item, ok=ok, summary=str(summary), now=moment)
            self.fired += 1
            ran.append(item)
            if not ok and self._on_error is not None:
                try:
                    self._on_error(f"{item.title}: {summary}")
                except Exception:
                    pass
        return ran

    async def run(self) -> None:
        while not self._stop:
            try:
                await self.tick()
            except Exception as exc:  # a tick that raises must not end the clock
                if self._on_error is not None:
                    self._on_error(f"tick: {type(exc).__name__}: {exc}")
            await _sleep(self.interval)

    def stop(self) -> None:
        self._stop = True


async def _sleep(seconds: float) -> None:
    import asyncio

    await asyncio.sleep(seconds)


def now_stamp() -> str:
    """The current local time, the way the file stores it."""
    return _iso(datetime.now())


def default_path(data_dir: str) -> Path:
    return Path(data_dir).expanduser() / "automations.json"


_REMOVE = re.compile(
    r"^\s*(?:remove|delete|cancel|stop|drop)\s+(?:the\s+)?automation\s+(?P<key>.+?)\s*[.!]?$",
    re.IGNORECASE,
)


def parse_remove(text: str) -> str | None:
    """The automation a sentence asks to remove, by its words or its name.

    "remove automation open my mail" -> "open my mail". A sentence that is not a
    removal is None, and the ordinary task path takes it.
    """
    if not isinstance(text, str):
        return None
    found = _REMOVE.match(" ".join(text.split()))
    if found is None:
        return None
    key = found.group("key").strip()
    return key or None
