"""Inbox on autopilot: what needs an answer, and a draft - never a send.

The rule that shapes this module is a single one, and it is enforced in the types
rather than in a comment: **there is no send here**. `Draft` has no send method,
this module has no function that sends, and `refuse_to_send` exists so the refusal
is a real code path instead of a promise. A draft ends with the draft and the
question, and sending needs the user's explicit yes each time.

What it does do is the part that is boring and slow:

* `triage` decides which messages actually need an answer, and why. A newsletter,
  a receipt, an OTP and a no-reply notification do not need one, and treating them
  as work is how an inbox assistant becomes noise.
* `draft_reply` writes the skeleton of a reply in the user's own shape - greeting,
  the one thing being answered, a closing - with the part that needs judgement left
  as a visible gap for the model to fill, exactly like a skill's replay steps.
* `brief` is what he hears first: how many need an answer, which ones, and one line
  each, so the drafts are a decision he can make rather than a wall of text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Senders that never need a reply, whatever they say.
_NO_REPLY = re.compile(
    r"(no-?reply|do-?not-?reply|notifications?|newsletter|updates?|billing|receipts?|"
    r"mailer-daemon|postmaster|support@|info@|hello@|team@|alerts?|digest)",
    re.IGNORECASE,
)
# Phrases that mark a message as something to read, not answer.
_READ_ONLY = (
    "unsubscribe", "view in browser", "your order has shipped", "your receipt",
    "one-time password", "verification code", "otp is", "invoice attached",
    "you have been added", "password reset", "delivery confirmation",
)
# What a message that wants something looks like.
_ASKS = (
    "can you", "could you", "would you", "will you", "please", "kindly", "need you to",
    "let me know", "confirm", "confirming", "share", "send me", "send us", "review",
    "approve", "sign", "fill", "reply", "get back", "thoughts", "feedback", "available",
    "are you", "do you", "did you", "when can", "what time", "which", "how about",
    "chey", "cheyyi", "kavali", "pampinchu", "chestara", "chesthara",
    "karo", "kijiye", "bhejo", "batao",
)
_URGENT = (
    "today", "tonight", "tomorrow", "asap", "urgent", "immediately", "eod",
    "end of day", "by friday", "by monday", "this week", "deadline", "last date",
    "eeroju", "repu", "ivvala", "kal", "aaj", "kal tak",
)

# How the user opens and closes a message, from how he writes: short, direct, no
# ceremony. Kept as gaps so the model writes the middle in his words.
GREETING = {
    "en": "Hi {name},",
    "tenglish": "Hi {name},",
    "te": "నమస్కారం {name},",
    "hi": "नमस्ते {name},",
}
CLOSING = {
    "en": "Thanks,\n{me}",
    "tenglish": "Thanks,\n{me}",
    "te": "ధన్యవాదాలు,\n{me}",
    "hi": "धन्यवाद,\n{me}",
}


@dataclass(frozen=True)
class Message:
    """One message as the mail reader hands it over."""

    message_id: str
    sender: str
    subject: str
    body: str = ""
    received: str = ""
    thread_id: str = ""
    unread: bool = True

    @property
    def sender_name(self) -> str:
        """`Arijit Singh <a@b.com>` -> `Arijit`. A bare address gets its local part."""
        raw = self.sender.strip()
        match = re.match(r'"?([^"<]+?)"?\s*<', raw)
        if match:
            raw = match.group(1).strip()
        elif "@" in raw:
            raw = raw.split("@")[0]
        first = re.split(r"[\s._-]+", raw)[0]
        return first[:1].upper() + first[1:] if first else "there"


@dataclass(frozen=True)
class Triage:
    """Whether a message needs an answer, and the reason in one clause."""

    message: Message
    needs_reply: bool
    urgent: bool
    reason: str

    def line(self) -> str:
        mark = "reply" if self.needs_reply else "read"
        urgency = " (urgent)" if self.urgent else ""
        return f"[{mark}] {self.message.sender_name}: {self.message.subject}{urgency} - {self.reason}"


def _text(message: Message) -> str:
    return f"{message.subject}\n{message.body}".lower()


def triage_one(message: Message) -> Triage:
    """Does this need an answer? The default is no, because most mail does not."""
    body = _text(message)
    sender = message.sender.lower()

    if _NO_REPLY.search(sender) or _NO_REPLY.search(sender.split("@")[0]):
        return Triage(message, False, False, "it comes from a sender that does not take replies")
    for phrase in _READ_ONLY:
        if phrase in body:
            return Triage(message, False, False, f"it is a {phrase} message")
    if not message.body.strip() and not message.subject.strip():
        return Triage(message, False, False, "there is nothing in it to answer")

    asks = [phrase for phrase in _ASKS if phrase in body]
    urgent = any(word in body for word in _URGENT)
    if asks:
        return Triage(
            message,
            True,
            urgent,
            f"it asks something ({asks[0]!r})" + (", and it is time-bound" if urgent else ""),
        )
    if message.body.rstrip().endswith("?"):
        return Triage(message, True, urgent, "it ends with a question")
    if urgent:
        return Triage(message, False, True, "it is time-bound but asks nothing")
    return Triage(message, False, False, "it is information, not a request")


def triage(messages: list[Message]) -> list[Triage]:
    """Everything, ordered the way it should be handled: urgent answers first."""
    items = [triage_one(message) for message in messages]
    # False sorts before True, so "needs a reply" and "urgent" both come first.
    return sorted(
        items,
        key=lambda item: (not item.needs_reply, not item.urgent, item.message.received),
    )


@dataclass(frozen=True)
class Draft:
    """A reply that has been written and not sent. It cannot be sent from here."""

    to: str
    subject: str
    body: str
    in_reply_to: str = ""
    thread_id: str = ""
    language: str = "en"
    gaps: tuple[str, ...] = field(default_factory=tuple)

    def render(self) -> str:
        """What the user sees: the draft, the gaps, and the question. Never a send."""
        lines = [
            f"To: {self.to}",
            f"Subject: {self.subject}",
            "",
            self.body,
        ]
        if self.gaps:
            lines += ["", "Still to fill in: " + "; ".join(self.gaps)]
        lines += ["", "Not sent. Say yes and I will send this one, or tell me what to change."]
        return "\n".join(lines)


class SendRefused(RuntimeError):
    """Raised by anything that tries to send from this module."""


def refuse_to_send(*_args: object, **_kwargs: object) -> None:
    """The only 'send' in this file, and it always refuses.

    Sending needs the user's explicit yes for that one message, every time. The
    agent that holds the mail tools is the one that sends after that yes; this
    module's job stops at the draft.
    """
    raise SendRefused("inbox drafting never sends; sending needs the user's explicit yes")


def draft_reply(
    message: Message,
    *,
    me: str = "",
    language: str = "en",
    answer: str = "",
    gaps: tuple[str, ...] = (),
) -> Draft:
    """The skeleton of a reply, in the user's shape, with the judgement left visible.

    `answer` is what the model decided to say; without it the middle is a named
    gap rather than invented words. The draft carries `gaps` so the user can see
    what is still missing before anything is sent.
    """
    name = message.sender_name
    subject = message.subject if message.subject.lower().startswith("re:") else f"Re: {message.subject}"
    greeting = GREETING.get(language, GREETING["en"]).format(name=name)
    closing = CLOSING.get(language, CLOSING["en"]).format(me=me or "Samrudh")
    body = answer.strip() or "[what to say in reply]"
    missing: list[str] = [] if answer.strip() else ["the reply itself"]
    missing.extend(gap for gap in gaps if gap not in missing)
    return Draft(
        to=message.sender,
        subject=subject,
        body=f"{greeting}\n\n{body}\n\n{closing}",
        in_reply_to=message.message_id,
        thread_id=message.thread_id,
        language=language,
        gaps=tuple(missing),
    )


def brief(items: list[Triage], *, limit: int = 5) -> str:
    """The first thing he hears: how much needs him, and the shortest useful list."""
    needs = [item for item in items if item.needs_reply]
    urgent = [item for item in needs if item.urgent]
    if not items:
        return "Nothing new in the inbox."
    if not needs:
        return f"{len(items)} new, none of them need an answer."
    head = f"{len(needs)} of {len(items)} need an answer"
    if urgent:
        head += f", {len(urgent)} of them time-bound"
    lines = [head + "."]
    for item in needs[:limit]:
        lines.append(f"- {item.message.sender_name}: {item.message.subject}")
    if len(needs) > limit:
        lines.append(f"and {len(needs) - limit} more.")
    lines.append("I have drafts for these. Nothing is sent until you say so.")
    return "\n".join(lines)
