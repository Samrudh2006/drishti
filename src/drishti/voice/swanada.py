"""The Swanada model, one file per language, and what a person hears while it arrives.

The chain in `drishti/voice/chain.py` routes Telugu and Hindi to Swanada first. That
only works if the weights are on the machine, and the weights are not shipped: one
language is 185,992,342 bytes (186 MB), and Telugu plus Hindi plus English is 558 MB.
A router with no model behind it is worse than no router, because it fails at the
moment a person is talking.

So this module owns the acquisition and the three things a person can be told:

1. The model is missing and there is a network: say the size, download it, say when
   it is ready. Three utterances at most - the start line, one line at the halfway
   mark if the download is still running after thirty seconds, and the ready line.
   The percentage is not read aloud every few percent: the pill shows it.
2. The model is missing and there is no network: say so, and say what still works in
   the language the person is actually speaking. "I can still hear English" is a
   claim about the tier order and it is false for Hindi, so it is not used there.
3. The download dies partway: say where it stopped, that nothing was kept, and what
   to do next. A failure line that leaves a person holding the failure is not
   finished.

The hashes are pinned. For files stored as LFS objects on the hub the LFS oid is the
SHA-256 of the content, which was verified by downloading `heads/te.bin` and hashing
it; for the files that are not LFS-backed (`config.json`, `vocabularies/*.json`,
`heads/adapters.json`) the value is a SHA-256 computed from the downloaded bytes,
because a git blob id is a SHA-1 and pinning one would never match.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any
from pathlib import Path

from drishti.audio.local_speech import models_root

REVISION = "849466cdcac47dcd68c244f3143deb5f257c618b"
REPO = "gnumanth/swanada"

# The largest single file, in bytes, as the hub reports it. Spoken as 186 MB: the
# hash-pinned size, not a rounded guess.
ONE_LANGUAGE_BYTES = 185_992_342

LANGUAGE_NAMES = {"te": "Telugu", "hi": "Hindi", "en": "English"}

# What still works when the Indic model is not there. English keeps the good tier;
# Hindi falls to whisper-small, which is the model that invents words, and saying
# otherwise would be a promise the tier order cannot keep.
STILL_WORKS = {
    "te": "I can still hear English. Telugu needs that model.",
    "hi": "Hindi will still work, but through the weaker model, so I may mishear.",
    "en": "I can still hear English.",
}


class SwanadaUnavailable(RuntimeError):
    """The model cannot be had right now. The message is the sentence for the person."""


@dataclass(frozen=True)
class File:
    remote: str  # path in the hub repository
    name: str  # saved name in the model folder
    size: int
    sha256: str


@dataclass(frozen=True)
class Weights:
    language: str
    files: tuple[File, ...]

    @property
    def total(self) -> int:
        return sum(f.size for f in self.files)


# Telugu, pinned. The model file and the head are LFS objects, so their oid is the
# SHA-256; the vocabulary, config and adapter list are plain git files, so their
# hashes were computed from the downloaded bytes.
_TE = Weights(
    "te",
    (
        File("onnx/swanada_te_ctc_int8.onnx", "swanada_te_ctc_int8.onnx", 185_992_342,
             "913c56011fba79d477c6279b1a75d85fb667d784f3f30f71bc996b9162f2770e"),
        File("heads/te.bin", "te.bin", 527_364,
             "8ac2b24f4d2fbf4ad31c84a7c900e0cf70f91d83eaa77a8b5ecc8c23ad196e4b"),
        File("vocabularies/te_vocab.json", "te_vocab.json", 3_077,
             "f1e555a0bf3ec44e35e5851a4ea4cc130393fee002f9da09099bc382951002e1"),
        File("config.json", "config.json", 2_666,
             "435a8e954e82daf2f0213079a43bc2f16fcfb1d7dd21d54c90861e732652ea74"),
        File("heads/adapters.json", "adapters.json", 27,
             "f855db06ebb6b45e3bcd96ff9d4838f424a83d790607103de7373f546bd03134"),
    ),
)

# Hindi, pinned the same way: the model and the head are LFS objects (oid = SHA-256),
# the vocabulary is a plain file whose hash was computed from the downloaded bytes.
# It shares config.json and heads/adapters.json with Telugu, which is the same content.
_HI = Weights(
    "hi",
    (
        File("onnx/swanada_hi_ctc_int8.onnx", "swanada_hi_ctc_int8.onnx", 185_992_342,
             "5b8fc5ef0536c93ee38c4de70f364944adc3301acae6b54dced10ca89747120f"),
        File("heads/hi.bin", "hi.bin", 527_364,
             "c247b1f25d84d540c1e9cfa1409c55d43b9756a5184ac7b22473e31699bd8801"),
        File("vocabularies/hi_vocab.json", "hi_vocab.json", 3_071,
             "6b67c619367c566dba7498fd9a0be7b9bba8436ee2298e91b510b79f4b9f7a48"),
        File("config.json", "config.json", 2_666,
             "435a8e954e82daf2f0213079a43bc2f16fcfb1d7dd21d54c90861e732652ea74"),
        File("heads/adapters.json", "adapters.json", 27,
             "f855db06ebb6b45e3bcd96ff9d4838f424a83d790607103de7373f546bd03134"),
    ),
)

WEIGHTS = {"te": _TE, "hi": _HI}


def folder(language: str) -> Path:
    return models_root() / f"swanada-{language}"


def installed(language: str) -> bool:
    """Sizes only: every file was hash-checked when it was written.

    A language with no weights has none installed, so this answers False instead
    of raising. The router asks this for every language it detects, and English
    is one of them: `WEIGHTS["en"]` raised KeyError on a real English recording,
    the streaming transcriber swallowed it by design, and the person got no
    transcript and no error at all. `Downloads.request()` already answers the
    same question the same way for a language it has no weights for.
    """
    weights = WEIGHTS.get(language)
    if weights is None:
        return False
    home = folder(language)
    return all((home / f.name).is_file() and (home / f.name).stat().st_size == f.size for f in weights.files)


def size_text(language: str) -> str:
    """A model's size in words a person reads, summed from the weights this build pins.

    It was the literal "186 MB" in three sentences while the page computed its own number
    from `WEIGHTS`: the same fact written twice, which is how the hotkey, the `.bat` and
    the consent each ended up disagreeing with themselves. Below a gigabyte it is whole
    megabytes, truncated rather than rounded - 186,525,476 bytes is "186 MB" and not
    "187 MB", which is the number this project writes everywhere, and a download line
    that rounds up overstates what is about to arrive. Above a gigabyte it is one decimal
    of a gigabyte, because "1.2 GB" is a sentence and "1234567890 bytes" is not.
    """
    total = WEIGHTS[language].total if language in WEIGHTS else 0
    if total >= 1_000_000_000:
        return f"{total / 1_000_000_000:.1f} GB"
    return f"{total // 1_000_000} MB"


def start_line(language: str) -> str:
    name = LANGUAGE_NAMES.get(language, language)
    return f"{name} speech needs a one-time {size_text(language)} model. Downloading it now."


def ready_line(language: str) -> str:
    return f"{LANGUAGE_NAMES.get(language, language)} speech is ready."


def halfway_line(language: str, percent: int = 50) -> str:
    """How far the download is, in the number the caller counted.

    It said "50 percent" as a constant, which is the same defect as the stopped
    sentence's literal 0: a sentence that reports a figure it was never given.
    """
    return f"Still downloading, {max(0, min(100, int(percent)))} percent."


def absent_line(language: str) -> str:
    name = LANGUAGE_NAMES.get(language, language)
    tail = STILL_WORKS.get(language, STILL_WORKS["en"])
    return f"{name} speech needs a one-time {size_text(language)} model and there is no connection to fetch it. {tail}"


def stopped_line(language: str, percent: int) -> str:
    name = LANGUAGE_NAMES.get(language, language)
    tail = STILL_WORKS.get(language, STILL_WORKS["en"])
    return (
        f"The {name} model download stopped at {percent} percent. The half-written file "
        f"is deleted, so the next try starts clean. Say it again and I will retry. {tail}"
    )


def wrong_line(language: str) -> str:
    """The whole file arrived and did not match its checksum.

    A different thing from a dropped connection, and it must not be described as
    one: nothing was half-written, the bytes were complete and wrong, which means
    something between here and the hub changed them.
    """
    name = LANGUAGE_NAMES.get(language, language)
    tail = STILL_WORKS.get(language, STILL_WORKS["en"])
    return (
        f"A file of the {name} model downloaded but did not match its checksum, so it was "
        f"deleted rather than used. Something between here and the hub changed it. Say it "
        f"again and I will retry. {tail}"
    )


def unwired_line(language: str) -> str:
    """There is a network, but this build has nothing that can fetch the model."""
    name = LANGUAGE_NAMES.get(language, language)
    tail = STILL_WORKS.get(language, STILL_WORKS["en"])
    return (
        f"{name} speech needs a one-time {size_text(language)} model and this build cannot download it. {tail}"
    )


def http_stream(remote: str, *, timeout: float = 60.0, chunk: int = 1 << 20) -> Iterator[bytes]:
    """One pinned file's bytes from the hub, for `fetch`.

    The session passed no fetcher before this, so `Downloads.request()` answered
    "this build cannot download it" and Telugu fell through to whisper on every
    utterance. Nothing in the tree could fetch the weights a person needs.
    """
    import httpx

    url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{remote}"
    with httpx.stream("GET", url, follow_redirects=True, timeout=timeout) as response:
        response.raise_for_status()
        yield from response.iter_bytes(chunk)


def _save(chunks: Iterable[bytes], target: Path, size: int, sha256: str) -> bool:
    """Write to a .part beside the target and rename only when the hash matches."""
    digest, got = hashlib.sha256(), 0
    fd, temp = tempfile.mkstemp(prefix=f"{target.name}.", suffix=".part", dir=target.parent)
    part = Path(temp)
    try:
        with os.fdopen(fd, "wb") as handle:
            for chunk in chunks:
                got += len(chunk)
                if got > size:
                    return False
                handle.write(chunk)
                digest.update(chunk)
        if digest.hexdigest() != sha256:
            return False
        part.replace(target)
        return True
    finally:
        part.unlink(missing_ok=True)


def fetch(language: str, *, stream: Callable[[str], Iterator[bytes]] | None = None) -> Path:
    """Download one language's files. A file appears only after its hash matched."""
    weights = WEIGHTS[language]
    home = folder(language)
    try:
        home.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SwanadaUnavailable(f"Cannot create the model folder: {exc.strerror or exc}") from exc
    for item in weights.files:
        target = home / item.name
        if target.is_file() and target.stat().st_size == item.size:
            continue
        if stream is None:
            # There is a network and nothing to fetch with. Saying "there is no
            # connection" here would be a lie about the machine.
            raise SwanadaUnavailable(unwired_line(language))
        # How far it got, counted here rather than reported by the download: the
        # sentence a person hears has to be true, and it said 0 percent whatever
        # had happened.
        got = 0

        def counted(remote: str) -> Iterator[bytes]:
            nonlocal got
            for chunk in stream(remote):
                got += len(chunk)
                yield chunk

        try:
            ok = _save(counted(item.remote), target, item.size, item.sha256)
        except OSError as exc:
            percent = min(99, int(got * 100 / item.size)) if item.size else 0
            raise SwanadaUnavailable(stopped_line(language, percent)) from exc
        if not ok:
            # Complete but wrong is not the same as stopped: nothing was
            # half-written, the bytes were the wrong bytes.
            if got >= item.size:
                raise SwanadaUnavailable(wrong_line(language))
            percent = min(99, int(got * 100 / item.size)) if item.size else 0
            raise SwanadaUnavailable(stopped_line(language, percent))
    return home


def ensure(
    language: str,
    *,
    online: bool = True,
    stream: Callable[[str], Iterator[bytes]] | None = None,
) -> Path:
    """The model folder, downloading it if it can be had, or a sentence saying why not.

    `online` is the caller's answer to "is there a network", so a machine with no
    connection gets the no-connection sentence rather than a download that dies.
    """
    if language not in WEIGHTS:
        raise SwanadaUnavailable(f"There is no {LANGUAGE_NAMES.get(language, language)} speech model yet.")
    if installed(language):
        return folder(language)
    if not online:
        raise SwanadaUnavailable(absent_line(language))
    return fetch(language, stream=stream)


class IndicTier:
    """The router's swanada tier: one model per language, loaded on first use.

    Loading is 0.4-0.9 s and happens on the first utterance in that language, on
    the worker the session transcriber already runs on, not in the audio callback.
    """

    def __init__(self, threads: int = 1) -> None:
        self.threads = threads
        self.models: dict[str, Any] = {}

    def model(self, language: str) -> Any:
        loaded = self.models.get(language)
        if loaded is None:
            import importlib

            engine = importlib.import_module("swanada")
            loaded = engine.Swanada.create(
                language=language,
                model_dir=str(folder(language)),
                num_threads=self.threads,
                tier="studio",
            )
            self.models[language] = loaded
        return loaded

    def __call__(self, pcm: bytes, rate: int, language: str = "") -> str:
        import numpy as np

        lang = language if language in WEIGHTS else "te"
        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
        return str(self.model(lang).transcribe(audio).text or "").strip()


def tier(threads: int = 1) -> IndicTier:
    return IndicTier(threads=threads)
