"""What an action can cost, and what has to happen before it runs.

Before this module the gate had one question with one answer: ask, or do not. That is
enough to stop a delete and not enough to say what kind of thing is about to happen,
so a person could not give one app more rope than another and could not say "never
touch this app" without also losing the reading.

Every line is put in one of three tiers, from the line itself and never from a
model's opinion of it:

* **local** - it moves the pointer, focuses, scrolls, shows, reads, draws on the
  overlay, types one plain line into an ordinary named field, or presses an ordinary
  named control. Reversible by the person in front of the screen, and it reaches
  nothing outside this machine.
* **changing** - it changes something and we cannot say the change is undoable: a
  click at pixels, an unnamed control, typing into a field we cannot name, opening an
  app or a link.
* **irreversible** - it spends, sends, deletes, or reaches another person. Also
  anything this module does not recognise, because an unknown line is not evidence
  that it is harmless.

The tier then meets the app's permission level (`appperms`):

| tier | read only | confirm (the default) | free |
|---|---|---|---|
| local | allow | allow | allow |
| changing | refuse | allow, with the gate's own questions standing | allow, and those questions are skipped |
| irreversible | refuse | ask | ask |

Three cells are the point of the table. `irreversible` is never allowed, at any level:
"act freely" is permission for ordinary work, and it is not permission to spend money
or send a message in someone's name. `read only` is not a weaker confirmation - it
refuses, before the line reaches the client, so an app set that way cannot be acted in
by any route. And `free` skips only the gate's two soft questions, not its name floor,
its provenance rule or its commitment classes.

Why `changing` is allowed at `confirm` rather than asked: this engine already asks its
own questions for acting lines, and the ones it asks are measured ones - a risk score
above the threshold, a target whose own name says send or pay, a Return in a composing
field. Adding a blanket question on top would make every ordinary task noisy and would
contradict what this product says it does ("zero prompts for an ordinary task"). So the
level decides *whose* questions are asked: at `confirm` the engine's, at `free` none of
the soft ones, at `read only` none at all because the line is refused.

What a person reads when the answer is not "allow" is the tier and the app, in their
words: "Chrome is set to read only, so this was not done", "this sends a message, so I
am asking first".
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence

from drishti.decide.local import BACKS_OUT, risky

from . import committing, gate_rules as rules
from .commands import (
    GUIDE_VERBS,
    MUTATING,
    Command,
    command_element,
    element_describe,
    element_dialog,
    element_names,
)

LOCAL = "local"
CHANGING = "changing"
IRREVERSIBLE = "irreversible"
TIERS = (LOCAL, CHANGING, IRREVERSIBLE)

# The sentences a person reads. They name what the action does, not which rule matched:
# "tier 3" tells them nothing they can act on.
_TIER_REASON = {
    LOCAL: "it only moves, shows or types into a field, and can be undone here",
    CHANGING: "it changes something on this computer",
    IRREVERSIBLE: "it spends, sends, deletes or reaches another person, and may not come back",
}

# What a read-only app still lets through: showing, reading, moving the view. These are
# the guide verbs (the engine's own word for "shows and does not act") plus the pointer
# and the clipboard read, so a read-only app can still be looked at and described.
READ_ONLY_VERBS = frozenset(GUIDE_VERBS) | {"move", "scroll", "copy", "point_at", "el_point"}

# Verbs that cannot change anything even in an app that may be acted in. Kept apart from
# READ_ONLY_VERBS so the two questions stay separate: "may this app be acted in at all"
# and "does this line act".
NON_ACTING = frozenset(GUIDE_VERBS) | {"move", "scroll", "copy"}


def _element(cmd: Command, targets: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    element = command_element(cmd)
    if element is not None:
        return element
    return dict(targets[0]) if len(targets) == 1 else None


def _ordinary_field(element: dict[str, Any] | None) -> bool:
    """An ordinary named text field, by the same rule the fast path uses.

    Imported here rather than copied: a second definition of "ordinary" would drift
    from the first, and the two would disagree about the same field.
    """
    if element is None:
        return False
    from .safety import SafetyGate

    return SafetyGate.fast_field(element)


def _backs_out(element: dict[str, Any] | None) -> bool:
    """A control that backs out of what is around it: Cancel, No, Close, Discard."""
    if element is None:
        return False
    return any(BACKS_OUT.match(name.strip().lower()) for name in element_names(element))


def _ordinary_control(element: dict[str, Any] | None) -> bool:
    """A named control in no dialog whose name says nothing risky: a button or a tab."""
    if element is None or element_dialog(element):
        return False
    names = [name for name in element_names(element) if name.strip()]
    return bool(names) and not any(risky(name) for name in names)


def _combos(cmd: Command, held: Iterable[str]) -> set[str]:
    """The keys this line puts down together, named the way the gate names them."""
    if cmd.verb == "press":
        keys = set(cmd.args.get("keys") or ())
    elif cmd.verb == "hold" and cmd.args.get("key") != "mouse":
        keys = {cmd.args["key"]}
    else:
        return set()
    return {str(key).removeprefix("right") for key in keys | set(held)}


def _combo_tier(cmd: Command, held: Iterable[str], platform: str | None) -> str:
    """The tier a key combination carries, from the gate's own combination tables."""
    keys = _combos(cmd, held)
    if not keys:
        return ""
    not_mac = (platform or "") != "macos"
    confirm = rules.CONFIRM_COMBOS + (rules.WINDOWS_CONFIRM_COMBOS if not_mac else [])
    sends = rules.WINDOWS_SEND_COMBOS if not_mac else rules.SEND_COMBOS
    if any(set(combo) <= keys for combo in confirm):
        return IRREVERSIBLE
    if any(set(combo) <= keys for combo in sends):
        return IRREVERSIBLE
    return ""


def commitment_of(
    cmd: Command,
    *,
    targets: Sequence[dict[str, Any]] = (),
    under: str = "",
    held: Iterable[str] = (),
    field: str = "",
) -> committing.Commitment | None:
    """The commitment this line makes, if it makes one.

    Exposed so a caller can ask the gate's own ask-once question about it: a question
    that was already put and answered in this task is not put again.
    """
    return committing.commitment(cmd, keys=_combos(cmd, held), targets=targets, under=under, field=field)


_ORDER = {"local": 0, "changing": 1, "irreversible": 2}


def stricter(one: str, other: str | None) -> str:
    """The stricter of two tiers: a substitution may raise the bar, never lower it."""
    if other not in _ORDER:
        return one
    return one if _ORDER[one] >= _ORDER[other] else other


def of(
    cmd: Command,
    *,
    targets: Sequence[dict[str, Any]] = (),
    under: str = "",
    held: Iterable[str] = (),
    platform: str | None = None,
    field: str = "",
) -> tuple[str, str]:
    """The tier of this line, raised to its floor when the line stands in for another.

    A line that runs in place of a different line cannot be judged more leniently than the
    line it replaced: a pixel click carried out as a press on the named control under the
    point is still the pixel click an app set to read-only was meant to refuse.
    """
    tier, why = _of(cmd, targets=targets, under=under, held=held, platform=platform, field=field)
    floor = getattr(cmd, "tier_floor", None)
    if floor in _ORDER and _ORDER[tier] < _ORDER[floor]:
        return floor, f"{why}; the line it stands in for was judged {floor}"
    return tier, why


def _of(
    cmd: Command,
    *,
    targets: Sequence[dict[str, Any]] = (),
    under: str = "",
    held: Iterable[str] = (),
    platform: str | None = None,
    field: str = "",
) -> tuple[str, str]:
    """The tier of this line and why, in words a person can read.

    Deterministic, and it fails closed: a verb, a target or a combination this module
    does not recognise is irreversible rather than local, so a new verb asks instead of
    quietly going ahead.
    """
    verb = cmd.verb
    element = _element(cmd, targets)

    # 1. Showing and reading: nothing here can change the app.
    if verb in NON_ACTING:
        return LOCAL, _TIER_REASON[LOCAL]

    # 2. A commitment, by the engine's own classes: send, destroy, money, a Return in a
    #    composing field. This is the same list the gate asks from, so the two cannot
    #    disagree about what a "Send" button is.
    found = commitment_of(cmd, targets=targets, under=under, held=held, field=field)
    if found is not None:
        return IRREVERSIBLE, found.reason

    # 3. A shortcut that deletes or sends.
    if _combo_tier(cmd, held, platform):
        return IRREVERSIBLE, "that shortcut deletes or sends something"

    # 4. A target whose own name says send, pay, delete or credentials.
    if under and risky(under):
        return IRREVERSIBLE, f"the app describes what is under the pointer as {under.strip()[:80]!r}"
    if element is not None:
        dialog = element_dialog(element)
        if any(risky(name) for name in element_names(element)):
            return IRREVERSIBLE, f"the target is {element_describe(element)}"
        backs_out = any(BACKS_OUT.match(name.strip().lower()) for name in element_names(element))
        if dialog and risky(dialog) and not backs_out:
            # Cancel under "Delete?" is the safe answer, not the delete: the gate's own
            # floor skips a control that backs out, and so does this.
            return IRREVERSIBLE, f"the target is {element_describe(element)} in a dialog that asks something risky"

    # 5. Text that presses Return partway through, which sends in whatever has focus.
    if verb in ("type", "el_type"):
        text = str(cmd.args.get("text") or "")
        if "\n" in text or "\r" in text:
            return IRREVERSIBLE, "the text has a line break in it, which presses Return partway through"

    # 6. Ordinary work, named: the case the person asked for and can undo.
    if verb == "el_focus":
        return LOCAL, _TIER_REASON[LOCAL]
    if verb in ("press", "hold", "release"):
        # `release` belongs beside `hold`: letting go of a key is the other half of
        # holding it, and it was missing from every list here, so it fell through to
        # "unknown is not harmless" and a `release shift` was refused as a line that
        # spends or deletes. It cannot: the act it could commit was the hold.
        keys = _combos(cmd, held)
        not_mac = (platform or "") != "macos"
        safe = rules.WINDOWS_SAFE_COMBOS if not_mac else rules.SAFE_COMBOS
        if keys and (keys <= rules.SAFE_KEYS or keys in safe):
            # The gate's own list of keys that cannot send, delete or buy.
            return LOCAL, _TIER_REASON[LOCAL]
    if verb in ("type", "el_type") and _ordinary_field(element):
        return LOCAL, _TIER_REASON[LOCAL]
    backs_out = element is not None and _backs_out(element) and not any(
        risky(name) for name in element_names(element)
    )
    if verb == "el_press" and (_ordinary_control(element) or backs_out):
        return LOCAL, _TIER_REASON[LOCAL]

    # 7. Acting, but on something we cannot name: a pixel click, an unnamed control, a
    #    field with no name, an app being opened.
    if verb in MUTATING or verb in rules.CHECK_VERBS or verb == "release":
        return CHANGING, _TIER_REASON[CHANGING]

    # 8. Anything else is unknown, and unknown is not harmless.
    return IRREVERSIBLE, _TIER_REASON[IRREVERSIBLE]


# ------------------------------------------------------------------ the decision
ALLOW, CONFIRM, DENY = "allow", "confirm", "deny"


def before(tier: str, level: str, verb: str = "") -> str:
    """What this app's level says about a line of this tier.

    `ALLOW` here means the level itself puts no question in the way; it does not silence
    the gate. The gate's own rules - the name floor, provenance, the risk score - still
    answer for the line, and at `free` a person's choice skips those questions for
    ordinary work and nothing else (see `safety.SafetyGate.ordered_verdict`).
    """
    if level == "read_only":
        # Read only is about the app, not about the tier: a line that types or presses
        # is acting even when the target is an ordinary named field, so the verb decides.
        return ALLOW if (verb and not acts(verb)) else DENY
    if tier == IRREVERSIBLE:
        # Never allowed, whatever the level: this is the cell the whole table exists for.
        return CONFIRM
    return ALLOW


def acts(verb: str) -> bool:
    """Whether this verb acts at all, for a read-only app's refusal."""
    return verb not in READ_ONLY_VERBS


def denial(tier: str, app: str, why: str) -> str:
    """The sentence for a line this app's level refuses outright."""
    name = (app or "").strip() or "this app"
    if tier == IRREVERSIBLE:
        return f"{name} is set to read only, so I did not do this: {why}"
    return f"{name} is set to read only, so I did not act in it: {why}"


def question(tier: str, why: str, app: str = "") -> str:
    """The sentence for a line that asks before it runs."""
    name = (app or "").strip()
    where = f" in {name}" if name else ""
    return f"{why}{where}, so I am asking first"


def unnamed_question(why: str, app: str = "") -> str:
    """The sentence for an irreversible line whose control has no name of its own.

    The missing name is in the sentence because it is the reason for the question: a
    person asked to approve something that may not come back has to be able to see that
    the thing about to be acted on could not be named, not only that something is about
    to happen. `button in "Settings"` does not say which button, so a name that belongs
    to an ancestor is not a name here.
    """
    name = (app or "").strip()
    where = f" in {name}" if name else ""
    return f"{why}{where}, and the control it acts on had no name of its own, so I am asking first"
