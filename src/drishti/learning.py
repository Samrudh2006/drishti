"""A skill learned from a task that worked, kept only if he says yes.

Today a task that works leaves a recording and a line in the journal, and the next
time the same job comes up the model plans it again from nothing. This is the other
half: when a run finishes with lines worth repeating, they are offered as a skill -
once, in one sentence - and nothing is written until he answers.

Four rules, each because the alternative is worse:

* Only lines the command grammar already accepts become steps, and only the ones
  that do not carry a place. `click 640 360` is true of one window for one minute;
  `open "notepad"` and `type "the notes"` are true tomorrow. A skill built out of
  coordinates would fire and miss, which is worse than not having it.
* An offer is recorded before it is made, so a task he ignored is not offered again
  every time he runs it. A proposal that was never accepted must not accumulate.
* The trigger is his own words, and the gate that decides whether a skill's steps
  become the plan is `intelligence.covers` - a phrase in the request whole, or every
  content word of it. This module does not own that gate and does not restate it.
* A skill is written to the person's own folder (`intelligence.user_root`), which no
  update replaces, in the format `drishti skills` already reads.

An answer has to be an answer. "ha", "sare", "ok", "vaddu", "no" - and nothing else
counts, because "ok open chrome" is a new instruction and must not be eaten by a
question the assistant asked.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .intelligence import catalogue as _catalogue
from .intelligence import covers as _covers
from .intelligence import user_root as _user_root
from .skills import NAME_RE, Skill, SkillError, content_words, load_skill

# The verbs whose lines mean the same thing tomorrow. Everything else either names a
# place (`click`, `drag`, `move`, `scroll`, `inspect`, `copy`, the drawing verbs) or
# names an element id (`focus #3`), and both are true of one screen for one minute.
STABLE_VERBS = frozenset({"open", "type", "press", "wait", "task", "note"})
# The steps that change something. Two of these make a job; a wait and a note do not.
ACTING_VERBS = frozenset({"open", "type", "press"})

MIN_STEPS = 2
MAX_STEPS = 12

OFFERS_FILE = "skill-offers.json"

# What he says yes with, in the three ways he talks. Matched as whole words, and only
# when the whole utterance is made of these.
YES_WORDS = frozenset(
    """
    ha haa haan yes yeah yep ok okay sare sarey avunu avnu correct right keep save add
    pettuko pettukondi
    """.split()
)
NO_WORDS = frozenset(
    """
    no nope vaddu vadu ledu ledhu ignore drop cancel chalu
    """.split()
)
# Words that carry no decision either way, so "ha mawa" is still a yes.
FILLER_WORDS = frozenset("mawa bro da please it the a as skill skills this that".split())


# ------------------------------------------------------------------- the steps
def stable_steps(lines: Iterable[str]) -> list[str]:
    """The lines of a run that mean the same thing tomorrow, in order.

    A line is kept only when the command grammar reads it as a command and its verb
    is one that does not depend on where something was on this screen. A run of
    clicks keeps nothing, which is the honest answer: there is no skill there to
    keep, only a recording.
    """
    from .engine.commands import Command, parse_line

    kept: list[str] = []
    for line in lines:
        if not isinstance(line, str) or not line.strip():
            continue
        parsed = parse_line(line)
        if not isinstance(parsed, Command):
            continue
        if parsed.verb not in STABLE_VERBS:
            continue
        if parsed.verb in ("open", "type") and not str(parsed.args.get("text") or "").strip():
            continue
        if parsed.verb == "press" and not parsed.args.get("keys"):
            continue
        kept.append(" ".join(parsed.raw.split()))
        if len(kept) >= MAX_STEPS:
            break
    return kept


def worth_keeping(steps: Iterable[str]) -> bool:
    """Two lines that do something. A wait, a note and one action is not a job."""
    acting = [item for item in steps if item.split(" ", 1)[0].strip().lower() in ACTING_VERBS]
    return len(acting) >= MIN_STEPS


# ----------------------------------------------------------------- the proposal
@dataclass(frozen=True)
class Proposal:
    """A skill that could be kept, with the words that would keep it."""

    name: str
    when: tuple[str, ...]
    steps: tuple[str, ...]
    request: str

    @property
    def fingerprint(self) -> str:
        raw = "\x1f".join((self.request.strip().lower(), *self.steps))
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]

    def sentence(self) -> str:
        """One sentence, and the offer is the whole of it."""
        return (
            f'That worked - keep it as a skill called "{self.name}" so the same words do it again? '
            "Say yes, or ignore this."
        )


def _slug(text: str, limit: int = 40) -> str:
    words = [word for word in content_words(text) if word.isascii() and word.isalnum()]
    slug = "-".join(words)[:limit].strip("-")
    return slug if slug and NAME_RE.match(slug) else ""


def name_for(request: str, steps: Iterable[str], taken: Iterable[str] = ()) -> str:
    """A name a person could say, made unique against what is already there."""
    base = _slug(request) or _slug(" ".join(steps)) or "learned-task"
    if not NAME_RE.match(base):
        base = ("learned-" + hashlib.sha1(base.encode("utf-8")).hexdigest()[:6])[:48]
    used = set(taken)
    if base not in used:
        return base
    for suffix in range(2, 100):
        candidate = f"{base[:44]}-{suffix}"
        if candidate not in used:
            return candidate
    return f"{base[:38]}-{int(time.time()) % 10000}"


# -------------------------------------------------------------- what was offered
@dataclass
class Offers:
    """Every skill ever offered, so none is offered twice.

    One small JSON file in the person's data folder: the fingerprint of the request
    and steps, what came of it, and when. `pending` is the one that was offered and
    has not been answered - at most one, because a second offer replaces it rather
    than stacking behind it.
    """

    path: Path
    offers: dict[str, dict[str, Any]]

    @classmethod
    def load(cls, data_dir: str | Path) -> Offers:
        path = Path(data_dir).expanduser() / OFFERS_FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls(path=path, offers={})
        offers = data.get("offers") if isinstance(data, dict) else None
        return cls(path=path, offers=offers if isinstance(offers, dict) else {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "offers": self.offers}
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path)

    def status(self, fingerprint: str) -> str:
        entry = self.offers.get(fingerprint)
        return str(entry.get("status", "")) if isinstance(entry, dict) else ""

    def record(self, proposal: Proposal, status: str, *, now: float | None = None) -> None:
        self.offers[proposal.fingerprint] = {
            "status": status,
            "at": float(now if now is not None else time.time()),
            "request": proposal.request,
            "name": proposal.name,
            "steps": list(proposal.steps),
        }

    def pending(self) -> Proposal | None:
        """The one offer waiting for an answer, if there is one."""
        waiting = [
            (entry, key)
            for key, entry in self.offers.items()
            if isinstance(entry, dict) and entry.get("status") == "offered"
        ]
        if not waiting:
            return None
        entry, _ = max(waiting, key=lambda pair: float(pair[0].get("at", 0) or 0))
        steps = entry.get("steps")
        return Proposal(
            name=str(entry.get("name", "")),
            when=(str(entry.get("request", "")),),
            steps=tuple(str(step) for step in steps) if isinstance(steps, list) else (),
            request=str(entry.get("request", "")),
        )


# ------------------------------------------------------------------- the offer
def propose(
    request: str,
    lines: Iterable[str],
    *,
    data_dir: str | Path,
    skills: Iterable[Skill] | None = None,
) -> Proposal | None:
    """Offer this run as a skill, or None when it is not worth one.

    None covers four different things on purpose, because the caller's answer to all
    four is the same - say nothing: the run kept nothing that repeats, the job is
    already a skill, this exact run was offered before, or an existing skill already
    covers these words. The last one is `intelligence.covers`, the same gate that
    decides whether a skill's steps become the plan, so a new skill is never offered
    on words another skill already answers to.
    """
    steps = stable_steps(lines)
    if not worth_keeping(steps):
        return None
    existing = list(skills if skills is not None else _catalogue(data_dir))
    if any(_covers(skill, request) for skill in existing):
        return None
    if any(tuple(skill.steps) == tuple(steps) for skill in existing):
        return None
    proposal = Proposal(
        name=name_for(request, steps, [skill.name for skill in existing]),
        # His own words, with the commas taken out: the format splits `when` on them.
        when=(" ".join(request.replace(",", " ").split()),),
        steps=tuple(steps),
        request=" ".join(request.split()),
    )
    offers = Offers.load(data_dir)
    if offers.status(proposal.fingerprint):
        return None
    # Recorded before it is shown. A crash between the two loses an offer; the other
    # order offers the same task again every time, which is the accumulation to avoid.
    offers.record(proposal, "offered")
    offers.save()
    return proposal


def _document(proposal: Proposal) -> str:
    when = ", ".join(proposal.when)
    lines = ["---", f"name: {proposal.name}", f"when: {when}", "steps:"]
    lines += [f"  - {step}" for step in proposal.steps]
    lines += ["---", ""]
    lines.append(f'Learned from "{proposal.request}".')
    lines.append("These are the lines that ran, so they are the lines to run again.")
    return "\n".join(lines) + "\n"


def save(proposal: Proposal, data_dir: str | Path) -> Path:
    """Write the skill into the person's own folder, and read it back to prove it."""
    root = _user_root(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    target = root / proposal.name
    if target.exists():
        raise SkillError(f"{target} already exists")
    target.mkdir()
    document = target / "SKILL.md"
    document.write_text(_document(proposal), encoding="utf-8")
    load_skill(target)  # a folder that does not parse is not a skill
    return target


def accept(proposal: Proposal, *, data_dir: str | Path, now: float | None = None) -> str:
    """Keep it: write the skill, record the answer, and say what happened."""
    save(proposal, data_dir)
    offers = Offers.load(data_dir)
    offers.record(proposal, "accepted", now=now)
    offers.save()
    return f'Saved as a skill: {proposal.name}. Say it again and it runs.'


def decline(proposal: Proposal, *, data_dir: str | Path, now: float | None = None) -> str:
    """Not this one: recorded so it is never offered again."""
    offers = Offers.load(data_dir)
    offers.record(proposal, "declined", now=now)
    offers.save()
    return f'Dropped it - I will not offer "{proposal.name}" again.'


def answer(text: str) -> str:
    """`yes`, `no`, or empty for anything that is not an answer.

    Every word has to be a yes, a no or a filler. That is what keeps "ok open chrome"
    a new instruction: it carries a verb the grammar knows, and a question the
    assistant asked must never eat the next thing a person says.
    """
    from .engine.commands import VERBS

    words = [word for word in text.lower().replace(",", " ").split() if word]
    if not words or len(words) > 4:
        return ""
    if any(word in VERBS for word in words):
        return ""
    if not all(word in YES_WORDS or word in NO_WORDS or word in FILLER_WORDS for word in words):
        return ""
    yes = any(word in YES_WORDS for word in words)
    no = any(word in NO_WORDS for word in words)
    if yes and no:
        return ""
    return "yes" if yes else "no" if no else ""
