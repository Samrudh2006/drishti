"""Assembling the real loop, and saying what is missing when it cannot be.

`build()` takes its pieces as arguments so the assembly itself is testable: the
order it wires them in, the callbacks it sets, and the way it reports a missing
piece. `real_pieces()` is the Windows half, which constructs the microphone, the
recogniser, the pill and the keyboard hook; it is the only part that cannot run
on this box, and `drishti live --check` is what reports that.
"""

from __future__ import annotations

import queue
import threading
import time
from contextlib import contextmanager
import os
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


class AudioBridge:
    """Runs the session's transcription off the audio callback.

    The PortAudio callback must return before the next block is due, and
    transcribing inside it does not: on one core, with the chain's detection and
    recognition in the callback, reads began failing and MicPump stopped, because
    it stops on the first failed read. So the callback enqueues a block and a
    worker thread does the work. A full queue drops the block and counts it: a
    dropped 20 ms block is a worse transcript, a blocked callback is a dead
    microphone.
    """

    def __init__(self, session: Any, max_blocks: int = 250) -> None:
        self.session = session
        self.blocks: queue.Queue[tuple[bytes, float] | None] = queue.Queue(maxsize=max_blocks)
        self.dropped = 0
        self._worker = threading.Thread(target=self._run, name="drishti-audio", daemon=True)
        self._closed = False

    def start(self) -> "AudioBridge":
        self._worker.start()
        return self

    def on_block(self, pcm: bytes, level: float) -> None:
        """The audio callback: enqueue, never transcribe."""
        try:
            self.blocks.put_nowait((pcm, level))
        except queue.Full:
            self.dropped += 1

    def _run(self) -> None:
        while True:
            item = self.blocks.get()
            if item is None:
                return
            pcm, level = item
            try:
                self.session.push_audio(pcm)
                self.session.level(level)
            except Exception:  # noqa: BLE001 - a worker must never take the mic down
                pass

    def close(self, timeout_s: float = 2.0) -> None:
        """Stop the worker and wait for it, saying so if it will not stop.

        The worker only leaves its `queue.get()` on the sentinel, so a bridge that is
        started and never closed leaves a daemon thread parked for the rest of the
        process - and a daemon thread alive when the interpreter collects is the same
        class of hazard as a server dropped under a live request. Closing twice is a
        no-op rather than a second sentinel, and a worker that does not stop is reported
        instead of waited on for ever.
        """
        if self._closed:
            return
        self._closed = True
        deadline = time.monotonic() + timeout_s
        # The sentinel has to get in even when the queue is full. `put_nowait` raises Full
        # there and the sentinel is lost, which leaves the worker parked for ever with
        # blocks still queued - the same leak this class exists to remove, and one a test
        # caught: a bridge with a full queue was closed and its worker was still running
        # after the test. Waiting for room is bounded by the same deadline as the join, so
        # a worker that never drains is reported rather than hung on.
        try:
            self.blocks.put(None, timeout=max(0.0, deadline - time.monotonic()))
        except queue.Full:
            pass
        self._worker.join(max(0.0, deadline - time.monotonic()))
        if self._worker.is_alive():
            print(
                f"[voice] the transcription worker was still running {timeout_s:.1f}s after close",
                flush=True,
            )


class PillSay:
    """Puts a download sentence on the pill, once the session exists to paint.

    `real_pieces()` is built before the session, and the sentence can arrive on a
    download worker at any time after that, so the caller holds one of these and
    hands it the session as soon as `build()` returns. Before that it prints: a
    sentence that is only ever printed is not said to the person, and this is the
    seam where that changes.
    """

    def __init__(self, fallback: Callable[[str], None] | None = None) -> None:
        self.session: Any = None
        self._fallback = fallback or (lambda line: print(f"[voice] {line}", flush=True))

    def __call__(self, line: str) -> None:
        session = self.session
        if session is None:
            self._fallback(line)
            return
        try:
            session.pill.say(line)
            session.paint()
        except Exception:  # noqa: BLE001 - a sentence must never take the session down
            self._fallback(line)


@dataclass
class Pieces:
    """Everything the loop needs, as objects rather than imports."""

    transcriber: StreamingTranscriber
    run_goal: Callable[..., dict[str, Any]]
    on_paint: Callable[[Any], None] | None = None
    on_level: Callable[[float], None] | None = None
    say: Callable[[str], None] | None = None
    # What answers a question about the screen (`screenanswer`), or None on a machine
    # with no local vision model. A callable, so the loop that uses it does not have to
    # know whether an answer is a model call or a sentence saying there is none.
    answer: Callable[[str], str] | None = None


@contextmanager
def audio_bridge(session: Any, timeout_s: float = 2.0) -> Any:
    """The transcription worker for one session, closed however the block ends.

    The bridge is a thread, so whoever starts it has to stop it: the run that builds it
    closes it in a `finally`, and this is that `finally` written once. A bridge started
    and dropped leaves a daemon parked in `queue.get()` for the rest of the process.
    """
    bridge = AudioBridge(session).start()
    try:
        yield bridge
    finally:
        bridge.close(timeout_s)


def build(pieces: Pieces) -> LiveSession:
    """Wire the pieces into one session. No Windows, no devices, no imports."""
    return LiveSession(
        transcriber=pieces.transcriber,
        run_goal=pieces.run_goal,
        on_paint=pieces.on_paint,
        answer=pieces.answer,
    )


def require_ready() -> None:
    """Refuse to assemble on a machine that is missing a piece, with the list."""
    gaps = missing()
    if gaps:
        raise CannotBuild([piece.line() for piece in gaps])


def real_pieces(
    *, language: str = "", say: Callable[[str], None] | None = None
) -> Pieces:  # pragma: no cover - needs Windows
    """The real microphone, recogniser, pill and runner. Unexecuted on this box."""
    from .pluggable import make_stt_backend
    from .voice.stream import EnergyVad

    require_ready()
    backend: Any = make_stt_backend()
    if chain_enabled():
        backend = _chain_backend(backend, say=say)
    transcriber = StreamingTranscriber(backend, vad=EnergyVad(), language=language)
    return Pieces(
        transcriber=transcriber,
        run_goal=lambda goal, language="": {"ok": False, "summary": f"no runner wired for {goal}", "steps": 0},
        on_paint=None,
        on_level=None,
        answer=_screen_answer,
    )


def _screen_answer(question: str) -> str:
    """Answer a question about the screen with the model this machine has, or say why not.

    Built on the first question rather than at start-up: the probe reads a local server
    over HTTP, and a hold of the talk key should not wait on it. Every answer is one
    sentence - the model's, or the one that names the missing piece - so the loop has
    nothing to interpret.
    """
    from . import screenanswer

    built: list[Any] = []

    def answer(asked: str) -> str:
        if not built:
            built.append(screenanswer.for_this_machine())
        return screenanswer.answer_now(built[0], asked)

    return answer(question)


def _say(line: str) -> None:
    """The last resort: no pill to paint, so the line goes to the console."""
    print(f"[voice] {line}", flush=True)


def _detector(backend: Any) -> Callable[[bytes, int], tuple[str, float]]:
    """faster-whisper's own detector, on the model the English tier already holds.

    Sharing the instance matters: a second whisper-small would be another ~500 MB.
    """

    def detect(pcm: bytes, rate: int) -> tuple[str, float]:
        import numpy as np

        model = backend._load()
        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
        language, probability, _ = model.detect_language(audio)
        return str(language), float(probability)

    return detect


def chain_enabled(environ: dict[str, str] | None = None) -> bool:
    """Whether the session routes by language. On, unless DRISHTI_STT_CHAIN=0.

    It sat behind DRISHTI_STT_CHAIN=1 until the Telugu tier had been measured on
    real Telugu audio, and it has been (evals/stt/RESULTS.md: WER 0.114 for the
    Swanada Telugu model against 0.87-0.96 for whisper-small on the same clips).
    Telugu now takes the tier that can hear it without anyone setting a variable.
    DRISHTI_STT_CHAIN=0 is the opt-out, for a machine that wants one backend and
    no language routing.
    """
    env = os.environ if environ is None else environ
    return env.get("DRISHTI_STT_CHAIN", "1") != "0"


def _chain_backend(whisper: Any, say: Callable[[str], None] | None = None) -> Any:
    """The chain: Swanada first for Telugu, whisper for English and Hindi.

    On by default (`chain_enabled`); DRISHTI_STT_CHAIN=0 builds the single
    backend instead. The download worker gets `swanada.http_stream`, so a model
    that is not on disk is fetched on the first utterance in that language
    instead of the tier answering "this build cannot download it".
    """
    from .voice import swanada as indic
    from .voice.chain import ChainBackend, Router
    from .voice.models import Downloads

    def whisper_tier(pcm: bytes, rate: int, language: str) -> str:
        # Chain calls a tier as fn(pcm, rate, language); WhisperSTT's own method is
        # transcribe(pcm, sample_rate, *, final, language), so the object is not
        # callable as a tier. Measured: English returned no transcript at all with
        # "TypeError: 'WhisperSTT' object is not callable".
        return str(whisper.transcribe(pcm, rate, final=True, language=language or ""))

    downloads = Downloads(say=say or _say, stream=indic.http_stream)
    _prefetch(downloads)
    return ChainBackend(
        Router(
            {"swanada": indic.tier(), "whisper": whisper_tier},
            detector=_detector(whisper),
            timeouts_s={"swanada": 20.0, "whisper": 60.0},
            downloads=downloads,
        )
    )


def _prefetch(downloads: Any) -> None:
    """Start the Indic model before the first utterance, not during it.

    Measured on a fresh machine: the first Telugu utterance otherwise goes to
    whisper-small, which took 31 s and returned invented words. `DRISHTI_PREFETCH`
    names the language (empty turns it off) and `DRISHTI_METERED=1` skips the fetch
    on a metered connection, which is the one case where 186 MB unasked is rude.
    """
    language = os.environ.get("DRISHTI_PREFETCH", "te").strip()
    if not language or os.environ.get("DRISHTI_METERED") == "1":
        return
    downloads.request(language)


def run_real(*, language: str = "") -> int:  # pragma: no cover - needs Windows
    """The whole thing, on a machine that has the pieces."""
    from .client.hotkey import KeyboardHook, hotkey_for, make_hotkey
    from .voice.mic import MicPump, open_microphone

    pieces = real_pieces(language=language)
    session = build(pieces)
    source = open_microphone()

    def on_release() -> None:
        finals = session.hold_released()
        last = next((t for t in finals if t.final), None)
        if last is not None and last.text:
            session.run_utterance(last.text, confidence=last.confidence)

    def on_press() -> None:
        session.hold_started()

    from drishti import config as config_module

    import sys as _sys

    chosen, hotkey_note = hotkey_for(config_module.load_config())
    if hotkey_note:
        print(hotkey_note, file=_sys.stderr, flush=True)
    state = make_hotkey(on_press, on_release, hotkey=chosen)
    # Transcription runs on the bridge's worker, never in the audio callback. The bridge
    # is closed with everything else: a worker left behind is a daemon thread parked in
    # `queue.get()` for the rest of the process, alive when the interpreter collects.
    with audio_bridge(session) as bridge:
        pump = MicPump(source, on_block=bridge.on_block)
        hook = KeyboardHook(state)
        if not hook.install():
            raise CannotBuild(["the keyboard hook could not be installed"])
        try:
            pump.run()
        finally:
            hook.uninstall()
            pump.close()
    return 0
