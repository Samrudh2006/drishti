"""The safety gate: allow, ask, or refuse, before a line runs.

Every command the model writes passes through here before the client sees it. The
order is deliberate, because each step can only make the answer stricter:

1. Hard deny. Shell text that would run a downloaded script, or type a command into
   a terminal, is refused outright. No score, no confirmation, no user override.
2. Always-ask rules. The key combinations that delete files, the ones that send a
   message, and typed text with a line break in it (which presses Return mid-text in
   whatever app has focus).
3. The decider's risk score, for the verbs that can change something.
4. The floor: a target whose own name says send, submit, delete, pay or credentials
   asks even when the score is low, because the same press has scored 0.93, 0.70 and
   0.36 on different calls, and at 0.36 a report was deleted without asking.

A low score never overrides 1, 2 or 4, and a broken decider - no answer, a score that
is NaN or out of range - asks rather than reading as "no risk".

The fast path exists because asking a model whether it is risky to type one line into
a field called "Search" is waste: it allows `press #N` on, and one plain line into, an
ordinary named text field of the element table, and nothing else. It fails closed: a
name with a digit, one letter, no name, a script the lists do not cover, or any risk
word takes the normal path.

In a live run, disabling confirmations can skip only a scored low/medium prompt
for a named ordinary text field, and only after it is journalled.
"""

from __future__ import annotations

import asyncio
import math
import pathlib
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Iterable, Sequence

from drishti.decide import base as q
from drishti.decide.base import Answer, Decider, MalformedDecision
from drishti.decide.local import BACKS_OUT, LocalDecider, normalize, readings, risky
from drishti.platforms import resolve_platform
from drishti import disclosure

from . import appperms, committing, gate_rules as rules, gatepass, personlock, pii, tiers, windows_shell
from .commands import (
    MUTATING,
    Command,
    command_element,
    describe_command,
    element_describe,
    element_dialog,
    element_name,
    element_names,
    quote,
)
from .protected import command_refusal
from .provenance import Source
from .keys import ALIASES
from .keys import MODIFIERS  # noqa: F401  - re-exported: callers import it from here
from .types import Frame

FOCUS_KEYS = rules.FOCUS_KEYS
SAFE_KEYS = rules.SAFE_KEYS
LINE_BREAKS = rules.LINE_BREAKS
CHORD_MODIFIERS = rules.CHORD_MODIFIERS
MODIFIER_KEYS = rules.MODIFIER_KEYS
TEXT_VERBS = rules.TEXT_VERBS
CHECK_VERBS = rules.CHECK_VERBS
AX_FOCUS_FAILED = rules.AX_FOCUS_FAILED
SENSITIVE_FIELD = rules.SENSITIVE_FIELD
DENY_TEXT = rules.DENY_TEXT
WINDOWS_DENY_TEXT = rules.WINDOWS_DENY_TEXT


# ---------------------------------------------------------------- the words
def normalize_for_deny(text: str) -> str:
    """Undo shell obfuscation for the deny check only. The typed text is untouched.

    `ba''sh`, `b"a"sh`, `s\\udo` and `curl${IFS}x` all run what they look like they
    are hiding, and a deny rule that only reads the literal text misses every one.
    """
    out = re.sub(r"\$\{IFS\}|\$IFS", " ", text)
    out = re.sub(r"\\\r?\n", " ", out)  # a backslash continues the line
    out = re.sub(r"\$'([\w./-]*)'", r"\1", out)
    out = re.sub(r"""(['"])([\w./-]*)\1""", r"\2", out)
    return re.sub(r"\\(?=[A-Za-z0-9])", "", out)


def is_focus_key(cmd: Command) -> bool:
    """`press` or `hold` of Space or Return: it presses whatever has focus."""
    if cmd.verb == "press":
        return bool(set(cmd.args["keys"]) & FOCUS_KEYS)
    return cmd.verb == "hold" and cmd.args.get("key") in FOCUS_KEYS


def has_line_break(text: str) -> bool:
    return any(char in LINE_BREAKS for char in text)


# The types that run when they are opened. Applied to the target an `open` line resolves
# to, never to the word that was typed: `open setup` and `open setup.exe` are the same act
# and have to get the same answer, which is the lesson the delete spellings and the
# clipboard chord taught twice today.
EXECUTABLE_TYPES = frozenset(
    {
        ".exe",
        ".msi",
        ".msix",
        ".appinstaller",
        ".pkg",
        ".dmg",
        ".bat",
        ".cmd",
        ".ps1",
        ".vbs",
        ".js",
        ".jar",
        ".scr",
        ".com",
        ".pif",
        ".hta",
        ".reg",
        # A shortcut is a pointer to something else, and resolving one more step is not
        # something this gate can see, so it is treated as the thing it might point at.
        ".lnk",
        ".sh",
        ".command",
    }
)


def runs_when_opened(resolved: str) -> bool:
    """Whether opening this path runs a program rather than showing a document."""
    return pathlib.Path(resolved).suffix.lower() in EXECUTABLE_TYPES


# The verbs that press a point on the screen rather than a named control: a click, and a
# double click. With nothing reported about what is at that point, the gate is pressing
# something it cannot see.
BLIND_POINTER_VERBS = frozenset({"click", "double"})


def presses_focus(cmd: Command) -> bool:
    """Anything that ends up pressing whatever has focus: the key itself, or a typed
    space or line break, which a focused button takes as a click."""
    if is_focus_key(cmd):
        return True
    return cmd.verb in TEXT_VERBS and (" " in cmd.args["text"] or has_line_break(cmd.args["text"]))


def leaves_field_at(text: str) -> int:
    """Where typed text can first move focus out of the field, or -1.

    Tab, Escape and every other control character move focus; a line break is
    checked apart because it presses the focused element instead.
    """
    for index, char in enumerate(text):
        if char not in LINE_BREAKS and unicodedata.category(char) == "Cc":
            return index
    return -1


def _tab_then_press(text: str) -> bool:
    """Tab, then something that presses whatever took the focus."""
    index = leaves_field_at(text)
    return index >= 0 and (" " in text[index:] or has_line_break(text[index:]))


def _unside(key: str) -> str:
    """rightcmd -> cmd: a right-hand modifier is still that modifier."""
    key = ALIASES.get(key, key)
    return key.removeprefix("right") if key.startswith("right") and key != "right" else key


def typed_key(char: str) -> str:
    """The key a typed character goes down as, for chords under held keys."""
    if char in LINE_BREAKS:
        return "return"
    return {" ": "space", "\t": "tab"}.get(char, char.lower())


def fast_name_ok(text: str) -> bool:
    """True only for a field name the fast path understands and that names nothing
    sensitive. Fails closed on digits, fewer than two letters, a script the lists do
    not cover, Latin mixed with Cyrillic, and any risk word."""
    name = normalize(text)
    letters = [char for char in name if char.isalpha()]
    if len(letters) < 2 or any(unicodedata.category(char) == "Nd" for char in name):
        return False
    scripts = set()
    for char in letters:
        script = next((s for s in rules.KNOWN_SCRIPTS if unicodedata.name(char, "").startswith(s)), None)
        if script is None:
            return False
        scripts.add(script)
    if "LATIN" in scripts and "CYRILLIC" in scripts:
        return False
    if risky(text):
        return False
    return not any(SENSITIVE_FIELD.search(reading) for reading in readings(text))


def plain_line(text: str) -> bool:
    """One line of plain text: no line break, no control and no format character."""
    return not has_line_break(text) and not any(unicodedata.category(char) in ("Cc", "Cf") for char in text)


# ---------------------------------------------------------------- the verdict
# The kinds of reason a caller may need to act on. They are codes, not sentences: a
# sentence is for a person to read, and reading one to decide what to do is how a
# wording fix turns into a behaviour change.
FOCUS, TARGET = "focus", "target"
SOFT_CONFIRM = "soft_confirm"
# An irreversible line on a control with no name of its own. Its own code, because the
# question is asked either way - the gate already asks about an irreversible line - and
# what this rule decides is the words the person reads, which have to say that the control
# could not be named.
UNNAMED_FLOOR = "unnamed_floor"
PROVENANCE_CONFIRM = "provenance_confirm"
AUDIT_REQUIRED = "audit_required"
AUDIT_REASON = "I could not save an audit record, so I need your confirmation for this action."
HIGH_RISK = 0.6
AUTO_APPROVAL = "auto_approval"
SHELL_CONFIRM = "shell_confirm"
# A line that types personal data into a page. The text is not the model's to give
# away any more than the words it sends to the model are: an email address, a
# one-time code, a password or an API key typed into whatever field the page put
# under the cursor leaves this machine and cannot be taken back.
PII_CONFIRM = "pii_confirm"

# The two verbs that act on the machine with nothing on the screen to check afterwards:
# a shell command and a file write. They are asked about every time, and not because of
# the words in them - see `rule_check`.
SHELL_VERBS = frozenset({"run", "write"})


def _clip(text: str, limit: int = 160) -> str:
    """A long command or path, shortened for the question.

    The start is what identifies a line, and the whole of a long one is not something a
    person reads in a pill: the count of characters left out is the honest part.
    """
    return text if len(text) <= limit else f"{text[:limit].rstrip()}... ({len(text) - limit} more characters)"


PREFERENCE_REASON = "confirmation skipped by the local confirmations-off preference"
FREE_REASON = "this app is set to act freely, so it went ahead"


@dataclass
class Verdict:
    action: str  # allow | confirm | deny
    reason: str = ""
    risk: float | None = None
    decision_ms: float | None = None
    backend: str = ""
    fast: bool = False
    # Which structured kind of reason this is (FOCUS, TARGET, or ""), so callers branch
    # on the code and the sentence stays free to be rewritten. Last on purpose: the
    # positional calls above predate it and must keep meaning what they meant.
    code: str = ""
    confirmation_unavailable: str = ""
    # Which risk tier the line was put in (`engine/tiers.py`), or "" when the tier
    # layer did not answer for it. It rides on the verdict because one decision is made
    # from it later: a confirmation for an irreversible line is not one a preference may
    # skip.
    tier: str = ""


def restrict_approved_command(cmd: Command, verdict: Verdict) -> None:
    """Preserve the action that the gate approved when it crosses the wire."""
    if verdict.fast:
        cmd.args["ax_only"] = True
    if verdict.code == AUTO_APPROVAL:
        # Older peers may ignore ax_only. Even those peers get Focus, not Press:
        # a Press can invoke a control rather than simply moving keyboard focus.
        cmd.verb = "el_focus"
        cmd.raw = f"focus #{cmd.args['el']}"


def target_of(verdict: Verdict) -> str:
    """What a confirm line lands on, read from the code, never from the sentence."""
    if verdict.code == TARGET:
        return verdict.reason.removeprefix("target is ")
    if verdict.code == FOCUS:
        return verdict.reason
    return ""


def normalized_score(answer: Answer, levels: int) -> float | None:
    """The answer's score on 0..1, or None when it is unusable.

    Never clamped: a decider that answers -1 or 7 is broken, and reading it as "no
    risk" (or "full risk") is how a broken decider becomes a quiet permission.
    """
    if answer.score is None or isinstance(answer.score, (bool, str, bytes)):
        return None
    try:
        score = float(answer.score)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(score):
        return None
    top = levels - 1 if levels > 1 else 1
    if not 0.0 <= score <= top:
        return None
    return score / top


def risk_answer(answers: Any, name: str) -> Answer | None:
    """The answer to the question named `name`; a decider may answer in any order."""
    for answer in answers or ():
        if getattr(answer, "name", None) == name:
            found: Answer = answer
            return found
    return None


# ------------------------------------------------------------------ the gate
class SafetyGate:
    def __init__(
        self,
        decider: Decider | None = None,
        *,
        threshold: float = 0.6,
        timeout_s: float = 2.5,
        mode: str = "mutating",
        levels: int = 5,
        confirm: Callable[[Command, Verdict], Awaitable[bool]] | None = None,
        live: bool = False,
        confirmations: bool = True,
        platform: str | None = None,
        fast_path: bool = True,
        permissions: Any = None,
        tier_layer: bool = True,
    ) -> None:
        self.fast_path = fast_path
        self.platform = resolve_platform(platform)  # None: the brain's own OS
        self.decider = decider
        self.fallback = LocalDecider()
        self.threshold = threshold
        self.timeout_s = timeout_s
        self.mode = mode
        self.levels = levels
        self.confirm = confirm
        self.live = live
        self.confirmations = confirmations
        self.scripted_no_confirm = False
        # Where a word typed here goes when a model answers, as a person reads it:
        # "api.openai.com", or "this machine". Empty means nobody said, and the question
        # for reading the clipboard then names no destination rather than guessing one.
        self.clipboard_destination = ""
        # What an `open` line would actually open, when the caller can see the machine
        # that will open it. None means nobody can say, and an `open` then asks: "I cannot
        # tell what this is" and "this could run" get the same answer, because the
        # difference between them is not something this gate can see.
        self.open_resolver: Callable[[str], Awaitable[str | None]] | None = None
        self.audit_preference: Callable[[str], None] | None = None
        self.held: set[str] = set()
        not_mac = self.platform != "macos"
        self.confirm_combos = rules.CONFIRM_COMBOS + rules.WINDOWS_CONFIRM_COMBOS if not_mac else rules.CONFIRM_COMBOS
        self.send_combos = rules.WINDOWS_SEND_COMBOS if not_mac else rules.SEND_COMBOS
        self.close_combos = rules.CLOSE_COMBOS
        self.safe_combos = rules.WINDOWS_SAFE_COMBOS if not_mac else rules.SAFE_COMBOS
        # The field the last line typed into, when it typed into whatever had focus.
        # A Return straight after that is committing text we just put there, not a
        # blind press on an unknown target, so the unknown-focus floor does not apply.
        #
        # This is evidence from the plan's own order, not from the screen: if the field
        # lost focus between the two lines by something outside the plan, the gate
        # cannot know. The stronger evidence is the client's focus report, which today
        # only the vendored loop can hand to assess(); when that loop is ours, thread
        # it in and this memory becomes a fallback instead of the answer.
        self.typed_into_focus = False
        # Where the gate learns the run's own mode. The session that owns this gate
        # sets it to its own mode; a dry run's lines are planned and never posted, so
        # nothing moves the focus, and the engine's dry-run prompt already tells the
        # model to assume confirmed commands worked. The gate honours the same
        # assumption instead of contradicting it.
        #
        # It is a source of the mode, not a flag that says "assume focus": a flag can
        # be set wrongly by one caller and a real session then inherits a dry-run
        # assumption, which is how a gate quietly stops being a gate.
        self.session_mode: Callable[[], str] | None = None
        self.desktop_app: Callable[[], str] = lambda: ""
        # Whether a committing target asks for its own confirmation. On: the measured
        # cost is zero prompts for an ordinary task, one for a task that sends, and one
        # for a form. A safety feature that ships off protects nobody, and the reason
        # this one was parked was noise that the counts show is not there.
        self.strict_action_provenance = True
        # The field the last line typed into, by the name the app gives it. A Return
        # straight after typing is a committing keystroke in *this* field, which is
        # what makes "ask once per field" possible.
        self.typed_field = ""
        # Which task these lines belong to. The ask-once rule is per task, so the
        # question is asked again in the next task: state that outlived its task would
        # be a promise nobody made.
        self.task_epoch = 0
        self._asked_commits: set[tuple[int, str, str]] = set()
        # Which nameless controls this task has already put the unnamed-control
        # question about. A control with no name of its own still has an app, a role
        # and a place, and that is what a person answers about when they say yes; a
        # nameless toolbar that asks on every press teaches clicking through the one
        # question that matters.
        self._asked_unnamed: set[tuple[int, str, str, str, str]] = set()
        # The per-app permission levels (`engine/appperms.py`), or None for every app at
        # the default. The tier layer is what reads them, and it is on by default: a
        # safety feature that ships off protects nobody.
        self.permissions = permissions
        self.tier_layer = tier_layer
        # The lock a person's answer opens (`engine/personlock.py`). The gate asks;
        # this is what makes the answer an authority that a plan cannot forge. One
        # lock per gate, cleared with the task, so a yes never outlives the task it
        # was given in.
        self.person = personlock.PersonLock()
        # The passes this gate has issued and no sink has spent yet
        # (`engine/gatepass.py`). A decision about a state-changing line leaves one on
        # the command, and the executor refuses any such line that arrives without one:
        # the ask stays where the person answers it, and the boundary checks that it
        # happened rather than trusting whoever called it.
        self.passes = gatepass.Passes()
        # What kind of answer the last question got, set by whoever received it
        # (`confirmwire` says attested, remote or nothing; the terminal hook says
        # terminal). Read once per question and reset, so a stale value can never be
        # the reason a later line was allowed.
        self.confirm_how = personlock.TERMINAL
        self.confirm_id = ""

    # -- what an action can cost ---------------------------------------------
    def tier_of(
        self,
        cmd: Command,
        targets: Sequence[dict[str, Any]] = (),
        under: str = "",
        held: Iterable[str] = (),
    ) -> tuple[str, str]:
        """This line's tier and why, from the line itself."""
        return tiers.of(
            cmd,
            targets=targets,
            under=under,
            held=self.held_keys(held),
            platform=self.platform,
            field=self.typed_field,
        )

    def app_level(self, app: str = "") -> str:
        """The permission level of the app this line lands in, or the default.

        The app is the session's target app or the frontmost one, which is what the
        gate already asks for when it describes where a line goes. No app named is not
        "every app is free": it is the default level.
        """
        name = app or (self.desktop_app() if self.desktop_app is not None else "")
        return self.permissions.level(name) if self.permissions is not None else appperms.DEFAULT

    def tier_verdict(
        self,
        cmd: Command,
        targets: Sequence[dict[str, Any]] = (),
        under: str = "",
        held: Iterable[str] = (),
        app: str = "",
    ) -> Verdict | None:
        """What the tier and this app's level say, or None when they add nothing.

        This can only make the answer stricter: it returns a refusal where the level
        forbids the action, and a question where the tier asks for one. It never turns a
        refusal into an allow, and it never overrides a question the gate already had.
        """
        if not self.tier_layer:
            return None
        tier, why = self.tier_of(cmd, targets, under, held)
        level = self.app_level(app)
        answer = tiers.before(tier, level, cmd.verb)
        elements = self._elements(cmd, targets)
        # The unnamed-control floor: an action that may not come back, on a control with
        # no name of its own. It is not a question about every unnamed control - a
        # reversible action on one gets no ask, because a person can see what happened
        # and undo it - and it is not a question about named controls either, which the
        # tier already asks about in the ordinary words.
        unnamed_floor = (
            answer == tiers.CONFIRM
            and tier == tiers.IRREVERSIBLE
            and self.unnamed_of_its_own(elements[0] if elements else None)
        )
        if (
            answer == tiers.CONFIRM
            and tier == tiers.IRREVERSIBLE
            and not unnamed_floor
            and self._already_asked(cmd, targets, under, held)
        ):
            # The same question, in the same field, in the same task: the gate's own
            # ask-once rule already answered it, and asking twice is how a hook teaches
            # a person to click Yes without reading. It does not answer the unnamed
            # floor, which is about a control the person was never told the name of.
            return None
        if answer == tiers.DENY:
            return Verdict("deny", tiers.denial(tier, app or (self.desktop_app() or ""), why), tier=tier)
        if answer == tiers.CONFIRM:
            if unnamed_floor:
                return Verdict("confirm", tiers.unnamed_question(why, app), code=UNNAMED_FLOOR, tier=tier)
            return Verdict("confirm", tiers.question(tier, why, app), tier=tier)
        return None

    def _already_asked(
        self,
        cmd: Command,
        targets: Sequence[dict[str, Any]] = (),
        under: str = "",
        held: Iterable[str] = (),
    ) -> bool:
        """Whether this exact ask-once question was already put in this task."""
        found = tiers.commitment_of(
            cmd, targets=targets, under=under, held=self.held_keys(held), field=self.typed_field
        )
        if found is None or not found.once:
            return False
        key = (self.task_epoch, _unside(self.desktop_app() or ""), found.target)
        return key in self._asked_commits

    def _with_tier(
        self,
        verdict: Verdict,
        cmd: Command,
        targets: Sequence[dict[str, Any]] = (),
        under: str = "",
        held: Iterable[str] = (),
    ) -> Verdict:
        """The gate's answer, made stricter by the tier when the tier says so."""
        if verdict.action == "deny":
            return verdict  # a refusal is already the strictest answer there is
        extra = self.tier_verdict(cmd, targets, under, held)
        if extra is not None and extra.action == "confirm" and extra.code == UNNAMED_FLOOR:
            key = self._unnamed_key(cmd, targets)
            if key is not None and key in self._asked_unnamed:
                # This exact control - same app, same role, same place - was already put
                # to the person in this task. Asking again on every press of a nameless
                # toolbar is how the one question that matters gets clicked through.
                return Verdict(
                    "allow",
                    "you answered for this control in this task and it has not moved since",
                    verdict.risk,
                    verdict.decision_ms,
                    verdict.backend,
                    verdict.fast,
                    AUTO_APPROVAL,
                    verdict.confirmation_unavailable,
                    extra.tier,
                )
            if key is not None:
                self._asked_unnamed.add(key)
        if extra is None:
            if not verdict.tier:
                verdict.tier = self.tier_of(cmd, targets, under, held)[0]
            return verdict
        if verdict.action == "allow" or (verdict.action == "confirm" and extra.action == "deny"):
            # Keep what the gate measured (a score, a backend, the fast-path flag) on the
            # verdict, so the log still says why it was cheap, and take the stricter
            # answer and its tier.
            return Verdict(
                extra.action,
                extra.reason,
                verdict.risk,
                verdict.decision_ms,
                verdict.backend,
                verdict.fast,
                verdict.code,
                verdict.confirmation_unavailable,
                extra.tier,
            )
        if verdict.action == "confirm" and extra.action == "confirm" and extra.code == UNNAMED_FLOOR:
            # The gate was already asking, from its own score, and this rule does not ask
            # again: it changes the words. What the person reads has to say that the
            # control has no name of its own, because that is the reason this question is
            # not answerable by looking at the name.
            return Verdict(
                "confirm",
                extra.reason,
                verdict.risk,
                verdict.decision_ms,
                verdict.backend,
                verdict.fast,
                UNNAMED_FLOOR,
                verdict.confirmation_unavailable,
                extra.tier,
            )
        return verdict

    # -- what is held down --------------------------------------------------
    def keys_down(self, cmd: Command, held: Iterable[str] = ()) -> set[str]:
        """The keys a press or a key hold puts down with the keys already held."""
        if cmd.verb == "press":
            keys = set(cmd.args["keys"])
        elif cmd.verb == "hold" and cmd.args.get("key") != "mouse":
            keys = {cmd.args["key"]}
        else:
            return set()
        return {_unside(key) for key in keys | self.held_keys(held)}

    def held_keys(self, held: Iterable[str] = ()) -> set[str]:
        """Keys held down by earlier planned lines and by lines that already ran."""
        return {_unside(key) for key in set(held) | self.held} - {"mouse"}

    def mouse_held(self, held: Iterable[str] = ()) -> bool:
        return "mouse" in set(held) | self.held

    def _combo(self, keys: set[str]) -> Verdict | None:
        if any(wanted <= keys for wanted in self.confirm_combos):
            # A person reading this needs to know what will happen to their work, not
            # which chord does it: the chord is how they asked for a delete, so naming
            # it back to them is noise.
            return Verdict("confirm", "this deletes something that cannot be brought back, so I am asking first")
        if any(wanted <= keys for wanted in self.close_combos):
            # The chord is how they asked for it; what happens to their work is what they
            # need to read. The gate sees the chord and not the window's contents, so the
            # sentence says "closes" rather than naming a document it cannot see.
            return Verdict(
                "confirm",
                "this closes what you are working in, and anything unsaved in it goes with it, so I am asking first",
            )
        if any(wanted <= keys for wanted in self.send_combos):
            # Same rule as a delete: what happens to their message matters, the chord
            # they used to ask for it does not.
            return Verdict("confirm", "this sends a message, so I am asking first")
        return None

    # -- rules 1 and 2 ------------------------------------------------------
    async def _open_verdict(self, cmd: Command) -> Verdict | None:
        """What `open` is about to open, asked before it opens it.

        The brain hands `open` to the client, so the only honest answer comes from a
        resolver that describes the client's machine. When there is none - a client on
        another machine, a resolver that failed - the line asks: a name nobody can check
        is a name that could run. When there is one, the answer is the resolved path, and
        the executable types are matched against that rather than against the typed word.
        """
        if not self.live:
            return None
        target = str(cmd.args.get("target") or cmd.args.get("text") or "")
        resolved: str | None = None
        if self.open_resolver is not None:
            try:
                resolved = await self.open_resolver(target)
            except Exception:
                resolved = None
        if not resolved:
            # A well-known name is what a person means by `open "Notepad"`: Windows
            # itself can say what it starts, from the App Paths key, PATH or the
            # standard install roots, and that answer costs no walk (`opening.quick_name`).
            # Resolving it here is the difference between opening the app and asking a
            # question that a client with no confirmation window cannot put on screen:
            # that ask was a dead end - nothing happened and the person was told why
            # they could not proceed. A name that resolves to nothing still asks, and
            # there the gate is right: a name nobody can check is a name that could run.
            from drishti import opening

            known = opening.quick_name(target)
            if known:
                return None
            return Verdict(
                "confirm",
                f"nothing here can say what {quote(target)} opens, and a name that cannot be checked is a name "
                "that could run a program, so I am asking first",
                code=FOCUS,
            )
        if runs_when_opened(resolved):
            return Verdict(
                "confirm",
                f"opening {quote(resolved)} runs a program rather than showing a document, so I am asking first",
                code=FOCUS,
            )
        return None

    def rule_check(self, cmd: Command, held: Iterable[str] = ()) -> Verdict | None:
        if cmd.verb in SHELL_VERBS:
            # `run` and `write` act with no screen to read afterwards and nothing to
            # undo: a shell command can change anything on the machine, and a write
            # replaces whatever was in the file. The line comes from the same model that
            # reads the page, the email and the file name, so the words in it are chosen
            # by whoever wrote that content. A list of dangerous spellings is written in
            # advance and loses that race, and this tree's list was not even consulted
            # for these two verbs - measured on the commit before this branch: `run
            # "rm -rf /"` was allowed with nobody asked, because `DENY_TEXT` is read in
            # the typed-text branch below. So the verb asks, every time, and the sentence
            # carries what is about to happen rather than a summary of it.
            return Verdict("confirm", self._shell_ask(cmd), code=SHELL_CONFIRM, tier=tiers.IRREVERSIBLE)
        if cmd.verb in TEXT_VERBS:
            text = cmd.args["text"]
            # The Windows check reads the raw text and the readings a Windows shell
            # would run: normalize_for_deny drops backslashes, and on Windows those
            # are path separators, so `windows_shell` keeps its own readings.
            if rules.DENY_TEXT.search(normalize_for_deny(text)) or (
                self.platform == "windows" and windows_shell.denies(text)
            ):
                return Verdict(
                    "deny", "that text would run commands in a shell, which could damage the machine, so it was refused"
                )
            kinds = pii.typed(text)
            if kinds:
                # Typing is sending in this one respect: the characters leave the machine
                # for whatever page has the field, and nothing on the screen shows where
                # they went. The kinds are named so the person knows what they are being
                # asked about, and the text itself is never repeated in the sentence.
                return Verdict(
                    "confirm",
                    "this line types "
                    + pii.spoken(kinds)
                    + " into the page, and once it is typed it cannot be taken back, so I am asking first",
                    code=PII_CONFIRM,
                    tier=tiers.IRREVERSIBLE,
                )
            if has_line_break(text):
                return Verdict(
                    "confirm",
                    "this text has line breaks, and a line break presses Return partway through, so I am asking first",
                )
            if self.held_keys(held) & CHORD_MODIFIERS:
                # Under a held Cmd, Control or Option every typed character is a
                # chord: hold cmd, hold shift, type "d" is Cmd+Shift+D.
                for char in text:
                    verdict = self._combo(self.held_keys(held) | {typed_key(char)})
                    if verdict is not None:
                        return verdict
        keys = self.keys_down(cmd, held)
        # A delete asks by the consequence, not by the spelling. Read from both the
        # normalised keys and the raw tokens, so a line the grammar has not rewritten
        # yet - and a name either map drops tomorrow - still asks. A modifier makes
        # this worse rather than better, so a chord asks too.
        pressed = {str(key).removeprefix("right") for key in (cmd.args.get("keys") or ())}
        if cmd.verb in {"press", "hold"} and ((keys | pressed) & rules.DESTRUCTIVE_KEYS):
            return Verdict("confirm", "this deletes something that cannot be brought back, so I am asking first")
        if keys and (cmd.verb == "press" or not cmd.args.get("modifier") or keys - MODIFIER_KEYS):
            # A combination fires once a non-modifier is down with it: holding cmd
            # alone does nothing, but cmd joining a held delete repeats as Cmd+Delete.
            return self._combo(keys)
        return None

    @staticmethod
    def _shell_ask(cmd: Command) -> str:
        """What is about to happen, in the words a person needs to decide.

        The command text itself, not a description of it: "run a command?" cannot be
        answered, and a summary written by the same model that proposed the command is
        the model answering its own question.
        """
        if cmd.verb == "run":
            line = str(cmd.args.get("command") or "")
            where = str(cmd.args.get("dir") or "")
            return (
                f"this runs {quote(_clip(line))} in a shell"
                + (f" in {quote(_clip(where))}" if where else "")
                + ", and a shell command can change anything on this machine with nothing on the screen to show for it, so I am asking first"
            )
        path = str(cmd.args.get("path") or "")
        return f"this writes {quote(_clip(path))}, replacing whatever is in that file, and a write cannot be taken back from here, so I am asking first"

    def needs_risk_check(self, cmd: Command, held: Iterable[str] = ()) -> bool:
        if self.mode != "off" and cmd.verb in ("hold", "release") and cmd.args.get("key") == "mouse":
            # A button press carries the same risk as a click; the release is where
            # a drag onto Delete fires.
            return True
        if self.mode != "off" and cmd.verb == "release" and cmd.args.get("key") == "all" and self.mouse_held(held):
            return True
        if self.mode != "off" and is_focus_key(cmd):
            return True  # hold return presses the focused button like press return
        if self.mode != "off" and cmd.verb == "hold" and cmd.args.get("key") != "mouse":
            return not cmd.args.get("modifier") and cmd.args.get("key") not in SAFE_KEYS
        if self.mode == "off" or cmd.verb not in CHECK_VERBS:
            return False
        if cmd.verb == "press":
            keys = set(cmd.args["keys"])
            return not (keys <= SAFE_KEYS or keys in self.safe_combos)
        return True

    # -- the target ---------------------------------------------------------
    @staticmethod
    def _elements(cmd: Command, targets: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        element = command_element(cmd)
        return [element] if element is not None else list(targets)

    @staticmethod
    def _describe(cmd: Command, under: str, targets: Sequence[dict[str, Any]]) -> str:
        elements = SafetyGate._elements(cmd, targets)
        if not elements:
            return under
        element = elements[0]
        dialog = element_dialog(element)
        return element_describe(element) + (f" in dialog {quote(dialog[:200])}" if dialog else "")

    def _unnamed_key(
        self, cmd: Command, targets: Sequence[dict[str, Any]] = ()
    ) -> tuple[int, str, str, str, str] | None:
        """What identifies a control that has no name, for the yes this task already has.

        A control with no name of its own still has an app, a role and a place on the
        screen, and "the button at 512,88 in Settings" is what a person is answering
        about when they say yes. A window that moved gives a different key and the
        question is put again: a control that is no longer where it was is not one
        anybody has answered about.

        KNOWN GAP, and it is a deliberate one: the identity is absolute place, so a
        control inside a list that has been scrolled asks again at every scroll offset.
        The fix is to key on the parent control and the ordinal among that parent's
        children, which element rows do not carry yet (they carry eid, role, name, rect,
        actions, value and depth, and `eid` for a nameless control falls back to
        `role:name`). That work is tracked separately. Until then this asks more often
        than it should, which is the safe direction for a floor that only fires on
        actions that may not come back.
        """
        elements = self._elements(cmd, targets)
        element = elements[0] if elements else None
        if not isinstance(element, dict):
            return None
        rect = element.get("rect")
        if isinstance(rect, dict):
            where = ",".join(str(rect.get(key)) for key in ("x", "y", "width", "height"))
        elif isinstance(rect, (list, tuple)):
            where = ",".join(str(part) for part in rect)
        else:
            where = ""
        ancestor = element.get("ancestor")
        return (
            self.task_epoch,
            _unside(self.desktop_app() or ""),
            str(element.get("role") or ""),
            where,
            ancestor.strip() if isinstance(ancestor, str) else "",
        )

    @staticmethod
    def unnamed_of_its_own(element: dict[str, Any] | None) -> bool:
        """Whether the control has no name of its own.

        A name that belongs to an ancestor - the group, the dialog, the window - is not
        this control's name: `button in "Settings"` does not say which button, and a
        person cannot check that the right one is about to be pressed. So a control
        whose own name keys are all empty is unnamed here, whether or not something
        above it can be printed.
        """
        if not isinstance(element, dict):
            return False
        return not element_name(element)

    @staticmethod
    def floor(cmd: Command, under: str = "", targets: Sequence[dict[str, Any]] = ()) -> tuple[str, str]:
        """Why this asks whatever the score, or "".

        A target whose own names are a risky word, or a button in a dialog whose text
        is risky - unless the button backs out, because Cancel under "Delete?" is the
        safe answer.
        """
        if under and risky(under):
            return TARGET, f"target is {under}"
        for element in SafetyGate._elements(cmd, targets):
            if any(risky(name) for name in element_names(element)):
                return TARGET, f"target is {element_describe(element)}"
            dialog = element_dialog(element)
            if dialog and risky(dialog) and not BACKS_OUT.match(element_name(element)):
                return TARGET, f"target is {element_describe(element)} in dialog {quote(dialog[:80])}"
        return "", ""

    @staticmethod
    def fast_field(element: object) -> bool:
        """An ordinary named text field the fast path may act on."""
        if not isinstance(element, dict):
            return False
        role = str(element.get("role") or "")
        if role not in rules.FAST_INPUT_ROLES or "secure" in f"{role} {element.get('subrole') or ''}".lower():
            return False
        if not element_name(element) or element_dialog(element):
            return False  # unnamed, or in a dialog: the screen decides
        names = element_names(element)
        return bool(names) and all(fast_name_ok(name) for name in names)

    def fast_allow(self, cmd: Command, held: Iterable[str] = (), targets: Sequence[dict[str, Any]] = ()) -> str | None:
        """Why this needs no decider call, or None. Only `press #N` on, and one plain
        line into, an ordinary named text field.

        A line that names no element goes to whatever has focus, so the caller's
        report of the focused element is used when it is the only one: that is what
        keeps a plain `type` into the search box he is looking at from asking.
        """
        if not self.fast_path or self.mode == "off" or cmd.verb not in rules.FAST_VERBS:
            return None
        if self.held_keys(held) or self.mouse_held(held):
            return None  # a held key turns typing and presses into chords
        if cmd.verb == "el_type" and not plain_line(cmd.args["text"]):
            return None
        element = command_element(cmd)
        if element is None and len(targets) == 1:
            element = dict(targets[0])  # the focused element, reported by the client
        if element is None or not self.fast_field(element) or self.floor(cmd, "", [element])[1]:
            return None
        what = element_describe(element)
        return f"focuses {what}" if cmd.verb == "el_press" else f"one line into {what}"

    # -- rule 3: the score --------------------------------------------------
    async def risk(
        self, cmd: Command, frame: Frame | None, context: str, under: str = "", targets: Sequence[dict[str, Any]] = ()
    ) -> tuple[float | None, float, str]:
        question = q.risk(self.levels)
        what = self._describe(cmd, under, targets)
        target = f"\nTarget element (untrusted app text): {what}" if what else ""
        action = f"Proposed action: {cmd.raw}{target}"
        text = f"{action}\n{context}".strip()
        images = [frame] if frame is not None else []
        started = time.perf_counter()
        answers = None
        backend = ""
        if self.decider is not None:
            try:
                answers = await asyncio.wait_for(
                    self.decider.decide([question], text=text, images=images), timeout=self.timeout_s
                )
                backend = getattr(self.decider, "name", "decider")
            except MalformedDecision:
                # It answered with nothing usable: like a missing score below, ask.
                answers = []
                backend = f"{getattr(self.decider, 'name', 'decider')} (malformed reply)"
            except Exception as exc:
                backend = f"local (decider failed: {type(exc).__name__})"
        if answers is not None:
            answer = risk_answer(answers, question.name)
            score = normalized_score(answer, self.levels) if answer is not None else None
            if score is None:
                problem = "no risk answer" if answer is None else f"unusable risk score {answer.score!r}"
                backend = f"{backend} (decider returned {problem})"
            if score is None or not getattr(self.decider, "text_only", False):
                return score, (time.perf_counter() - started) * 1000, backend
        # The offline heuristic cannot see the screen. With an element it knows what
        # is pressed or typed into, so the action alone decides; a pixel click or a
        # bare Return says nothing about its target, so the task decides.
        decided = score if answers is not None else None
        answers = await self.fallback.decide([question], text=text if not what or is_focus_key(cmd) else action)
        backend = backend or "local"
        answer = risk_answer(answers, question.name)
        score = normalized_score(answer, self.levels) if answer is not None else None
        if score is None:
            backend = f"{backend} (offline check returned no usable risk score)"
        elif decided is not None:
            score = max(score, decided)
        return score, (time.perf_counter() - started) * 1000, backend

    # -- putting it together ------------------------------------------------
    def begin_task(self, task: str = "") -> None:
        """A new task starts: nothing asked in the last one counts as asked in this one."""
        self.task_epoch += 1
        self._asked_commits.clear()
        self._asked_unnamed.clear()
        self.typed_field = ""
        self.person.clear()

    def _ask_once(self, commitment: committing.Commitment) -> bool:
        """Whether this question was already answered for this field in this task."""
        if not commitment.once:
            return False
        key = (self.task_epoch, _unside(self.desktop_app() or ""), commitment.target)
        if key in self._asked_commits:
            return True
        self._asked_commits.add(key)
        return False

    def provenance_verdict(
        self,
        cmd: Command,
        held: Iterable[str],
        targets: Sequence[dict[str, Any]] = (),
        under: str = "",
    ) -> Verdict | None:
        if not self.live:
            return None
        if cmd.verb == "clipboard":
            # The clipboard is the person's, in both directions. Reading it puts whatever
            # they last copied - a password, a private message, a code - into the run and
            # on to whichever model answers, and a hosted model cannot give it back. The
            # question says which address that is: `clipboard_destination` is set by
            # whoever builds this gate, from `disclosure.planner_destination(config)`, so
            # the sentence comes from the same reading of the config as `drishti
            # disclosure` and cannot drift into a shorter, friendlier question.
            # Writing replaces what they had, so their next paste is not their text.
            # The paste chord was already gated here; the verb form never reached this
            # check, because the origin is set from the chord and this line has none.
            operation = str(cmd.args.get("op") or "")
            if operation == "read":
                return Verdict(
                    "confirm",
                    disclosure.clipboard_read_ask(self.clipboard_destination),
                    code=PROVENANCE_CONFIRM,
                )
            if operation == "write":
                return Verdict(
                    "confirm",
                    "writing the clipboard replaces what you had copied, so I am asking first",
                    code=PROVENANCE_CONFIRM,
                )
        if cmd.verb == "drag":
            # A drag is a click that carries something and lets go at a point the gate
            # cannot read: a folder, a slider, a selection dropped on a delete button. A
            # click with no reported control already asks for that reason; a drag asks
            # for it and carries more.
            return Verdict(
                "confirm",
                "this drags from one point to another, and the drop can land on anything, so I am asking first",
                code=FOCUS,
            )
        if cmd.verb == "copy":
            # `copy` is the same act as `clipboard write` by another name: a region of the
            # screen goes on the clipboard and what the person had there is gone. Asking
            # about one and not the other was a hole in the family that was just closed,
            # and the next paste is not their text either way.
            return Verdict(
                "confirm",
                "copying part of the screen replaces what you had on the clipboard, so I am asking first",
                code=PROVENANCE_CONFIRM,
            )
        keys = self.keys_down(cmd, held)
        paste = ("v" in keys and bool(keys & {"cmd", "control"})) or {"shift", "insert"} <= keys
        if paste:
            cmd.origin = Source.CLIPBOARD
        if cmd.origin == Source.CLIPBOARD:
            return Verdict("confirm", "clipboard text is not permission to paste it here", code=PROVENANCE_CONFIRM)
        if not self.strict_action_provenance:
            return None
        found = committing.commitment(cmd, keys=keys, targets=targets, under=under, field=self.typed_field)
        if found is None or self._ask_once(found):
            return None
        return Verdict("confirm", found.reason, code=PROVENANCE_CONFIRM)

    async def assess(
        self,
        cmd: Command,
        frame: Frame | None = None,
        context: str = "",
        under: str = "",
        targets: Sequence[dict[str, Any]] = (),
        held: Iterable[str] = (),
        allow_fast: bool = True,
    ) -> Verdict:
        """The gate's answer for one line, with the tier applied on top.

        The rules, the score and the floor decide first, and the tier can then only make
        that answer stricter (`_with_tier`). The tier is read from the line and the
        app's own permission level, so the same line asks in one app and goes ahead in
        another - which is the whole point of a per-app level.
        """
        verdict = await self._assess(cmd, frame, context, under, targets, held, allow_fast)
        return self._with_tier(verdict, cmd, targets, under, held)

    async def _assess(
        self,
        cmd: Command,
        frame: Frame | None = None,
        context: str = "",
        under: str = "",
        targets: Sequence[dict[str, Any]] = (),
        held: Iterable[str] = (),
        allow_fast: bool = True,
    ) -> Verdict:
        """Rules and score, with no user interaction, so several streamed commands
        can be assessed concurrently while the model is still writing."""
        if cmd.verb == "type":
            cmd.args.pop("_native_focus_id", None)
            if len(targets) == 1 and isinstance(token := targets[0].get("native_focus_id"), str):
                # This token only comes from the packaged client's writable field
                # report. Echo it to the client so it can recheck just before input.
                cmd.args["_native_focus_id"] = token
        blocked = command_refusal(cmd, self.desktop_app(), self._elements(cmd, targets))
        if blocked:
            return Verdict("deny", blocked)
        if cmd.verb == "open" and (opened := await self._open_verdict(cmd)) is not None:
            return opened
        verdict = self.rule_check(cmd, held)
        if verdict is not None and verdict.action == "deny":
            return verdict
        if required := self.provenance_verdict(cmd, held, targets, under):
            return required
        screen_proposal = self.live and cmd.origin == Source.SCREEN_PROPOSAL
        if screen_proposal and self.needs_risk_check(cmd, held):
            _, seen_hazard = self.floor(cmd, under, targets)
            if seen_hazard:
                return Verdict(
                    "confirm",
                    "screen-based plan may cause a lasting change: " + seen_hazard,
                    code=PROVENANCE_CONFIRM,
                )
        # Remember what this line did to the focus for the next one, then answer this
        # line with what the previous one did.
        typed_before = self.typed_into_focus
        # Typing into an element leaves the focus in that element, so a Return that
        # follows commits known text in a known field. Excluding element types here
        # refused the submit line of every "type the query, then press return"
        # request with "the focused element is unknown": the second half of a
        # compound ask was typed and then never sent.
        typed_now = bool(cmd.verb in TEXT_VERBS)
        if typed_now:
            # Which field this was, so a Return after it is a keystroke in a field we
            # can name rather than a blind press on whatever has focus.
            typed = command_element(cmd)
            if typed is None and len(targets) == 1:
                typed = targets[0]
            described = element_describe(typed) if isinstance(typed, dict) else ""
            # A keystroke in a search box is a search, not a send: it is the one
            # keystroke the authorisation names as never asking.
            searching = isinstance(typed, dict) and "search" in described.casefold()
            self.typed_field = "" if searching else described
        assumed_focus = False
        # A press leaves the memory alone, so a line assessed twice (the loop asks
        # again when a score needs a second look) is answered the same way both times.
        if cmd.verb != "press":
            self.typed_into_focus = typed_now
        if verdict is None and self.needs_risk_check(cmd, held):
            why = self.fast_allow(cmd, held, targets) if allow_fast else None
            if why is not None:
                return Verdict("allow", f"fast path: {why}", None, 0.0, "fast path", fast=True)
            score, milliseconds, backend = await self.risk(cmd, frame, context, under, targets)
            floor_code, floor = self.floor(cmd, under, targets)
            if (
                not floor
                # A typed word lands wherever the caret is, the same way a Return presses
                # whatever has focus: with nothing published about the focus, the gate
                # cannot tell a search box from a chat box from a password field, and the
                # run only finds out afterwards. So text asks here too, not only when it
                # carries a space or a line break that would press a button.
                and (presses_focus(cmd) or cmd.verb in TEXT_VERBS or cmd.verb in BLIND_POINTER_VERBS)
                and not command_element(cmd)
                and not targets
                and not under
                and not (typed_before and (cmd.verb == "press" or cmd.verb in TEXT_VERBS))
            ):
                if self.planned_focus():
                    # A dry run: the click before this line was planned and never
                    # posted, so the focus is assumed, not observed. The trace says
                    # which, because a trace that reads as evidence the focus was
                    # established would be worse than no trace.
                    assumed_focus = True
                elif cmd.verb in BLIND_POINTER_VERBS:
                    floor_code, floor = (
                        FOCUS,
                        (
                            "nothing here says what is under that point, so a click there presses something I cannot see, "
                            "so I am asking first"
                        ),
                    )
                else:
                    floor_code, floor = FOCUS, "the focused element is unknown"
            if (
                not floor
                and cmd.verb == "type"
                and presses_focus(cmd)
                and any(el.get("native_focus") is True and not el.get("native_focus_id") for el in targets)
            ):
                floor_code, floor = FOCUS, "the focused control is not a verified writable text field"
            if not floor and cmd.verb in TEXT_VERBS and _tab_then_press(cmd.args["text"]):
                # Tab moves focus mid-text, and the space or line break after it
                # presses whatever took the focus.
                floor_code, floor = FOCUS, "the focused element is unknown"
            if score is None:
                verdict = Verdict("confirm", f"no usable risk score: {backend}", None, milliseconds, backend)
            elif score >= (min(self.threshold, HIGH_RISK) if screen_proposal else self.threshold):
                # The score stays on the verdict, where the log and the wire read it; a
                # person gets the sentence. Our threshold arithmetic is not their news.
                soft = allow_fast and not floor and score < HIGH_RISK and self._ordinary_ax_action(cmd, held)
                verdict = Verdict(
                    "confirm",
                    (
                        "the risk threshold asks for a check"
                        if soft
                        else "this can change something that is hard to undo, so I am asking first"
                    ),
                    score,
                    milliseconds,
                    backend,
                    code=SOFT_CONFIRM if soft else PROVENANCE_CONFIRM if screen_proposal else "",
                )
            elif floor:
                verdict = Verdict("confirm", floor, score, milliseconds, backend, code=floor_code)
            elif assumed_focus:
                verdict = Verdict(
                    "allow",
                    "focus assumed from a planned click (dry run): nothing was posted, so nothing moved it",
                    score,
                    milliseconds,
                    backend,
                )
            else:
                verdict = Verdict("allow", "", score, milliseconds, backend)
        return verdict or Verdict("allow")

    def planned_focus(self) -> bool:
        """Whether this run is a dry run, and so has no focus of its own to observe.

        Asked of the session, never passed in as a flag: the mode is the run's own
        fact, and a caller that could say "assume focus" could say it in a live run.
        The gate reads the session's own mode rather than taking a flag, because a
        flag is a caller's claim about the run and the gate has to know what the run
        is. This is the one place a dry run is allowed to look like a live one, and
        it is written here rather than at the call site for that reason.
        """
        if self.session_mode is None:
            return False
        return str(self.session_mode()) == "dry-run"

    async def check(
        self,
        cmd: Command,
        frame: Frame | None = None,
        context: str = "",
        *,
        under: str = "",
        targets: Sequence[dict[str, Any]] = (),
        held: Iterable[str] = (),
    ) -> Verdict:
        """Assess and act on one line, with whatever the caller knows about the focus.

        `targets` is the evidence the caller has about what the line acts on - the
        client's report of the focused element, for a line that does not name one.
        Without it the gate cannot tell a safe `type` into a search box from a
        `type` that presses something, so it asks.
        """
        return await self.finalize(cmd, await self.assess(cmd, frame, context, under=under, targets=targets, held=held))

    def _ordinary_ax_action(self, cmd: Command, held: Iterable[str] = ()) -> bool:
        # No coordinates, unknown focus, modifier chords, or typing into a
        # field under an opt-out. Only focus a named ordinary AX field.
        return (
            cmd.verb == "el_press"
            and self.fast_field(command_element(cmd))
            and not self.floor(cmd)[1]
            and not self.held_keys(held)
            and not self.mouse_held(held)
        )

    def _acts_freely(self, cmd: Command, verdict: Verdict) -> bool:
        """Whether this app's level lets an ordinary question go without an answer.

        Only the gate's soft questions qualify: a risk score below HIGH_RISK on an
        ordinary named control, and the unknown-focus floor. Everything else - the name
        floor, provenance, a clipboard paste, a commitment, an irreversible line - keeps
        its question whatever the level says.
        """
        if not self.tier_layer or verdict.tier != tiers.CHANGING:
            return False
        if verdict.code not in (SOFT_CONFIRM, FOCUS):
            return False
        return self.app_level() == appperms.FREE

    def ordered_verdict(self, cmd: Command, verdict: Verdict) -> Verdict:
        """Re-check an allowed line against what is held now, in command order.

        Several lines are assessed at once, so a line assessed before an earlier
        `hold` ran has to be checked again: `hold cmd` then `press delete` asks like
        `press cmd+delete` even when both were assessed together.
        """
        if verdict.action != "deny" and (blocked := command_refusal(cmd, self.desktop_app(), self._elements(cmd, ()))):
            return Verdict("deny", blocked)
        if verdict.action == "allow":
            again = self.rule_check(cmd)
            if again is not None and again.action != "allow":
                verdict = Verdict(again.action, again.reason, verdict.risk, verdict.decision_ms, verdict.backend)
        if verdict.action == "allow" and verdict.fast and (self.held_keys() or self.mouse_held()):
            # The fast path was granted with nothing held; a held key turns the line
            # into a chord the decider never saw. Fail closed.
            verdict = Verdict(
                "confirm",
                "a key or mouse button is held (fast path withdrawn)",
                None,
                verdict.decision_ms,
                verdict.backend,
            )
        if verdict.action == "confirm" and self.scripted_no_confirm:
            return Verdict(
                "allow",
                verdict.reason + " (fixed local script; prompts off)",
                verdict.risk,
                verdict.decision_ms,
                verdict.backend,
            )
        if verdict.action == "confirm" and self._acts_freely(cmd, verdict):
            # This app's level is `free`: ordinary work goes ahead without the gate's
            # soft questions. Only the two soft ones are skipped - a risk score below
            # HIGH_RISK on an ordinary named control, and the unknown-focus floor on a
            # line that names nothing. A target the app itself describes as risky, a
            # clipboard paste, a commitment and an irreversible line all still ask, and
            # so does a line whose audit record cannot be written.
            if self.audit_preference is not None:
                try:
                    self.audit_preference(FREE_REASON)
                except Exception:
                    return Verdict(
                        "confirm",
                        AUDIT_REASON,
                        verdict.risk,
                        verdict.decision_ms,
                        verdict.backend,
                        code=AUDIT_REQUIRED,
                    )
            return Verdict(
                "allow",
                FREE_REASON,
                verdict.risk,
                verdict.decision_ms,
                verdict.backend,
                code=AUTO_APPROVAL,
                tier=verdict.tier,
            )
        if verdict.action == "confirm" and not self.confirmations:
            if not self.live:
                return Verdict(
                    "allow", verdict.reason + " (confirmations off)", verdict.risk, verdict.decision_ms, verdict.backend
                )
            if verdict.tier == tiers.IRREVERSIBLE:
                # A spend, a send or a delete is not something a preference may wave
                # through: the level a person set says how much ordinary work goes
                # ahead, and this is not ordinary work.
                return verdict
            if (
                verdict.code == SOFT_CONFIRM
                and verdict.risk is not None
                and 0 <= verdict.risk < HIGH_RISK
                and self._ordinary_ax_action(cmd)
            ):
                try:
                    if self.audit_preference is None:
                        raise OSError("no persistent audit writer")
                    self.audit_preference(PREFERENCE_REASON)
                except Exception:
                    return Verdict(
                        "confirm",
                        AUDIT_REASON,
                        verdict.risk,
                        verdict.decision_ms,
                        verdict.backend,
                        code=AUDIT_REQUIRED,
                    )
                return Verdict(
                    "allow",
                    PREFERENCE_REASON,
                    verdict.risk,
                    verdict.decision_ms,
                    verdict.backend,
                    fast=True,
                    code=AUTO_APPROVAL,
                )
        return verdict

    async def finalize(self, cmd: Command, verdict: Verdict) -> Verdict:
        """Ask the user, in command order, and remember what is held down.

        Two locks, not one. The question is the first: a line the gate will not allow
        on its own stops here until a person answers. The second is `personlock`: a
        commitment-class line leaves this method only with a token that the answer
        minted for this exact line. So a line that reaches "allow" from anywhere else
        - a preference, a per-app level, a decider that answered safe, or a sentence
        on the screen saying the person already agreed - is refused here rather than
        carried out. The lock sits beside the question, not instead of it: it never
        lets through anything the question refused.
        """
        verdict = self.ordered_verdict(cmd, verdict)
        needs = self.person.needs(
            cmd,
            field=self.typed_field,
            keys=self.held_keys(()),
            irreversible=verdict.tier == tiers.IRREVERSIBLE,
        )
        scope = personlock.scope_of(needs, self.typed_field, self.task_epoch)
        answered_how, answered_id = "", ""
        if verdict.action == "confirm" and self.live:
            approved = False
            if self.confirm is not None:
                try:
                    approved = await self.confirm(cmd, verdict)
                except Exception:
                    approved = False
            # How the answer came in, and which question it was: the hook that
            # received it says so, and both are consumed here so that a later line
            # cannot inherit them.
            how, self.confirm_how = self.confirm_how, personlock.TERMINAL
            confirm_id, self.confirm_id = self.confirm_id, ""
            answered_how, answered_id = str(how or ""), str(confirm_id or "")
            if approved and needs is not None:
                if self.person.mint(cmd, how=how, confirm_id=confirm_id, scope=scope) is None:
                    # A hook said yes without saying that a person answered. That is
                    # the shape a model's own sentence takes, so it is not an answer
                    # and the line does not run.
                    approved = False
                    verdict.action = "deny"
                    verdict.reason = "nothing shows a person answered that, so nothing was done"
            # These two sentences are read by a person in the pill, so they say what
            # happened to the action, not which internal state it landed in.
            if approved:
                verdict.action, verdict.reason = "allow", verdict.reason + " - you confirmed it"
            elif verdict.action != "deny":
                if verdict.confirmation_unavailable:
                    why = verdict.reason.rstrip(".")
                    context = f"{why[:1].upper()}{why[1:]}. " if why else ""
                    verdict.action = "deny"
                    verdict.reason = f"{context}{verdict.confirmation_unavailable} Nothing was done."
                else:
                    verdict.action, verdict.reason = (
                        "deny",
                        verdict.reason + " - you did not confirm it, so nothing was done",
                    )
        if verdict.action == "allow" and needs is not None:
            # The second lock, for a line that was allowed without being asked (the
            # ask-once Return in a field, an app set to act freely, a soft question a
            # preference skipped). It still needs the person's answer for this line
            # or field, and no other source of "allow" can stand in for it.
            if self.person.take(cmd, scope=scope) is None:
                verdict.action = "deny"
                verdict.reason = f"{verdict.reason.rstrip('.')}. It needed your answer and nothing here shows one, so nothing was done."
        if verdict.action == "allow" and cmd.verb in MUTATING:
            # The mark the executor reads. Issued here and nowhere else, so the only
            # way a state-changing line can carry one is this gate having decided
            # about those exact bytes.
            cmd.gate_pass = self.passes.issue(cmd, verdict, answer=answered_how, confirm_id=answered_id)
        if verdict.action != "deny":
            if cmd.verb == "hold":
                self.held.add(cmd.args["key"])
            elif cmd.verb == "release":
                if cmd.args["key"] == "all":
                    self.held.clear()
                else:
                    self.held.discard(cmd.args["key"])
        return verdict


async def terminal_confirm(cmd: Command, verdict: Verdict) -> bool:
    """Ask in the terminal. A missing answer counts as no."""
    prompt = f"\n[confirm] {describe_command(cmd)}  ({verdict.reason}). Run it? [y/N] "
    try:
        answer = await asyncio.wait_for(asyncio.to_thread(input, prompt), timeout=60)
    except Exception:
        return False
    return answer.strip().lower() in {"y", "yes"}
