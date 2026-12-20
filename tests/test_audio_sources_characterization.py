"""What the vendored audio sources do today, before we own them.

The preparation for porting `src/vendored/audio/sources.py`: WAV reading and
writing, resampling and the two chunk sources. The microphone needs hardware
and the `voice` extra, so only its refusal is pinned here.

MODULE names the module once, so the same file runs against the vendored one
today and against ours after the move.
"""

from __future__ import annotations

import array
import asyncio
import importlib
import wave
from pathlib import Path

import pytest

MODULE = "drishti.audio.sources"

sources = importlib.import_module(MODULE)


def write(path: Path, samples: list[int], rate: int = 16000, channels: int = 1) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(array.array("h", samples).tobytes())
    return path


def test_a_mono_wav_reads_back_its_bytes_and_rate(tmp_path: Path) -> None:
    path = write(tmp_path / "a.wav", [1, -2, 3, -4], rate=16000)
    pcm, rate = sources.read_wav(path)
    assert rate == 16000
    assert array.array("h", pcm).tolist() == [1, -2, 3, -4]


def test_a_stereo_wav_is_downmixed_to_the_average_of_its_channels(tmp_path: Path) -> None:
    path = write(tmp_path / "s.wav", [10, 20, -10, -20, 5, 6], rate=44100, channels=2)
    pcm, rate = sources.read_wav(path)
    assert rate == 44100
    assert array.array("h", pcm).tolist() == [15, -15, 5]


def test_a_wav_that_is_not_sixteen_bit_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "b.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(8000)
        w.writeframes(b"\x00\x01\x02")
    with pytest.raises(ValueError, match="only 16-bit PCM WAV is supported"):
        sources.read_wav(path)


def test_a_wav_that_ends_early_is_refused(tmp_path: Path) -> None:
    path = write(tmp_path / "t.wav", [1, 2, 3, 4])
    raw = path.read_bytes()
    path.write_bytes(raw[:-2])  # drop one whole sample from the data chunk
    with pytest.raises(ValueError, match="truncated PCM WAV"):
        sources.read_wav(path)


def test_writing_a_wav_round_trips_through_the_reader(tmp_path: Path) -> None:
    pcm = array.array("h", [7, -8, 9]).tobytes()
    path = tmp_path / "out.wav"
    sources.write_wav(path, pcm, 24000)
    assert sources.read_wav(path) == (pcm, 24000)


def test_writing_refuses_a_bad_rate_and_half_a_sample(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="WAV sample rate must be positive"):
        sources.write_wav(tmp_path / "x.wav", b"\x00\x00", 0)
    with pytest.raises(ValueError, match="PCM16 audio must contain whole samples"):
        sources.write_wav(tmp_path / "y.wav", b"\x00\x00\x00", 16000)


def test_resampling_to_the_same_rate_is_the_same_bytes() -> None:
    pcm = array.array("h", [1, 2, 3]).tobytes()
    assert sources.resample(pcm, 16000, 16000) is pcm


def test_resampling_down_by_a_whole_factor_keeps_every_nth_sample() -> None:
    pcm = array.array("h", [0, 1, 2, 3, 4, 5, 6, 7, 8]).tobytes()
    assert array.array("h", sources.resample(pcm, 48000, 16000)).tolist() == [0, 3, 6]


def test_resampling_24k_to_16k_keeps_the_first_and_averages_the_pair() -> None:
    """Six samples in, four out: each triple yields its first sample and the
    midpoint of the other two, so a trailing pair still contributes."""
    pcm = array.array("h", [0, 10, 20, 30, 40, 50]).tobytes()
    assert array.array("h", sources.resample(pcm, 24000, 16000)).tolist() == [0, 15, 30, 45]


def test_resampling_by_a_fraction_interpolates_linearly() -> None:
    pcm = array.array("h", [0, 100, 200, 300]).tobytes()
    got = array.array("h", sources.resample(pcm, 4, 8)).tolist()
    assert got == [0, 50, 100, 150, 200, 250, 300, 300]


def test_wav_chunks_cuts_the_file_into_thirty_millisecond_pieces(tmp_path: Path) -> None:
    path = write(tmp_path / "c.wav", list(range(480)), rate=16000)  # 30 ms at 16 kHz

    async def collect() -> list[tuple[int, int]]:
        return [(len(pcm), rate) async for pcm, rate in sources.wav_chunks(path, realtime=False)]

    assert asyncio.run(collect()) == [(960, 16000)] * 1


def test_wav_chunks_pads_the_last_piece_to_what_is_left(tmp_path: Path) -> None:
    path = write(tmp_path / "d.wav", list(range(720)), rate=16000)  # 45 ms

    async def collect() -> list[int]:
        return [len(pcm) async for pcm, _ in sources.wav_chunks(path, realtime=False)]

    assert asyncio.run(collect()) == [960, 480]


def test_a_missing_wav_keeps_the_path_the_user_gave(tmp_path: Path) -> None:
    missing = tmp_path / "nope.wav"

    async def first() -> object:
        return await sources.wav_chunks(missing, realtime=False).__anext__()

    with pytest.raises(FileNotFoundError) as caught:
        asyncio.run(first())
    assert caught.value.filename == str(missing)


def test_the_microphone_says_what_it_needs_when_the_extra_is_missing() -> None:
    try:
        import sounddevice  # noqa: F401
    except ImportError:
        with pytest.raises(RuntimeError, match="live mic needs the voice extra"):
            asyncio.run(sources.mic_chunks().__anext__())
    except OSError:
        # The package is installed and the system library it loads is not: sounddevice
        # raises OSError out of its CFFI load at import, which the ImportError handler
        # above did not catch. A machine without PortAudio is a machine without a
        # microphone library, and it still has to hear a sentence rather than a traceback.
        with pytest.raises(RuntimeError, match="live mic needs PortAudio"):
            asyncio.run(sources.mic_chunks().__anext__())
    else:  # pragma: no cover - only where the extra and its library are installed
        pytest.skip("sounddevice and PortAudio are both here; the refusal cannot be exercised")


def test_the_chunk_length_constant_is_thirty_milliseconds() -> None:
    assert sources.CHUNK_MS == 30
