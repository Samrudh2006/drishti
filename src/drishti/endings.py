"""The next action, said with the ending it belongs to.

An ending that names only the cause stops where the person starts needing help: "nothing
was sent: the frame was old" says what happened and nothing about what to do next, so the
person is left holding a run that did not finish and no way into it. Every ending this
build composes for a person carries one next action, and an ending whose next action this
build does not know says so rather than inventing a step that looks plausible.

Two readers, kept apart on purpose. The planner reads a coded reason and its own hint
(`engine/bridge.REFUSAL_HINTS`), so the code stays on the wire where the engine classifies
by it. A person reads `failure_message` in the pill and History, and there the code is
dropped and the sentence after it is kept, with the one action that follows it.
"""

from __future__ import annotations

from .engine.repair import code_of, reason_of

# What a person can do about a refusal, per code. Each one names something this build
# can do on this machine: a mode the pill offers, a flag on the command, a wait, or the
# step the person takes instead. Nothing here asks them to read the log first.
CODE_FIXES: dict[str, str] = {
    "guide_mode": "Switch to Background or Drive to let it act.",
    "dry_run_only": "Switch to Drive mode with consent to let it act.",
    "stale_target": "Say it again and it will read the screen fresh before it acts.",
    "plan_not_approved": "Answer the plan and it will run.",
    "action_rate_limited": "Wait a minute and say the rest; it stops at 40 desktop actions a minute.",
    "no_client": "Connect a client and say it again; nothing reached a screen.",
    "no_element_table": "Name the control in words, or run a client that sends the control list.",
    "off_target_app": "Name the app to act in with --target-app, or run it in Drive mode.",
    # Background mode's two refusals. Both stop the run on purpose: one is the app
    # needing the keyboard or the pointer for real, the other is a client that has no
    # way to post at all, and neither is something the planner can route around.
    "needs_focus": "Run that step in Drive mode: it needs the real keyboard or pointer.",
    "no_background_input": "Use the Windows client for this, or run the step in Drive mode.",
    "no_target_app": "Run it on the Windows desktop with the app open, then say it again.",
    "off_target_element": "Name a control that is on the screen in front of it, then say it again.",
    "draw_paused": "Turn the drawing layer on, or say the step without drawing.",
    "no_pointer": "Run it with a client that can put a mark on the screen.",
    "bad_command": "Say the step again; this one did not reach the screen.",
    "refused_by_gate": "Nothing was pressed. Say it another way, or do that step yourself.",
    "stopped": "Press Ctrl+Alt+Space and say it again when you are ready.",
    "confirmation_pending": "Answer the confirmation on screen and the plan runs.",
    "confirmation_mismatch": "Answer the confirmation for the line you want, and it runs.",
}

# The endings that own their next action: the status is the whole story, so the action is
# the same whatever the run was doing when it got there.
STATUS_FIXES: dict[str, str] = {
    # A cap stop used to blame the person's phrasing - "say it as smaller steps" - and
    # never said a limit had stopped the run. The ending names the cap and this offers
    # the way on; the loop resumes the same task on a bare "continue".
    "max_turns": "Say continue and I'll pick up from here.",
    "timeout": "Say it in smaller steps, or do the slow part yourself and say the rest.",
    "stuck": "Say it again with the window open on the control you want, or do that step yourself.",
    "nothing sent": "Say it again; nothing ran, so the screen is where you left it.",
    "unverified": "Look at the window before you rely on it; if the work is not there, say it again.",
    "stopped": "Nothing after the stop ran; say the rest again when you are ready.",
}

# The line an ending carries when this build does not know its next action. It says so,
# and it says where the detail is, because a step invented for an unclassified failure is
# a person sent to do the wrong thing with confidence.
NO_FIX = "Nothing here knows a next step for that one; the run log has the detail."


def max_turns_ending(steps: int) -> str:
    """What a person is told when a run reached the cap without finishing.

    It says which limit stopped it, that nothing was lost, and leaves the next action to
    `STATUS_FIXES["max_turns"]`, which offers the continue. The number is the run's own
    cap - a budget stop ends exactly at it - so the limit is findable where it applies
    instead of only in a constant. A run that reports no count says "the step limit"
    rather than "after 0 steps".
    """
    if steps > 0:
        unit = "step" if steps == 1 else "steps"
        return f"I stopped after {steps} {unit} on this task. Nothing is lost; the screen is where I left it."
    return "I stopped at the step limit on this task. Nothing is lost; the screen is where I left it."


def no_key_ending(name: str, env: str) -> str:
    """The ending for a model that is not set up: the cause, then every way to one.

    This is configuration, and it is the one ending that is not a failure. No provider
    was called, so no provider's advice exists to stand here, and the ending can name
    every way to a model instead of one vendor's: the route with no key at all
    (`drishti local`), the route that bills nothing (`drishti free-models`), and the
    key itself. A key that exists and is rejected is the other state - that is a
    failure, and its sentence belongs to the provider (`engine/provider/errors.py`).
    Two states, two endings. Do not unify them: an ending that offers a free local
    model over a rejected key is telling the person to fix the wrong thing.
    """
    return (
        f"No key for {name}. Nothing can be planned until a model is set up. "
        "Install and start a local model to run without a key; `drishti local` shows how. "
        f"Or add one in Settings > Models, or set {env}, and `drishti free-models` lists "
        "the OpenRouter models that cost nothing."
    )


def fix_for(reason: str = "", status: str = "") -> str:
    """The next action for one ending: the reason's code first, then the status.

    The code wins because it is the narrower fact: a run that sent nothing because Guide
    mode refused it needs the mode changed, not the whole task said again. '' means
    neither table knows, and the caller says so with `NO_FIX`.
    """
    return CODE_FIXES.get(code_of(reason), "") or STATUS_FIXES.get(status, "")


def fix_for_refusal(refusal: str, status: str = "") -> str:
    """The next action for a refused line: the code on the reason it carries.

    A refusal is recorded as the line and then the reason ("click 10 20: stale_target: the
    screen changed..."), so the code is behind the first colon and space, not at the front
    of the string. That code is the narrowest fact the ending has - it is the client
    saying why it would not run the line - so it decides the action before the status does.
    """
    _line, sep, reason = refusal.partition(": ")
    return fix_for(reason if sep else refusal, status)


def plain(reason: str) -> str:
    """A reason as a person reads it: the sentence after a code this build explains.

    A code whose meaning is in `CODE_FIXES` is dropped here, because the sentence after
    it says the same thing in words and the code is the planner's vocabulary. Anything
    else is left exactly as it was written: a reason nobody has classified keeps its own
    words rather than being tidied into a sentence this build cannot stand behind.
    """
    return reason_of(reason) if code_of(reason) in CODE_FIXES else reason


def with_fix(sentence: str, fix: str, *, bound: int = 300) -> str:
    """The sentence and its next action, inside `bound`.

    The action is never the part that gets cut: a truncated sentence still says what
    happened, and a truncated action sends the person to a command that does not exist.
    """
    tail = fix or NO_FIX
    said = sentence.rstrip()
    if said and said[-1] not in ".!?":
        said += "."
    room = max(0, bound - len(tail) - 1)
    if len(said) > room:
        said = said[: max(0, room - 1)].rstrip() + "."
    return f"{said} {tail}".strip()


def plain_refusal(refusal: str) -> str:
    """A refused line as a person reads it: the line, then the reason without its code."""
    line, sep, reason = refusal.partition(": ")
    return f"{line}{sep}{plain(reason)}" if sep else refusal
