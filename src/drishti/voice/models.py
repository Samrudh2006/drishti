"""The Indic model, fetched in the background, announced once, and never blocking.

A person who speaks Telugu for the first time meets this: the model is 186 MB and
it is not on the machine. The three ways that can go are all sentences, and each is
said once - the first utterance in that language, not every one:

* the fetch starts: the start line names the size and says it is downloading, and
  the utterance that triggered it is transcribed by the weaker tier meanwhile;
* it lands and the hash matched: the ready line, and the next utterance in that
  language uses the better model. Nothing already said is re-transcribed and
  nothing claims the earlier transcription was fine;
* it fails: the failure sentence, once. A person told once that the model could
  not be fetched does not need to hear it on every utterance, so there is no retry
  loop - only an explicit ask (`request(..., again=True)`) or a restart tries again.

The fetch runs on a worker thread, never on the audio path: a first utterance that
waits a minute is worse than a worse transcription, and on a slow connection that
is the failure a person would actually meet.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Iterator

from . import swanada

ABSENT = "absent"
DOWNLOADING = "downloading"
READY = "ready"
FAILED = "failed"


@dataclass
class Language:
    """What is known about one language's model in this session."""

    state: str = ABSENT
    announced: bool = False  # the start line has been said
    said: bool = False  # the outcome has been said
    started: float = 0.0
    checked: float = 0.0  # when the disk was last asked whether the model is there


@dataclass
class Downloads:
    """The models this session has asked for, and the sentences it has said."""

    say: Callable[[str], None]
    stream: Callable[[str], Iterator[bytes]] | None = None
    languages: dict[str, Language] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _workers: list[threading.Thread] = field(default_factory=list)

    # How often an absent model is looked for again, in seconds. `status` is asked
    # on every utterance, and `installed` is five stats; once a model is ready the
    # answer is cached for good (the worker sets it, and a file that is there does
    # not stop being there), so the steady state costs nothing.
    recheck_seconds: float = 5.0

    def status(self, language: str) -> str:
        """For the pill and for the router: absent, downloading, ready or failed.

        Cheap by construction: a ready model is answered from memory, and an absent
        one is only looked for again every `recheck_seconds`, so the router's
        per-utterance question is not five disk stats per utterance.
        """
        now = time.monotonic()
        with self._lock:
            known = self.languages.setdefault(language, Language())
            if known.state in (DOWNLOADING, READY):
                return known.state
            if known.state == ABSENT and known.checked and now - known.checked < self.recheck_seconds:
                return known.state
        found = swanada.installed(language)
        with self._lock:
            known = self.languages.setdefault(language, Language())
            known.checked = now
            if found:
                known.state = READY
            return known.state if not found else READY

    def ready(self, language: str) -> bool:
        """Whether the better tier can be used for this language right now."""
        return self.status(language) == READY

    def request(self, language: str, *, again: bool = False) -> str:
        """Ask for a language's model. Returns at once; the fetch happens on a worker.

        `again` is the explicit ask: it clears a previous failure so the next
        attempt is a real one. Nothing else retries.
        """
        if language not in swanada.WEIGHTS:
            return ABSENT
        with self._lock:
            known = self.languages.setdefault(language, Language())
            if known.state == DOWNLOADING:
                return DOWNLOADING
            if swanada.installed(language):
                known.state = READY
                return READY
            if known.state == FAILED and not again:
                return FAILED
            if self.stream is None:
                # Nothing here can fetch it. Say the true sentence once.
                known.state = FAILED
                if not known.said:
                    known.said = True
                    self.say(swanada.unwired_line(language))
                return FAILED
            known.state = DOWNLOADING
            known.started = time.monotonic()
            if not known.announced:
                known.announced = True
                self.say(swanada.start_line(language))
        worker = threading.Thread(
            target=self._fetch, args=(language,), name=f"swanada-{language}", daemon=True
        )
        with self._lock:
            self._workers.append(worker)
        worker.start()
        return DOWNLOADING

    def _fetch(self, language: str) -> None:
        """The worker: fetch, then say exactly one outcome sentence."""
        try:
            swanada.fetch(language, stream=self.stream)
            state, sentence = READY, swanada.ready_line(language)
        except swanada.SwanadaUnavailable as exc:
            state, sentence = FAILED, str(exc)
        except Exception:  # noqa: BLE001 - a worker must never take the session down
            state, sentence = FAILED, swanada.stopped_line(language, 0)
        with self._lock:
            known = self.languages.setdefault(language, Language())
            known.state = state
            already = known.said
            known.said = True
        if not already:
            # The ready sentence is only reachable here, after fetch() returned
            # without raising, which it does only when every file's hash matched
            # and the file was renamed into place. A ready sentence after a failed
            # fetch would be the false success in voice form.
            self.say(sentence)

    def wait(self, seconds: float = 5.0) -> None:
        """Let the workers finish. For tests and for a clean shutdown, not the audio path."""
        deadline = time.monotonic() + seconds
        for worker in list(self._workers):
            worker.join(max(0.0, deadline - time.monotonic()))
