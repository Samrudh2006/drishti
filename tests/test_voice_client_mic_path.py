"""The product's own voice path, driven with a Telugu clip instead of a microphone.

Nothing in this repo has ever carried a spoken sentence from the client to a
transcript. The Windows installer job proves the frozen *brain* transcribes a file
(`drishti run --voice-file`), and it proves the chord reaches the *client*, but a
runner has no microphone, so the two halves have never been joined. This test joins
them: a real FLEURS Telugu clip is read through the microphone's own pump
(`MicPump` over a WAV source), and the blocks travel in the frames the shipped
client writes.

Two tests here, and the second is the one that decides whether voice works on a
machine that has just been installed:

* `test_the_client_writes_the_frames_the_brain_reads` - the client's own
  `Client.audio` / `Client.audio_end` produce the bytes this test drives, so what is
  measured below is the shipped wire format and not a copy of it.
* `test_a_telugu_clip_becomes_a_telugu_transcript` - the clip, the pump, the socket
  and the brain, with a config the way a fresh install has one. It is asserted on the
  transcript, so a build that refuses to listen fails here with the sentence it said.

The model is the one the product ships with: swanada's Telugu tier, 186 MB, fetched
by `drishti speech-model install swanada:te` and stored under `DRISHTI_MODELS_DIR`.
The clips come from `evals/stt/fetch_fleurs.py`, the same pinned files the installer
job fetches. A machine without either skips with the reason in the skip line, because
a skip that reads as a pass is the failure this project keeps finding.
"""

from __future__ import annotations

import asyncio
import json
import os
import struct
import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drishti.client.app import AUDIO_KIND, FRAME_HEADER, Client
from drishti.config import DEFAULT_BASE_URLS, Config
from drishti.harness import Harness
from drishti.server import Hub
from drishti.voice.mic import MicPump

pytestmark = pytest.mark.network

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "evals" / "stt" / "manifest.json"


def clip() -> tuple[Path, str]:
    """The first pinned Telugu clip and the words it says, or a skip that names both ways."""
    folder = Path(os.environ.get("DRISHTI_TE_CLIPS", ROOT / "fleurs" / "audio"))
    items = json.loads(MANIFEST.read_text(encoding="utf-8"))["languages"]["te_in"]["items"]
    for item in items:
        path = folder / Path(item["file"]).name
        if path.is_file():
            return path, str(item["transcription"])
    raise pytest.skip(
        f"no Telugu clip in {folder}: fetch the pinned ones with "
        f"`python evals/stt/fetch_fleurs.py --out fleurs --language te_in` "
        f"or point DRISHTI_TE_CLIPS at a folder that holds them"
    )


def telugu_model() -> None:
    """Skip, naming the command, when this machine has no Telugu model to hear with."""
    from drishti.voice import swanada

    if not swanada.installed("te"):
        raise pytest.skip(
            f"the Telugu model is not in {swanada.folder('te')}: fetch it with "
            f"`drishti speech-model install swanada:te` (186 MB), or set DRISHTI_MODELS_DIR"
        )


def pcm_of(path: Path, *, seconds: float = 12.0) -> bytes:
    """The clip as the microphone would hand it over: 16-bit little-endian PCM."""
    with wave.open(str(path)) as wav:
        assert wav.getframerate() == 16_000, f"{path} is {wav.getframerate()} Hz, not the mic's 16 kHz"
        assert wav.getsampwidth() == 2, f"{path} is not 16-bit PCM"
        assert wav.getnchannels() == 1, f"{path} is not mono"
        frames = min(wav.getnframes(), int(wav.getframerate() * seconds))
        return wav.readframes(frames)


class WavSource:
    """A microphone that reads a recording. Same `read(n)` a sound device offers."""

    def __init__(self, pcm: bytes) -> None:
        self._pcm = pcm
        self._at = 0

    def read(self, frames: int) -> bytes:
        start, end = self._at * 2, (self._at + frames) * 2
        self._at += frames
        return self._pcm[start:end]


def through_the_mic(pcm: bytes) -> list[bytes]:
    """The blocks the microphone path produces for this audio, in order."""
    blocks: list[bytes] = []
    pump = MicPump(source=WavSource(pcm), on_block=lambda block, _level: blocks.append(block))
    while True:
        if pump.run_once() is None:
            return blocks


class Recorder:
    """A socket that keeps what the client wrote, in order."""

    def __init__(self) -> None:
        self.sent: list[Any] = []

    async def send(self, message: Any) -> None:
        self.sent.append(message)


def a_client_writing_to(recorder: Recorder) -> SimpleNamespace:
    """Just enough of a `Client` for its own audio methods to run unbound.

    The point is that the frames come from `Client.audio` and `Client.audio_end`,
    not from a copy of them: a stand-in that agrees with itself proves nothing about
    the shipped client.
    """
    self = SimpleNamespace(_ws=recorder, _seq=0, report=SimpleNamespace(audio_blocks=0))
    # The client's own `send`, bound to this object: `audio_end` goes through it.
    self.send = Client.send.__get__(self, SimpleNamespace)
    return self


def test_the_client_writes_the_frames_the_brain_reads() -> None:
    """The shipped client's audio frames are the ones this test drives."""
    pcm = pcm_of(clip()[0], seconds=0.1)
    recorder = Recorder()
    mine = a_client_writing_to(recorder)

    async def write() -> None:
        await Client.audio(mine, pcm, captured=1.0)
        await Client.audio_end(mine)

    asyncio.run(write())
    block, end = recorder.sent
    kind, stamp, seq = struct.unpack_from(FRAME_HEADER, block)
    assert (kind, stamp, seq) == (AUDIO_KIND, 1.0, 1), (kind, stamp, seq)
    assert block[len(struct.pack(FRAME_HEADER, 0, 0.0, 0)) :] == pcm, "the client dropped or reordered the audio"
    assert json.loads(end)["type"] == "input.audio.end", end
    assert mine.report.audio_blocks == 1


def no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """No key for any vendor, whatever another test in this process left in the environment.

    `tests/test_stt_prompt.py` writes OPENAI_API_KEY with `os.environ` rather than
    monkeypatch, so it outlives its own file. Without this, a test that runs after it
    measures "a key is set and the network is not", not the config a fresh install has.
    """
    for names in Config().key_envs.values():
        for name in names:
            monkeypatch.delenv(name, raising=False)


def brain(tmp_path: Path, **extra: Any) -> Hub:
    urls = dict(DEFAULT_BASE_URLS)
    config = Config(
        provider="fake:demo",
        decider="fake",
        data_dir=str(tmp_path),
        stt_language="te",
        base_urls=urls,
        **extra,
    )
    return Hub(config)


def drive(hub: Hub, blocks: list[bytes]) -> Any:
    """Open the session, send the blocks the way the client sends them, read back."""

    async def run() -> Any:
        from websockets.asyncio.server import serve

        async with serve(hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
            port = server.sockets[0].getsockname()[1]
            harness = Harness(f"ws://127.0.0.1:{port}/v1/session", mode="dry-run")
            await harness.open()
            try:
                await harness.frame()
                for block in blocks:
                    await harness.audio(block)
                await harness.audio_end()
                await harness.pump(
                    seconds=90.0,
                    stop_when=lambda r: bool(r.tasks) or bool(r.errors),
                )
            finally:
                await harness.close()
            return harness.result

    return asyncio.run(run())


def spoken_by_the_person(result: Any) -> str:
    """Everything the brain said or started, as one string to read a transcript out of."""
    said = " ".join(result.said)
    titles = " ".join(str(task.get("title", "")) for task in result.tasks)
    return f"{said} {titles}".strip()


def test_a_telugu_clip_becomes_a_telugu_transcript(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A fresh install, no key: the clip goes in, Telugu script comes back.

    The config is the one a person is given by default - a hosted recogniser and no
    key for it - because "it works when I set stt by hand" is not the question the
    launch rests on. What is asserted is the transcript: a build that refuses to
    listen fails here, in the sentence it said, instead of passing on an exit code.
    """
    telugu_model()
    no_keys(monkeypatch)
    path, expected = clip()
    result = drive(brain(tmp_path), through_the_mic(pcm_of(path)))
    heard = spoken_by_the_person(result)
    assert heard, f"nothing was said and nothing started: {result.states}"
    letters = [ch for ch in heard if "\u0c00" <= ch <= "\u0c7f"]
    assert letters, f"the clip says Telugu and nothing came back in Telugu script: {heard!r}"
    # A transcript, not a translation and not a plausible sentence: the words the
    # clip actually says have to be in it. One word in three, because a recogniser
    # on 12 seconds of a 10-second clip will not reproduce every word.
    words = [word for word in expected.split() if word]
    found = sum(1 for word in words if word in heard)
    assert found >= len(words) // 3, f"{found} of {len(words)} words of the clip came back: {heard!r}"
    assert not result.errors, f"the brain reported an error over a clip it could hear: {result.errors}"


def test_the_same_clip_when_the_telugu_tier_is_named(tmp_path: Path) -> None:
    """The same clip, the same path, with `stt = swanada:te`: this is what the
    recogniser does when it is asked for by name.

    It separates two questions that the test above cannot: whether the on-device
    Telugu tier works through the client's path at all, and whether a machine that
    has the tier is allowed to use it without being told.
    """
    telugu_model()
    path, expected = clip()
    result = drive(brain(tmp_path, stt="swanada:te"), through_the_mic(pcm_of(path)))
    heard = spoken_by_the_person(result)
    letters = [ch for ch in heard if "\u0c00" <= ch <= "\u0c7f"]
    assert letters, f"the tier was named and still no Telugu script came back: {heard!r}"
    words = [word for word in expected.split() if word]
    found = sum(1 for word in words if word in heard)
    assert found >= len(words) // 3, f"{found} of {len(words)} words came back: {heard!r}"
