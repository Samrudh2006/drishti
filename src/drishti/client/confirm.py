"""The Windows client's one-use, non-activating confirmation window."""

from __future__ import annotations

import asyncio
import sys
import time
from contextlib import suppress
from typing import Any

from drishti.engine.confirmtarget import NoConfirmationWindow
from drishti.killswitch import KillSwitch
from drishti.pill.draw import caption_lines, caption_width, decision_boxes, panel_geometry, render, text_width
from drishti.pill.model import PillModel
from drishti.pill.theme import PillTheme
from drishti.pill.win import PillWindow, has_input_desktop


def answer_payload(window: Any, approved: bool, shown_at: float | None) -> dict[str, Any]:
    """The answer and the evidence behind it, in the shape the brain reads.

    A bare `True` says only that a prompt was shown and something said yes. The
    evidence says what input produced it, when, and where - which is what lets the
    brain refuse a yes that nothing attests.
    """
    evidence: dict[str, Any] = dict(getattr(window, "decision", None) or {})
    evidence.setdefault("how", "none")
    evidence.setdefault("attested", False)
    evidence["shown_at"] = shown_at if shown_at is not None else getattr(window, "shown_at", None)
    return {"approved": bool(approved), "evidence": evidence}


class DesktopConfirmation:
    def __init__(self, mode: str, stop: KillSwitch) -> None:
        self.mode = mode
        self.stop = stop

    async def ask(self, data: dict[str, Any]) -> dict[str, Any]:
        if self.stop.stopped:
            return {"approved": False, "evidence": {"how": "none", "attested": False}}
        if sys.platform != "win32" or not has_input_desktop():
            raise NoConfirmationWindow("no interactive desktop")
        deadline = float(data["deadline"])
        summary = data.get("summary")
        if not isinstance(summary, str) or not summary.strip() or not summary.isprintable():
            return {"approved": False, "evidence": {"how": "none", "attested": False}}
        question = "Run this? " + " ".join(summary.split())
        theme = PillTheme()
        model = PillModel().set_mode(self.mode).ask(question, deadline)
        lines = caption_lines(model, theme, time.monotonic())
        # The person must be able to read the whole thing they would approve.
        # Neither an ellipsis nor a single word clipped at the edge is acceptable.
        if " ".join(lines) != question or any(
            text_width(line, theme.size("caption")) > caption_width(theme) for line in lines
        ):
            return {"approved": False, "evidence": {"how": "none", "attested": False}}
        window = PillWindow(theme, interactive=True)
        try:
            window.open()
            # The question opens where the eye is, and can be moved the same way: a
            # question that appeared top centre while the eye sat somewhere else would
            # be a second surface that does not know about the first.
            with suppress(Exception):
                from drishti.client import firstrun

                window.set_place(firstrun.state_dir())
            now = time.monotonic()
            geometry = panel_geometry(model, theme, now)
            window.show(render(model, theme, at=now), geometry)
            window.arm_decision(decision_boxes(model, theme), deadline)
            shown = model.answer_seconds(now)
            while not self.stop.stopped and (now := time.monotonic()) < deadline:
                window.pump()
                if window.answer is not None:
                    approved = window.answer and not self.stop.stopped and time.monotonic() < deadline
                    return answer_payload(window, approved, window.shown_at)
                left = model.answer_seconds(now)
                if left != shown:
                    window.show(render(model, theme, at=now), geometry)
                    shown = left
                await asyncio.sleep(0.02)
        except Exception as exc:
            # No window, no visible question, or no way to take input.
            raise NoConfirmationWindow("the confirmation window could not be shown") from exc
        finally:
            with suppress(Exception):
                window.close()
        # The countdown ran out with nothing pressed: the question was shown and nobody
        # answered, which is a no and carries no evidence of a person.
        return {"approved": False, "evidence": {"how": "none", "attested": False}}
