"""What a task is about, and whether a programmatic route exists for it.

Drishti's value is where there is no API. A row added to a spreadsheet, a message
sent, an event put on a calendar: an API does that in seconds and does it exactly,
while a screen agent at one frame a second is slow and can miss. So the planner asks
this module before it starts clicking, and the screen is what happens when the answer
is no.

Two rules the table keeps:

* a topic is what the task is *about*, not the name of a program. "put this row in the
  sheet" is a spreadsheet task whether the window in front is a browser, Excel or
  nothing at all;
* a provider is named only when something in this build can serve the topic. The table
  is empty tonight on purpose: an empty table is the honest state of a capability that
  has a place and no implementation, and it makes the routing testable the moment one
  arrives.

Nothing here talks to a network or to a model. It is a table and two lookups, so the
decision is one place and a test can prove the screen is never reached for a topic a
provider serves.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# What a task says that names each topic. Matched on whole words, case-insensitively.
# Deliberately specific: "calendar" alone is a topic, but "click the calendar icon" is
# a screen task, and the verbs that act on the screen are checked before this table.
TOPIC_WORDS: dict[str, tuple[str, ...]] = {
    "google_sheets": ("google sheet", "google sheets", "gsheet", "spreadsheet", "spreadsheets"),
    "google_docs": ("google doc", "google docs", "gdoc", "gdocs", "google document"),
    "gmail": ("gmail", "email", "emails", "inbox"),
    "google_calendar": ("google calendar", "calendar", "meeting", "meetings", "appointment"),
    "google_drive": ("google drive", "drive file", "drive folder"),
    "github": ("github", "pull request", "pull requests", "repository", "repo"),
    "notion": ("notion",),
    "slack": ("slack", "slack channel"),
    "linear": ("linear", "linear issue"),
}

# The verbs that mean "do this on the screen". They win over any topic: "click the
# save button in google sheets" is a click, and routing it to an API would be a
# different action from the one the person asked for.
_SCREEN_VERBS = re.compile(
    r"^\s*(?:please\s+)?(?:click|double|right[- ]?click|type|press|drag|scroll|hover|"
    r"open|focus|select|switch|move)\b",
    re.IGNORECASE,
)

# topic -> the provider that serves it. Empty until a provider is wired into this
# build, which is what makes the screen the default and the API an override.
PROVIDERS: dict[str, str] = {}


@dataclass(frozen=True)
class Route:
    """A topic this build can serve directly, and what serves it."""

    topic: str
    provider: str

    @property
    def sentence(self) -> str:
        """What the person is told when the API route is the right one but not wired.

        One sentence, and it names the topic and the provider: "nothing happened and I
        am not sure why" is the failure this exists to avoid.
        """
        return (
            f"this is a {self.topic.replace('_', ' ')} task and {self.provider} serves it directly, "
            f"so nothing was clicked"
        )


def topics_in(text: str) -> list[str]:
    """Every topic the instruction is about, in the table's own order."""
    lowered = (text or "").lower()
    found: list[str] = []
    for topic, words in TOPIC_WORDS.items():
        for word in words:
            if re.search(r"\b%s\b" % re.escape(word), lowered):
                found.append(topic)
                break
    return found


def acts_on_the_screen(text: str) -> bool:
    """Whether the instruction's own verb is one that acts on the screen."""
    return _SCREEN_VERBS.match(text or "") is not None


def route_for(text: str) -> Route | None:
    """The programmatic route for this instruction, or None to use the screen.

    None is the ordinary answer: no provider serves this topic, or the instruction's
    own verb is a screen verb. A Route means an API can do the work and the screen
    must not be touched.
    """
    if acts_on_the_screen(text):
        return None
    for topic in topics_in(text):
        provider = PROVIDERS.get(topic)
        if provider:
            return Route(topic, provider)
    return None


def register(topic: str, provider: str) -> None:
    """Say that this build can serve a topic directly.

    Called when a provider is wired in, and by a test that needs a provider to exist
    before one does. A topic nobody listed is refused rather than added, so a typo
    cannot quietly become a route that never matches.
    """
    if topic not in TOPIC_WORDS:
        raise ValueError(f"{topic!r} is not a topic this build knows; pick one of {', '.join(TOPIC_WORDS)}")
    if not provider.strip():
        raise ValueError("a provider needs a name")
    PROVIDERS[topic] = provider.strip()


def unregister(topic: str) -> None:
    PROVIDERS.pop(topic, None)


def clear() -> None:
    """Forget every provider. For a test that must start from the build's own state."""
    PROVIDERS.clear()
