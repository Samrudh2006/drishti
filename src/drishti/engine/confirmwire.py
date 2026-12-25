"""One confirmation transaction for both WebSocket gates."""

from __future__ import annotations

import sys
import uuid
from typing import Any

from . import confirmation, confirmtarget
from .commands import command_element, describe_command, element_name, element_role
from .framespace import to_screen, to_screen_size
from .safety import AUDIT_REQUIRED, PROVENANCE_CONFIRM, SHELL_CONFIRM, target_of


async def ask(session: Any, cmd: Any, verdict: Any, held: set[str]) -> bool:
    def unavailable(reason: str) -> bool:
        verdict.confirmation_unavailable = reason
        print(f"confirmation not shown: {reason}", file=sys.stderr, flush=True)
        return False

    if getattr(session, "ws", None) is None:
        return unavailable("No client is attached to show the confirmation.")
    if not (getattr(session, "displays", None) or getattr(session, "display", None)):
        return unavailable("The client has no display to show the confirmation.")
    capabilities = getattr(session, "capabilities", ())
    if confirmtarget.UNAVAILABLE in capabilities:
        return unavailable("The client has no interactive confirmation window.")

    key = uuid.uuid4().hex
    cmd_id = session.cmd_id
    what = describe_command(cmd)
    point: tuple[int, int] | None = None
    before: confirmtarget.Target | None = None
    bound_client = confirmtarget.CAPABILITY in capabilities
    required = verdict.code in {AUDIT_REQUIRED, PROVENANCE_CONFIRM}
    # The sentence a person answers, not only the line: the raw line says what will
    # run, and the reason says what it costs. A shell command and a file write carry
    # their sentence here without being `required` - a mandatory approval belongs to
    # the bound pill, and a line that can only be asked on one surface is a line that
    # is refused on every other one.
    painted = required or verdict.code == SHELL_CONFIRM
    if required and not bound_client:
        # A mandatory approval belongs to the bound desktop pill. Neither a
        # legacy client nor a phone can serve as a fallback for that question.
        return unavailable("The client cannot show the required desktop confirmation.")
    named = command_element(cmd)
    targets_control = named is not None or cmd.verb in {"click", "double", "drag", "press", "hold", "release", "type"}
    if bound_client and targets_control:
        # The packaged client and its brain share one Windows desktop. A remote
        # brain cannot attest the identity of a control on this machine.
        if not getattr(session, "same_machine", False):
            return False
        args = cmd.args
        if cmd.verb == "drag" or (cmd.verb in {"hold", "release"} and args.get("key") in {"mouse", "all"}):
            # A focus snapshot is not proof of a held pointer or both ends of a drag.
            return False
        if cmd.verb == "type" and any(c in args["text"] for c in "\r\n\t"):
            return False  # a single approval cannot cover typing that moves focus
        if cmd.verb in {"click", "double"}:
            # The packaged actor acts on the literal posted coordinates.
            point = (int(args["x"]), int(args["y"]))
        elif named is not None:
            frame = session.ring.newest()
            if frame is None:
                return False
            display = session.displays.get(frame.meta.get("display", 0))
            x, y, w, h = (int(named[k]) for k in ("x", "y", "w", "h"))
            point = to_screen(x + w // 2, y + h // 2, frame, display)
        before = await confirmtarget.read_target(point)
        if before is None or not before.control.enabled:
            return False
        if named is not None:
            expected_box = (*to_screen(x, y, frame, display), *to_screen_size(w, h, frame, display))
            if (before.control.role, before.control.name, before.control.bounds) != (
                element_role(named),
                element_name(named),
                expected_box,
            ):
                return False  # the target changed before we could ask about it
        control = before.control
        what = f"{cmd.raw} on {control.role} {control.name!r}"
    elif target := target_of(verdict):
        what = f"{cmd.raw} ({target})"

    if painted:
        # Keep the reason in the same summary the pill draws, not in a separate
        # dialog or only in the safety event that a person might never see.
        what = f"{verdict.reason.rstrip('.')}. {what}"
    await session.label("Waiting for you")
    question = confirmation.Confirmation(
        opened_at=session.clock.now(),
        control=None if before is None else before.control,
        # The packaged client reads the answer off the desktop it acts on, so it can
        # say what input produced it. Anything less than that reading is not an answer
        # to a question about this machine, and row 30 of the audit is that sentence:
        # "A confirmation a person actually answers".
        require="attested" if bound_client else "any",
        confirm_id=key,
    )
    extra: dict[str, Any] = {}
    if bound_client:
        extra["line"] = cmd.raw
        if before is not None:
            extra["binding"] = before.binding(point)
    print(
        f"confirmation: waiting for a reply to {cmd_id} (up to {question.window():.0f} s)", file=sys.stderr, flush=True
    )
    # The turn's clock gets the question and the answer, so the wait a person owned and
    # the wait the product still had after it are two numbers instead of one exclusion.
    turn = getattr(session, "spoken", None)
    if turn is not None:
        turn.mark("question")
    reply = await session.request(
        key,
        "confirm.request",
        question.window(),
        confirm_id=key,
        cmd_id=cmd_id,
        summary=what + (" (held: " + ", ".join(sorted(held)) + ")" if held else ""),
        countdown_s=question.window(),
        **extra,
    )
    if turn is not None:
        turn.mark("answered")
    if isinstance(reply, dict) and reply.get("unavailable") is True:
        await session.label("Working")
        return unavailable("The client could not show an interactive confirmation window.")
    after: confirmtarget.Target | None = None
    positive = reply is True or (isinstance(reply, dict) and reply.get("approved") is True)
    if before is not None and positive:
        after = await confirmtarget.read_target(point)
    approved, why = question.answer(reply, after=None if after is None else after.control)
    if isinstance(reply, dict) and reply.get("evidence") is not None:
        from .answered import read as read_answer

        _, evidence, _ = read_answer(reply)
        if evidence is not None:
            print(f"confirmation: the answer was {evidence.sentence()}", file=sys.stderr, flush=True)
    # What kind of answer this was, told to the gate so the lock it keeps can record
    # how the person answered: an attested desktop click, a remote answer, or nothing.
    # The gate reads these once and clears them (`engine/safety.py`).
    from .answered import verdict as judge

    _, _, kind = judge(reply, confirm_id=key, require=question.require)
    session.last_answer_how = kind
    session.last_confirm_id = key
    if approved and before is not None and after is not None:
        if after.runtime_id != before.runtime_id or after.focus_id != before.focus_id:
            approved, why = False, "the control or focus changed while I was asking"
    if approved and (session.cmd_id != cmd_id or getattr(session, "stopping", False)):
        approved, why = False, "the command stopped waiting for an answer"
    if turn is not None:
        turn.answer = "yes" if approved else "no"
    # When the answer arrived, so the line that goes out is judged on a picture taken
    # after it rather than on the frame the question was built on (server/dispatch.py).
    session.answered_at = session.clock.now() if approved else None
    await session.label("Working")
    if not approved:
        print(f"confirmation not taken: {why}", file=sys.stderr, flush=True)
    return approved
