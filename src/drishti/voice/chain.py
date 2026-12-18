"""A speech-to-text chain: tiers in order, each one validated before its text
is believed, and the next tier taking over when one fails, hangs or returns
something that is not a transcript.

Why: one recogniser is a single point of failure, and the measured failure is
not "slightly worse words" - whisper-small on Telugu returns invented text at
3.8x realtime. A tier that is slow, silent, or obviously wrong must not be the
answer the user sees.

Each tier is (name, callable). The callable takes (pcm, rate, language) and
returns text. A tier is rejected when it raises, runs past its deadline, comes
back empty on audio that had speech, or returns text that fails `looks_wrong`
(repetition loops, far more words than were spoken, or the wrong script).
"""
from __future__ import annotations

import threading
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable

SCRIPT_RANGES = {"te": (0x0C00, 0x0C7F), "hi": (0x0900, 0x097F)}

# The names `swanada.LANGUAGE_NAMES` carries, repeated here because this module
# imports nothing from the package: the chain is testable without the models on disk.
LANGUAGE_NAMES = {"te": "Telugu", "hi": "Hindi", "en": "English"}


def refused_english_line(language: str) -> str:
    name = LANGUAGE_NAMES.get(language, language)
    return f"Heard {name}, not English. Using {name}."


def unclear_line() -> str:
    return "Not sure which language that was. Say it again?"


def _letters(text: str) -> list[str]:
    return [c for c in text if unicodedata.category(c).startswith("L")]


def own_script_share(language: str, text: str) -> float | None:
    """Share of the output's letters in the language's own script.
    None when the language has no range we check (English, code-mixed)."""
    rng = SCRIPT_RANGES.get(language)
    letters = _letters(text)
    if rng is None or not letters:
        return None
    lo, hi = rng
    return sum(1 for c in letters if lo <= ord(c) <= hi) / len(letters)


def looks_wrong(language: str, text: str, seconds: float) -> str:
    """Why this text cannot be what was said, or "" when it can."""
    words = text.split()
    if not words:
        return "empty"
    # A person says at most ~5 words a second; 8x that is a decoding loop.
    if seconds > 0.5 and len(words) > max(12, 8 * seconds):
        return f"too many words ({len(words)} in {seconds:.1f}s)"
    # The same 3-gram three or more times is a whisper loop, not a sentence.
    grams = [" ".join(words[i:i + 3]) for i in range(len(words) - 2)]
    if grams and max(grams.count(g) for g in set(grams)) >= 3:
        return "repetition loop"
    share = own_script_share(language, text)
    if share is not None and share < 0.5:
        return f"wrong script ({share:.0%} {language})"
    return ""


@dataclass
class TierResult:
    name: str
    text: str
    ok: bool
    reason: str = ""
    ms: float = 0.0


@dataclass
class Chain:
    tiers: list[tuple[str, Callable[..., str]]]
    timeouts_s: dict[str, float] = field(default_factory=dict)
    default_timeout_s: float = 20.0
    attempts: list[TierResult] = field(default_factory=list)

    def _call(self, fn: Callable[..., str], pcm: bytes, rate: int, language: str, timeout: float) -> str:
        box: dict[str, object] = {}

        def run() -> None:
            try:
                box["text"] = fn(pcm, rate, language)
            except BaseException as exc:  # noqa: BLE001 - a tier must never end the chain
                box["error"] = exc

        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            raise TimeoutError(f"no answer in {timeout:.0f}s")
        if "error" in box:
            raise box["error"]  # type: ignore[misc]
        return str(box.get("text") or "")

    def transcribe(self, pcm: bytes, rate: int = 16000, language: str = "") -> tuple[str, str]:
        """(text, tier name). Text is "" only when every tier failed."""
        self.attempts = []
        seconds = len(pcm) / 2 / rate
        for name, fn in self.tiers:
            timeout = self.timeouts_s.get(name, self.default_timeout_s)
            import time
            t0 = time.perf_counter()
            try:
                text = self._call(fn, pcm, rate, language, timeout)
            except BaseException as exc:  # noqa: BLE001
                self.attempts.append(TierResult(name, "", False, f"{type(exc).__name__}: {exc}",
                                                (time.perf_counter() - t0) * 1000))
                continue
            ms = (time.perf_counter() - t0) * 1000
            why = looks_wrong(language, text, seconds)
            self.attempts.append(TierResult(name, text, not why, why, ms))
            if not why:
                return text, name
        return "", ""


# ---------------------------------------------------------------- language routing
#
# Measured on 18 Dec 2026 on real Telugu audio (evals/stt/, google/fleurs test
# split, 30 clips, 349 s, CPU int8): whisper-small gave WER 0.96 and 0.87 on the
# two clips that finished in the time box, at RTF 7.3 and 8.1, and answered
# Telugu speech in Arabic and Devanagari script; the Swanada Telugu model gave
# WER 0.114 at RTF 0.08 over all 30. English is the other way round. So the tier
# that runs has to follow the language that is being spoken, not a default.
#
# Hindi moves too, on the same measurement: 30 Hindi clips gave whisper-small
# WER 0.3755 (RTF 1.19) and the Swanada Hindi model 0.0693 (RTF 0.07) on the same
# 30 clips, with whisper answering in Korean and Tamil script on some of them.
# The default for a language nobody detected stays whisper: it is the model that
# covers 99 languages, and the Indic tier is the specialist.
#
# Nothing set the language before this: `drishti talk` called run_real() with
# no language and config.stt_language defaults to "", so every call detected.

TIER_ORDER = {
    "te": ("swanada", "whisper"),
    "hi": ("swanada", "whisper"),
    "en": ("whisper", "swanada"),
}
DEFAULT_ORDER = ("whisper", "swanada")


@dataclass
class Routed:
    text: str
    tier: str
    language: str  # the language the tier was told to transcribe
    detected: str  # what the detector said
    confidence: float
    attempts: list[TierResult] = field(default_factory=list)
    held: bool = False  # the session language overrode the detection
    reason: str = ""  # why this language was used, for the log and for tests
    # Nothing supported the language the chain was about to force, so nothing was
    # transcribed and the person was asked instead of being acted on.
    unclear: bool = False
    # One short sentence for the person, "" when there is nothing to say. The
    # language the chain used is the fact that decides whether a transcript is
    # theirs or a translation of theirs, so it is said out loud, not only logged.
    note: str = ""


@dataclass
class LanguageHold:
    """The session's language, once one has been believed."""

    language: str = ""
    confidence: float = 0.0


class Router:
    """Detect the language, then run the chain ordered for that language.

    `detector` takes (pcm, rate) and returns (language code, confidence).
    faster-whisper's detect_language is the one measured here: on Telugu it
    named `te` at p 0.73-0.90 even when the transcription itself was useless,
    so it is a usable router signal. When detection is uncertain the chain
    still tries the Indic tier first, then English.
    """

    def __init__(
        self,
        tiers: dict[str, Callable[..., str]],
        detector: Callable[[bytes, int], tuple[str, float]],
        timeouts_s: dict[str, float] | None = None,
        downloads: Any = None,
        *,
        min_confidence: float = 0.5,
        switch_confidence: float = 0.85,
        switch_now_confidence: float = 0.97,
        switch_streak: int = 2,
        preferred_language: str = "",
        say: Callable[[str], None] | None = None,
    ) -> None:
        self.tiers = tiers
        self.detector = detector
        self.timeouts_s = timeouts_s or {}
        # Two thresholds, because the two mistakes cost differently. Below
        # `min_confidence` a detection is not believed at all; changing away from
        # the held language needs `switch_confidence` and `switch_streak` confident
        # utterances in a row, so one English word inside a Telugu sentence - or one
        # clipped recording - cannot move the session off Telugu.
        self.min_confidence = min_confidence
        self.switch_confidence = switch_confidence
        # A detection this sure is not a guess: one of them switches at once, so a
        # person who genuinely changes language is not made to say it twice. The
        # measured cost of requiring two was that the first English sentence after
        # Telugu came back in Telugu script.
        self.switch_now_confidence = switch_now_confidence
        self.switch_streak = max(1, switch_streak)
        self.preferred_language = preferred_language
        # The download keeper already speaks to the person on the same seam, so a
        # router built with one gets its language notes said for free.
        self.say = say or getattr(downloads, "say", None) or (lambda line: None)
        # Whether the language the chain is about to force rests on anything: a
        # detection we believe, the session's hold, or the configured preference.
        self.last_grounded = True
        self.hold = LanguageHold()
        self._challenger = ""
        self._streak = 0
        # The Indic model's keeper, when the caller has one. It is asked for the
        # language on every utterance and answers at once: the fetch runs on its
        # own worker, so nothing on the audio path ever waits for 186 MB.
        self.downloads = downloads

    def order(self, language: str) -> tuple[str, ...]:
        return TIER_ORDER.get(language, DEFAULT_ORDER)

    def choose(self, detected: str, confidence: float) -> tuple[str, str]:
        """Which language to transcribe in, and why. Updates the session's hold."""
        if detected not in TIER_ORDER:
            detected, confidence = "", 0.0
        hold = self.hold
        self.last_grounded = True
        if not hold.language:
            if detected and confidence >= self.min_confidence:
                hold.language, hold.confidence = detected, confidence
                return detected, "adopted"
            if self.preferred_language:
                # Nothing is held and the detection is not worth believing: the
                # person's own language is a better guess than a 0.38 reading, and
                # holding it is what stops the next quiet utterance flipping too.
                hold.language, hold.confidence = self.preferred_language, 0.0
                return self.preferred_language, f"preferred, detection was {confidence:.2f}"
            # Nothing is held, no preference is set and the detection is not worth
            # believing: whatever tier this language picks would be a guess.
            self.last_grounded = False
            return detected, f"unsure, nothing held ({confidence:.2f})"
        if detected == hold.language:
            hold.confidence = max(hold.confidence, confidence)
            self._challenger, self._streak = "", 0
            return hold.language, "same"
        if detected and confidence >= self.switch_now_confidence:
            hold.language, hold.confidence = detected, confidence
            self._challenger, self._streak = "", 0
            return detected, f"switched at {confidence:.2f}"
        if detected and confidence >= self.switch_confidence:
            if detected == self._challenger:
                self._streak += 1
            else:
                self._challenger, self._streak = detected, 1
            if self._streak >= self.switch_streak:
                hold.language, hold.confidence = detected, confidence
                self._challenger, self._streak = "", 0
                return detected, f"switched after {self.switch_streak} confident sightings"
            return hold.language, f"held, one confident sighting of {detected}"
        self._challenger, self._streak = "", 0
        return hold.language, f"held, detection was {detected or 'none'} at {confidence:.2f}"

    def guard(self, language: str, detected: str, confidence: float) -> tuple[str, str, str]:
        """(the language to use, a refusal reason, the sentence to say).

        Measured 18 Dec 2026 on a Telugu clip from Indic-Speak through the exact
        whisper-small artifact this product pins (`onnx-community/whisper-small`,
        revision 36050c4): told `language="en"` it does not transcribe Telugu, it
        translates it - the sentence came back as "Namaskaram! This is a test from
        Fox Voice AI." - and `looks_wrong` passed it, because English has no script
        range to check. The same clip auto-detected named Telugu at p 0.73-0.90.
        So the detector was right, the router ignored it, and the product would
        have acted on a sentence the person never said.

        The session's hold is deliberately slow to move (one English word inside a
        Telugu sentence must not flip it), and that is right - but while it holds
        English on Telugu audio, the tier it runs must not be the English one. The
        conservative choice is "do not run English", not "run English anyway".
        """
        if language == "en" and detected in ("te", "hi") and confidence >= self.min_confidence:
            return detected, "", refused_english_line(detected)
        if not self.last_grounded and language in TIER_ORDER:
            # Forcing a tier on a language nothing supports is a guess in either
            # direction: Telugu at 0.45 sent to the Hindi model answers in
            # Devanagari, and the same guess the other way runs English on Telugu
            # and translates it. Neither is a transcript, so neither is acted on.
            # A language nobody named at all ("") still goes to whisper as it
            # shipped: that path does not force a language, so it cannot translate.
            return language, "unclear", unclear_line()
        return language, "", ""

    def transcribe(self, pcm: bytes, rate: int = 16000) -> Routed:
        try:
            detected, confidence = self.detector(pcm, rate)
        except Exception:  # noqa: BLE001 - a detector that fails must not end the turn
            detected, confidence = "", 0.0
        language, reason = self.choose(detected, confidence)
        language, refusal, note = self.guard(language, detected, confidence)
        if note:
            self.say(note)
        if refusal:
            return Routed("", "", language, detected, confidence, [],
                          held=bool(self.hold.language) and language != detected,
                          reason=f"{reason}; refused: {refusal}", unclear=True, note=note)
        order = self.order(language)
        tiers = self.tiers
        if self.downloads is not None and language:
            # Ask for the better model for this language, and use it only when it
            # is actually on disk: an absent model is a worse transcription, not a
            # stall and not a claim that the better tier ran.
            self.downloads.request(language)
            if not self.downloads.ready(language):
                tiers = {name: fn for name, fn in self.tiers.items() if name != "swanada"}
        chain = Chain([(name, tiers[name]) for name in order if name in tiers],
                      timeouts_s=self.timeouts_s)
        text, tier = chain.transcribe(pcm, rate, language)
        return Routed(text, tier, language, detected, confidence, chain.attempts,
                      held=bool(self.hold.language) and language != detected,
                      reason=reason, note=note)


class ChainBackend:
    """StreamingTranscriber's backend protocol on top of Router.

    `StreamingTranscriber` calls `transcribe(pcm, *, sample_rate, final, language)`
    and `Router.transcribe(pcm, rate)` has a different shape, so the two cannot be
    connected without this. Partials are answered with "" rather than paying for a
    detection and a model call on every 400 ms of speech: the chain decides on the
    final utterance.
    """

    def __init__(self, router: Router) -> None:
        self.router = router
        self.last_language = ""
        self.last_language_probability = 1.0
        self.last_route: Routed | None = None
        self.last_loanwords: list[str] = []
        # Why this utterance produced no transcript, when the chain refused the
        # language rather than failing to hear anything.
        self.last_note = ""
        self.last_unclear = False

    def transcribe(
        self, pcm: bytes, *, sample_rate: int = 16000, final: bool = True, language: str = ""
    ) -> str:
        if not final:
            return ""
        routed = self.router.transcribe(pcm, sample_rate)
        self.last_language = routed.detected
        self.last_language_probability = routed.confidence
        self.last_route = routed
        self.last_note = routed.note
        self.last_unclear = routed.unclear
        text = routed.text
        self.last_loanwords = []
        if text and routed.language in ("te", "hi"):
            # The Indic heads write English loanwords in Telugu script; the table
            # puts back the ones it has seen. Everything else is left alone.
            from .loanwords import restore

            text, self.last_loanwords = restore(text)
        return text
