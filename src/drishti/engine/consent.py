"""A yes before the first frame: what is looked at, and where it goes.

The brain makes a picture of the screen before anything else in a run happens, and a
picture is the one thing a person cannot take back. So the first capture for a set of
recipients waits for a yes, and the question is the disclosure itself rather than a
shorter sentence about it: `disclosure.services` already answers what leaves this
machine, and a prompt that restated it would be a second list to drift from the first.

The yes is kept per recipient set - the digest of the services that receive a screen or
the microphone - so naming a different provider, or moving the planner to another
address, asks again, while a change that sends the same thing to the same places does
not. A file that cannot be read is not a yes; a file that cannot be written is a yes
that is asked again next time, which is worse than once and better than never.

Fixture runs do not ask. A scripted planner replays a fixed script and never reads the
screen, so there is nothing to consent to; `DRISHTI_CONSENT=yes` is the same answer for
a run that does look, and `DRISHTI_CONSENT=no` is the other direction, for a machine
that must not look whatever the file says.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from drishti import disclosure

# The variable that answers without a question, for a bench or a machine that must not
# ask: "yes" records the set, "no" refuses to look, anything else asks as usual.
ENV = "DRISHTI_CONSENT"

# How long a person has to read the list and answer. It is not the confirmation's
# minute: nothing is about to happen to their work, and a disclosure is read at the
# pace it is read at.
ANSWER_S = 600.0

# The roles that receive what a capture makes: the screen as a picture, the words said
# about it, and the microphone. `disclosure.ROLES` says what each one gets; this is the
# subset a first frame is about.
WATCHING = ("planner", "safety check", "duplex model", "pointer", "speech to text")

FILE = "consent.json"


def watching(config: Any) -> list[disclosure.Service]:
    """The services that would receive this run's screen or microphone."""
    return [service for service in disclosure.services(config) if service.role in WATCHING]


def key(config: Any) -> str:
    """A name for this set of recipients, stable across runs and short in a log."""
    pairs = sorted(f"{service.role}|{service.destination}" for service in watching(config))
    return hashlib.sha256("\n".join(pairs).encode("utf-8")).hexdigest()[:16]


def lines(config: Any) -> tuple[str, ...]:
    """The question, in the words the disclosure already uses."""
    return tuple(disclosure.text(config).splitlines())


def path(config: Any) -> Path:
    return Path(str(config.data_dir)) / FILE


def accepted(config: Any) -> bool:
    """Whether this recipient set was answered yes on this machine before."""
    try:
        held = json.loads(path(config).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(held, dict):
        return False
    answered = held.get("accepted")
    return isinstance(answered, dict) and key(config) in answered


def record(config: Any) -> None:
    """Keep the yes for this recipient set. Raises OSError when it cannot be written."""
    target = path(config)
    held: dict[str, Any] = {}
    if target.exists():
        try:
            found = json.loads(target.read_text(encoding="utf-8"))
            held = found if isinstance(found, dict) else {}
        except (OSError, ValueError):
            held = {}
    answered = held.get("accepted")
    sets = dict(answered) if isinstance(answered, dict) else {}
    sets[key(config)] = {
        "at": time.time(),
        "recipients": [f"{service.role} -> {service.destination}" for service in watching(config)],
    }
    held["accepted"] = sets
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(held, indent=1, sort_keys=True), encoding="utf-8")
    temporary.replace(target)


def forced() -> str:
    """`DRISHTI_CONSENT` as "yes", "no", or "" when the question should be asked."""
    value = os.environ.get(ENV, "").strip().lower()
    return value if value in ("yes", "no") else ""
