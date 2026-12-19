"""Getting audio off the microphone, in the shape the rest of the client wants.

The pill needs one number per block (the RMS, for the waveform) and the
transcriber needs the raw block. Both come from the same read, so there is one
place that opens a device and one place that closes it.

`sounddevice` is the only optional dependency here and it lives behind an extra,
so the client still imports and still reports honestly when no microphone
library is installed. The device itself is a parameter, which is what lets the
pump be tested with scripted audio on a machine with no sound card.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol

from .stream import FRAME_MS, SAMPLE_RATE, rms

BLOCK_MS = FRAME_MS


class MicUnavailable(RuntimeError):
    """There is no microphone to read on this machine."""


class AudioSource(Protocol):
    """Anything that hands back 16-bit mono PCM in whole blocks."""

    def read(self, frames: int) -> bytes: ...

    def close(self) -> None: ...


@dataclass
class MicPump:
    """Reads blocks, measures each one, and hands both on."""

    source: AudioSource
    on_block: Callable[[bytes, float], None]
    sample_rate: int = SAMPLE_RATE
    block_ms: int = BLOCK_MS
    stats: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.stats = {"blocks": 0, "bytes": 0, "silent_blocks": 0, "errors": 0, "peak_rms": 0.0}
        self._closed = False

    @property
    def block_bytes(self) -> int:
        return int(self.sample_rate * self.block_ms / 1000) * 2

    def run_once(self) -> float | None:
        """One block: the level it carried, or None when the read failed."""
        try:
            block = self.source.read(self.block_bytes // 2)
        except Exception:
            self.stats["errors"] += 1
            return None
        if not block:
            self.stats["errors"] += 1
            return None
        level = rms(block) / 32768.0
        self.stats["blocks"] += 1
        self.stats["bytes"] += len(block)
        if level <= 0.0:
            self.stats["silent_blocks"] += 1
        self.stats["peak_rms"] = max(self.stats["peak_rms"], level)
        try:
            self.on_block(block, level)
        except Exception:
            self.stats["errors"] += 1
        return level

    def run(self, stop: threading.Event | None = None, *, seconds: float | None = None) -> int:
        """Read until stopped, or for `seconds`. Returns the number of blocks read."""
        stop = stop or threading.Event()
        deadline = None if seconds is None else time.monotonic() + seconds
        blocks = 0
        while not stop.is_set():
            if deadline is not None and time.monotonic() >= deadline:
                break
            if self.run_once() is None:
                # A device that errors once usually errors every time; stop
                # rather than spin on a dead handle.
                break
            blocks += 1
        return blocks

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.source.close()
        except Exception:
            pass


class SoundDeviceSource:
    """A microphone through `sounddevice`, opened for 16-bit mono at 16 kHz."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, device: int | None = None) -> None:
        try:
            import sounddevice  # type: ignore[import-not-found]
        except Exception as exc:
            raise MicUnavailable(f"sounddevice is not installed: {exc}") from exc
        self._stream = sounddevice.RawInputStream(
            samplerate=sample_rate, channels=1, dtype="int16", blocksize=0, device=device
        )
        self._stream.start()

    def read(self, frames: int) -> bytes:
        data, _overflowed = self._stream.read(frames)
        return bytes(data)

    def close(self) -> None:
        try:
            self._stream.stop()
        finally:
            self._stream.close()



def check_runtime() -> tuple[str, bool]:
    """Prove the Python module and native library load, without recording."""
    try:
        import sounddevice  # type: ignore[import-not-found,import-untyped]

        _, version = sounddevice.get_portaudio_version()
    except (ImportError, OSError) as exc:
        return f"Audio runtime unavailable: {exc}", False
    return f"Audio runtime ready: {version}", True

def open_microphone(sample_rate: int = SAMPLE_RATE, device: int | None = None) -> SoundDeviceSource:
    """The default microphone, or a clear reason why there is none."""
    return SoundDeviceSource(sample_rate=sample_rate, device=device)


def meter(level: float, width: int = 28) -> str:
    """A one-line level bar, for `drishti mic-check` on a machine with a mic."""
    filled = max(0, min(width, int(round(level * width * 4))))
    return "[" + "#" * filled + "." * (width - filled) + f"] {level:.3f}"
