"""What Drishti says back when the sentence was talk and not a task.

Three outcomes leave the admission path now, not two: a task, a sentence saying the
instruction was not taken, and this - a conversation. A greeting, thinking aloud, or a
question about Drishti itself is answered here and creates no task, so the queue does
not fill with noise. Everything else falls through to the lanes that were already
there, unchanged.

The answer is built from what the session knows: what it is doing, and what was said
and answered before. Nothing here is a model turn. A sentence that says what is true
beats a model's guess about a screen it was not shown, and it works with no key, no
network and no model loaded. An open-ended reply ("tell me a joke") is deliberately not
answered here - it is listed as not built rather than faked.
"""

from __future__ import annotations

from typing import Any

# The one word of each reply that is in the person's own language. Single words, kept
# to the ones a speaker of that language would write the same way: a sentence that is
# nearly right in Telugu reads worse to a Telugu speaker than a clean English one.
_HELLO = {"en": "Hi.", "tenglish": "Hi mawa.", "te": "నమస్కారం.", "hi": "नमस्ते।"}
_WELCOME = {"en": "You're welcome.", "tenglish": "Welcome mawa.", "te": "సరే.", "hi": "ठीक है।"}

_NOTHING = "Nothing is running right now."
_WELCOME_WORDS = ("thanks", "thank you", "thankyou", "thx", "ధన్యవాదాలు", "धन्यवाद")


def _tail(running: str) -> str:
    """What is happening now, in one sentence, or what is not."""
    return f"I'm doing: {running}." if running else _NOTHING


def _last_turn(last: Any) -> str:
    """The previous exchange in one sentence, from the session's own record."""
    if not last:
        return ""
    said, answered = str(last[0]), str(last[1])
    return f'Last: you said "{said}". {answered}'.strip()


def reply(what: Any, text: str, *, language: str = "en", running: str = "", last: Any = None) -> str:
    """One sentence for a turn that is conversation rather than a task."""
    lowered = (text or "").lower()
    if what.kind == "greeting":
        if any(word in lowered for word in _WELCOME_WORDS):
            return _WELCOME.get(language, _WELCOME["en"])
        return f"{_HELLO.get(language, _HELLO['en'])} {_tail(running)}".strip()
    if what.kind == "aside":
        if str(getattr(what, "reason", "")).startswith("it is a refusal"):
            return "Okay, I will not do that."
        return f"Okay. {_tail(running)}".strip()
    # A question about Drishti rather than about the screen: answer it from what this
    # session knows, and never invent what it does not.
    if running:
        return _tail(running)
    return _last_turn(last) or _NOTHING
