"""The loop the product is: hold the chord, speak, let go, watch it work.

Three pieces already existed and had never been joined: the Ctrl+Alt+Space hook,
the pill window, and the live session that turns an utterance into a plan. This is
the join, and it is deliberately thin - it owns no drawing, no chord logic and no
planning, only the order the three happen in and what the pill says when one of
them cannot start.

What a person does: hold Ctrl+Alt+Space, talk, let go. The pill appears while they
hold, shows what it heard, then the steps, then done or failed. If the microphone
or the brain cannot be reached the pill says so, because a hotkey that silently
does nothing is the worst version of this.
"""

from __future__ import annotations

import sys
from typing import Any, Callable

__all__ = ["Talk", "run_talk"]


class Talk:
    """One held chord at a time, with the pill telling the truth about each stage.

    Everything it needs is injected, so the whole loop can be driven in a test
    without a keyboard, a microphone or a window.
    """

    def __init__(
        self,
        session: Any,
        painter: Any,
        *,
        mic: Any = None,
        hook: Any = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.session = session
        self.painter = painter
        self.mic = mic
        self.hook = hook
        self.on_error = on_error
        self.started = False
        self.holding = False

    # -- starting ----------------------------------------------------------
    def start(self) -> bool:
        """Open the pill, then the hook. A failure is shown, not printed and lost."""
        if not self.painter.open():
            self._fail("the pill cannot be shown on this machine, so there is nothing to talk to")
            return False
        if self.hook is not None and not self.hook.install():
            self._fail("Ctrl+Alt+Space could not be registered; another program may be using it")
            return False
        self.started = True
        self.painter.paint(self.session.pill.silent())
        return True

    def _fail(self, reason: str) -> None:
        try:
            self.painter.paint(self.session.pill.failed(reason))
        except Exception:
            pass  # a pill that cannot even show an error must not hide the error
        if self.on_error is not None:
            self.on_error(reason)

    # -- the chord ---------------------------------------------------------
    def on_press(self) -> None:
        self.holding = True
        self.session.hold_started()

    def on_release(self) -> None:
        self.holding = False
        finals = self.session.hold_released()
        last = next((t for t in finals if t.final), None)
        if last is None or not last.text:
            # Heard nothing: say so on the pill rather than running an empty turn.
            self.painter.paint(self.session.pill.stopped("I did not catch that"))
            return
        try:
            self.session.run_utterance(last.text, confidence=last.confidence)
        except Exception as exc:  # a brain that is not there must not vanish silently
            self._fail(f"the turn could not run: {type(exc).__name__}: {exc}")

    def on_block(self, pcm: bytes, level: float) -> None:
        if not self.holding:
            return  # nothing held, nothing recorded: the microphone is always on
        self.session.push_audio(pcm)
        self.session.level(level)

    # -- running -----------------------------------------------------------
    def run(self) -> int:  # pragma: no cover - needs a microphone and Windows
        if not self.started and not self.start():
            return 1
        assert self.mic is not None
        try:
            self.mic.run()
        finally:
            if self.hook is not None:
                self.hook.uninstall()
            self.painter.close()
        return 0


def run_talk(*, language: str = "") -> int:  # pragma: no cover - needs Windows
    """Assemble the real pieces and run the loop. Unexecuted on this machine."""
    from .client.hotkey import KeyboardHook, hotkey_for, make_hotkey
    from .indicator import PillPainter
    from .session_build import CannotBuild, PillSay, build, real_pieces
    from .voice.mic import MicPump, open_microphone

    painter = PillPainter()
    if not painter.available():
        print("the pill needs Windows", file=sys.stderr)
        return 1
    say = PillSay()
    try:
        pieces = real_pieces(language=language, say=say)
    except CannotBuild as exc:
        # Nothing to paint into yet: this is the one failure that has to be text.
        print(f"cannot start: {exc}", file=sys.stderr)
        return 1
    pieces.on_paint = painter.paint
    session = build(pieces)
    say.session = session  # from here the download line is painted, not printed
    try:
        source = open_microphone()
    except Exception as exc:
        from drishti.failures import say as failure_say

        session.pill.failed(failure_say("no_microphone", why=str(exc)))
        painter.open()
        painter.paint(session.pill)
        return 1
    pump = MicPump(source, on_block=lambda pcm, level: talk.on_block(pcm, level))
    # The hotkey this person chose, and the sentence when the one they chose could not be
    # had: a combination another program owns is said out loud here rather than leaving
    # them pressing keys that do nothing.
    from drishti import config as config_module

    chosen, hotkey_note = hotkey_for(config_module.load_config())
    if hotkey_note:
        print(hotkey_note, file=sys.stderr, flush=True)
    state = make_hotkey(lambda: talk.on_press(), lambda: talk.on_release(), hotkey=chosen)
    hook = KeyboardHook(state)
    talk = Talk(session, painter, mic=pump, hook=hook, on_error=lambda r: print(r, file=sys.stderr))
    return talk.run()
