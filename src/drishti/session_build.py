"""Assembling the real loop, and saying what is missing when it cannot be.

`build()` takes its pieces as arguments so the assembly itself is testable: the
order it wires them in, the callbacks it sets, and the way it reports a missing
piece. `real_pieces()` is the Windows half, which constructs the microphone, the
recogniser, the pill and the keyboard hook; it is the only part that cannot run
on this box, and `drishti live --check` is what reports that.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .live import LiveSession
from .readiness import missing
from .voice.stream import StreamingTranscriber


class CannotBuild(RuntimeError):
    """The loop cannot be assembled on this machine, with the reasons listed."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons) or "no reason given")
        self.reasons = reasons


@dataclass
class Pieces:
    """Everything the loop needs, as objects rather than imports."""

    transcriber: StreamingTranscriber
    run_goal: Callable[[str], dict[str, Any]]
    on_paint: Callable[[Any], None] | None = None
    on_level: Callable[[float], None] | None = None


def build(pieces: Pieces) -> LiveSession:
    """Wire the pieces into one session. No Windows, no devices, no imports."""
    return LiveSession(
        transcriber=pieces.transcriber,
        run_goal=pieces.run_goal,
        on_paint=pieces.on_paint,
    )


def require_ready() -> None:
    """Refuse to assemble on a machine that is missing a piece, with the list."""
    gaps = missing()
    if gaps:
        raise CannotBuild([piece.line() for piece in gaps])


def real_pieces(*, language: str = "") -> Pieces:  # pragma: no cover - needs Windows
    """The real microphone, recogniser, pill and runner. Unexecuted on this box."""
    from .pluggable import make_stt_backend
    from .voice.stream import EnergyVad

    require_ready()
    backend = make_stt_backend()
    transcriber = StreamingTranscriber(backend, vad=EnergyVad(), language=language)
    return Pieces(
        transcriber=transcriber,
        run_goal=lambda goal: {"ok": False, "summary": f"no runner wired for {goal}", "steps": 0},
        on_paint=None,
        on_level=None,
    )


def run_real(*, language: str = "") -> int:  # pragma: no cover - needs Windows
    """The whole thing, on a machine that has the pieces."""
    from .client.hotkey import KeyboardHook, make_hotkey
    from .voice.mic import MicPump, open_microphone

    pieces = real_pieces(language=language)
    session = build(pieces)
    source = open_microphone()

    def on_block(pcm: bytes, level: float) -> None:
        session.push_audio(pcm)
        session.level(level)

    pump = MicPump(source, on_block=on_block)

    def on_release() -> None:
        finals = session.hold_released()
        last = next((t for t in finals if t.final), None)
        if last is not None and last.text:
            session.run_utterance(last.text, confidence=last.confidence)

    def on_press() -> None:
        session.hold_started()

    state = make_hotkey(on_press, on_release)
    hook = KeyboardHook(state)
    if not hook.install():
        raise CannotBuild(["the keyboard hook could not be installed"])
    try:
        pump.run()
    finally:
        hook.uninstall()
        pump.close()
    return 0
