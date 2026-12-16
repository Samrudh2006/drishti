"""The microphone pump: one read, two consumers (the waveform and the transcriber)."""

from __future__ import annotations

import math
import struct
import sys

import pytest

from drishti.pill.model import PillModel
from drishti.voice.mic import MicPump, MicUnavailable, meter, open_microphone


def tone_block(ms: int = 20, amplitude: int = 8000, sample_rate: int = 16000) -> bytes:
    count = int(sample_rate * ms / 1000)
    return b"".join(
        struct.pack("<h", int(amplitude * math.sin(2 * math.pi * 220 * i / sample_rate))) for i in range(count)
    )


class FakeSource:
    def __init__(self, blocks: list[bytes]) -> None:
        self.blocks = list(blocks)
        self.closed = False
        self.reads = 0

    def read(self, frames: int) -> bytes:
        self.reads += 1
        if not self.blocks:
            raise RuntimeError("device gone")
        return self.blocks.pop(0)

    def close(self) -> None:
        self.closed = True


def test_a_block_reaches_both_consumers() -> None:
    seen: list[tuple[int, float]] = []
    pump = MicPump(FakeSource([tone_block()]), on_block=lambda pcm, level: seen.append((len(pcm), level)))
    level = pump.run_once()
    assert level is not None and level > 0.1
    assert seen and seen[0][0] == len(tone_block())
    assert pump.stats["blocks"] == 1


def test_a_silent_block_is_counted_as_silent() -> None:
    pump = MicPump(FakeSource([b"\x00\x00" * 320]), on_block=lambda pcm, level: None)
    assert pump.run_once() == 0.0
    assert pump.stats["silent_blocks"] == 1


def test_a_dead_device_stops_the_pump_instead_of_spinning() -> None:
    pump = MicPump(FakeSource([]), on_block=lambda pcm, level: None)
    assert pump.run_once() is None
    assert pump.run() == 0
    assert pump.stats["errors"] >= 1


def test_run_reads_until_the_source_fails() -> None:
    pump = MicPump(FakeSource([tone_block(), tone_block(), tone_block()]), on_block=lambda pcm, level: None)
    assert pump.run() == 3
    assert pump.stats["blocks"] == 3


def test_a_failing_consumer_does_not_kill_the_pump() -> None:
    def explode(pcm: bytes, level: float) -> None:
        raise RuntimeError("pill gone")

    pump = MicPump(FakeSource([tone_block()]), on_block=explode)
    assert pump.run_once() is not None
    assert pump.stats["errors"] == 1


def test_close_is_idempotent_and_closes_the_source() -> None:
    source = FakeSource([])
    pump = MicPump(source, on_block=lambda pcm, level: None)
    pump.close()
    pump.close()
    assert source.closed is True


def test_the_peak_is_remembered() -> None:
    pump = MicPump(FakeSource([tone_block(amplitude=3000), tone_block(amplitude=12000)]), on_block=lambda pcm, l: None)
    pump.run()
    assert pump.stats["peak_rms"] > 0.2


def test_the_level_drives_the_pill_waveform() -> None:
    model = PillModel().listening()
    pump = MicPump(FakeSource([tone_block()] * 3), on_block=lambda pcm, level: model.level(level))
    pump.run()
    assert not model.is_still()


def test_silence_leaves_the_waveform_still() -> None:
    model = PillModel().listening()
    pump = MicPump(FakeSource([b"\x00\x00" * 320] * 3), on_block=lambda pcm, level: model.level(level))
    pump.run()
    assert model.is_still()


def test_the_block_size_is_twenty_milliseconds_of_sixteen_bit_audio() -> None:
    pump = MicPump(FakeSource([]), on_block=lambda pcm, l: None)
    assert pump.block_bytes == 640


def test_without_sounddevice_it_says_so() -> None:
    if "sounddevice" in sys.modules:
        pytest.skip("sounddevice is installed here")
    with pytest.raises(MicUnavailable, match="sounddevice"):
        open_microphone()


def test_the_meter_draws_a_bar() -> None:
    assert meter(0.0).startswith("[")
    assert "#" in meter(0.5)
    assert meter(1.0).count("#") > meter(0.2).count("#")
