"""Pluggable speech-to-text, ours: the spec picks the backend, and the
loopback and key checks are here.

Ported from the vendored audio package. Specs:

  openai:<model>          OpenAI /v1/audio/transcriptions (e.g. gpt-4o-mini-transcribe)
  groq:<model>            any OpenAI-compatible transcription endpoint via base_urls
  gemini:<model>          Google Gemini generateContent with inline WAV audio
  whisper-local[:<model>] a Whisper server on this Mac (whisper.cpp or faster-whisper),
                          loopback only: the audio never leaves the machine (README: Voice that stays on your Mac)
  openai-compatible:<model> a local or self-hosted server; the key is optional
  deepseek:asr            DeepSeek /v1/tools/asr (one model, up to 120 s per request;
                          only when DeepSeek is the model, see cli.serve_notes)
  parakeet:v3, canary:180m-flash, whisper:small, whisper:turbo
                          a speech model on this computer, no key (audio/local_speech.py)
  fake:<text>             returns fixed text (tests)

`stt_language` (config, `--stt-language`) is an ISO 639-1 code such as "es"
sent as the transcription `language` (Gemini: named in its prompt); empty
means the service detects it.
"""

from __future__ import annotations

import asyncio
import base64
import io
import ipaddress
import math
import re
import time
import wave
from typing import Any, Protocol, cast

import httpx

from drishti.config import Config, split_spec
from drishti.engine.provider._http import _safe_error_text, client


def _local_speech() -> Any:
    """The speech models this machine can run itself."""
    from . import local_speech

    return local_speech


def _indic() -> Any:
    """The on-device Indic tier: one model per language, Telugu and Hindi."""
    from drishti.voice import swanada

    return swanada


LOCAL_VENDOR = "whisper-local"
# The Indic tier's vendor id: `swanada:te`, `swanada:hi`. A vendor, like every other spec.
INDIC_VENDOR = "swanada"
LOCAL_RATE = 16000  # what Whisper models take; resampling here keeps the server simple
LOCAL_DEFAULT_MODEL = "whisper-1"  # whisper.cpp ignores the name; faster-whisper servers want a real one

# Codes for the languages the docs and the app offer. Any ISO 639-1 code works.
LANGUAGES = {
    "en": "English",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "pt": "Portuguese",
    "ar": "Arabic",
    "hi": "Hindi",
    "zh": "Chinese",
    "ja": "Japanese",
    "ko": "Korean",
    "ru": "Russian",
    "it": "Italian",
    "nl": "Dutch",
    "pl": "Polish",
    "tr": "Turkish",
    "uk": "Ukrainian",
    # The languages this product is actually spoken in. Whisper takes the bare
    # code either way, but the planner prompt names the language to the model, and
    # a code it has to guess at ("the user speaks te") is not the same instruction
    # as the name. Telugu and Hindi are the two he speaks; the rest are here so the
    # same sentence reads properly for anyone else.
    "te": "Telugu",
    "ta": "Tamil",
    "kn": "Kannada",
    "ml": "Malayalam",
    "mr": "Marathi",
    "bn": "Bengali",
    "gu": "Gujarati",
    "pa": "Punjabi",
    "ur": "Urdu",
    "or": "Odia",
    "as": "Assamese",
    "ne": "Nepali",
    "si": "Sinhala",
}
_CODE = re.compile(r"^[a-z]{2,3}$")


def normalize_language(code: str | None) -> str:
    """ "es", "ES", "pt-BR", "pt_BR" -> "es", "es", "pt", "pt". "" or "auto" -> "".

    Whisper takes the bare ISO 639-1 code; the region only matters to the
    planner, which reads the same language either way."""
    raw = (code or "").strip().lower().replace("_", "-")
    if raw in {"", "auto", "detect"}:
        return ""
    base = raw.split("-", 1)[0]
    if not _CODE.match(base):
        raise ValueError(f"unknown language {code!r}: use an ISO 639-1 code such as es, fr or pt-BR, or auto")
    return base


def language_name(code: str | None) -> str:
    base = normalize_language(code)
    return LANGUAGES.get(base, base)


VENDOR_LABELS = {"openai": "OpenAI", "groq": "Groq", "deepseek": "DeepSeek", "gemini": "Gemini"}


class MissingSTTKey(RuntimeError):
    """The configured speech-to-text vendor has no key."""

    def __init__(self, name: str):
        super().__init__(f"no API key for STT {name}")
        vendor = split_spec(name)[0]
        self.vendor_label = VENDOR_LABELS.get(vendor, vendor)


def missing_key(stt: object) -> bool:
    """True when `stt` would refuse every utterance for want of a key, so a
    caller can say so before recording instead of after each utterance.
    Local, scripted and keyless backends have no key to miss. The backends'
    own transcribe() checks the same `key_missing`, so the two never disagree."""
    return getattr(stt, "key_missing", False) is True


class STT(Protocol):
    name: str

    async def transcribe(self, pcm: bytes, rate: int) -> str: ...


def pcm_to_wav(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


# Local OpenAI-compatible servers (LiteLLM, vLLM, faster-whisper-server, ...)
# often run without a key, like the openai-compatible planner provider.
KEYLESS_VENDORS = {"openai-compatible"}


def json_object(resp: httpx.Response, *, who: str) -> dict[str, Any]:
    """A successful response's body as an object, or a sentence naming what came back.

    A 200 is not a promise that the body has the shape the API documents: a proxy's
    error page, a captive portal and a server answering a different API all arrive as a
    success. Indexing that body raised a library exception out of a speech call -
    "Expecting value: line 1 column 1", or "AttributeError: list object has no
    attribute get" - which names neither the provider nor what happened.
    """
    try:
        body = resp.json()
    except ValueError:
        raise RuntimeError(
            f"{who} answered HTTP {resp.status_code} with something that is not JSON, so no words were heard: "
            f"{_safe_error_text(resp.content, 200)}"
        ) from None
    if not isinstance(body, dict):
        raise RuntimeError(
            f"{who} answered with a {type(body).__name__} where a transcript object was expected, "
            "so no words were heard"
        )
    return body


def transcript_text(resp: httpx.Response, *, who: str) -> str:
    """The transcript in a successful response, or a sentence naming what came back.

    The shape the OpenAI-compatible APIs document is an object with a `text` field;
    anything else is named for what it is rather than raised as a library exception.
    """
    body = json_object(resp, who=who)
    text = body.get("text")
    if text is None:
        return ""
    if not isinstance(text, str):
        raise RuntimeError(
            f"{who} answered with a {type(text).__name__} for the transcript where text was expected, "
            "so no words were heard"
        )
    return text.strip()


class OpenAITranscription:
    def __init__(
        self,
        model: str,
        api_key: str | None,
        base_url: str,
        vendor: str = "openai",
        language: str = "",
        prompt: str = "",
    ):
        self.model = model
        self.vendor = vendor
        self.name = f"{vendor}:{model}"
        self._key = api_key
        self.base_url = base_url
        self.language = normalize_language(language)
        self.prompt = prompt
        self.last_ms = 0.0
        self.last_request: dict[str, str] = {}  # form fields of the last call (tests, logs); never the key

    def form(self) -> dict[str, str]:
        data = {"model": self.model, "response_format": "json"}
        if self.language:
            data["language"] = self.language
        if self.prompt:
            # Drishti: prime mixed-language speech. Upstream sends no prompt.
            data["prompt"] = self.prompt
        return data

    @property
    def key_missing(self) -> bool:
        return not self._key and self.vendor not in KEYLESS_VENDORS

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        if self.key_missing:
            raise MissingSTTKey(self.name)
        t0 = time.perf_counter()
        data = self.form()
        self.last_request = data
        resp = await client(self.base_url).post(
            f"{self.base_url}/audio/transcriptions",
            headers={"authorization": f"Bearer {self._key}"} if self._key else {},
            data=data,
            files={"file": ("audio.wav", pcm_to_wav(pcm, rate), "audio/wav")},
            timeout=httpx.Timeout(30.0),
        )
        self.last_ms = (time.perf_counter() - t0) * 1000
        if resp.status_code >= 400:
            raise RuntimeError(f"STT HTTP {resp.status_code}: {_safe_error_text(resp.content, 200)}")
        return transcript_text(resp, who=self.name)


class GeminiTranscription:
    _PROMPT = "Transcribe this audio verbatim. Return only the spoken words, or an empty string if there is no speech."

    def __init__(self, model: str, api_key: str | None, base_url: str, language: str = ""):
        self.model = (model or "gemini-3.5-flash-lite").removeprefix("models/")
        self.name = f"gemini:{self.model}"
        self._key = api_key
        self.base_url = base_url
        self.language = normalize_language(language)
        self.last_ms = 0.0

    @property
    def prompt(self) -> str:
        if not self.language:
            return self._PROMPT
        return f"The speaker uses {language_name(self.language)}. " + self._PROMPT

    @property
    def key_missing(self) -> bool:
        return not self._key

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        if self.key_missing:
            raise MissingSTTKey(self.name)
        audio_b64 = base64.b64encode(pcm_to_wav(pcm, rate)).decode("ascii")
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"inline_data": {"mime_type": "audio/wav", "data": audio_b64}},
                        {"text": self.prompt},
                    ],
                }
            ],
            "generationConfig": {"temperature": 0.0, "maxOutputTokens": 256},
        }
        t0 = time.perf_counter()
        headers = {"content-type": "application/json"}
        if self._key:
            headers["x-goog-api-key"] = self._key
        resp = await client(self.base_url).post(
            f"{self.base_url}/models/{self.model}:generateContent",
            headers=headers,
            json=payload,
            timeout=httpx.Timeout(30.0),
        )
        self.last_ms = (time.perf_counter() - t0) * 1000
        if resp.status_code >= 400:
            raise RuntimeError(f"STT HTTP {resp.status_code}: {_safe_error_text(resp.content, 200)}")
        body = json_object(resp, who=self.name)
        parts = [
            part.get("text", "")
            for cand in body.get("candidates") or []
            if isinstance(cand, dict)
            for part in (cand.get("content") or {}).get("parts") or []
            if isinstance(part, dict) and part.get("text") and not part.get("thought")
        ]
        return "".join(parts).strip()


class LocalURLError(ValueError):
    """The local speech-to-text URL is not a loopback address."""


def loopback_url(url: str) -> str:
    """The base URL if it points at this Mac's loopback interface, else raise.

    Only literal 127.0.0.0/8 or ::1 pass: a name such as "localhost" could be
    pointed elsewhere in /etc/hosts, and anything else would send the audio
    off the Mac."""
    try:
        u = httpx.URL(url)
    except Exception as exc:
        raise LocalURLError(f"bad local speech-to-text URL {url!r}") from exc
    if u.scheme not in {"http", "https"} or not u.host:
        raise LocalURLError(f"local speech-to-text URL must be http://127.0.0.1:PORT/v1, got {url!r}")
    try:
        ok = ipaddress.ip_address(u.host).is_loopback
    except ValueError:
        ok = False
    if not ok:
        raise LocalURLError(f"local speech-to-text must listen on 127.0.0.1 (this Mac only), got host {u.host!r}")
    if u.userinfo:
        raise LocalURLError("local speech-to-text URL must not carry a user name or password")
    return str(u).rstrip("/")


class IndicTranscription:
    """Speech-to-text on the on-device Indic tier, one model per language.

    The tier loads on first use and takes int16 PCM at the rate it is given, exactly as the
    router calls it, so this is the same code path a Telugu utterance takes in a session -
    only reachable by name from `--stt swanada:te`.
    """

    def __init__(self, spec: str, language: str) -> None:
        self.name = spec
        self.language = language
        self.last_ms = 0.0
        self._tier: Any = None

    def _engine(self) -> Any:
        if self._tier is None:
            self._tier = _indic().tier()
        return self._tier

    async def warm(self) -> None:
        await asyncio.to_thread(self._engine().model, self.language)

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        t0 = time.perf_counter()
        text = await asyncio.to_thread(self._engine(), pcm, rate, self.language)
        self.last_ms = (time.perf_counter() - t0) * 1000
        return str(text)


class LocalWhisper(OpenAITranscription):
    """OpenAI-compatible transcription on a Whisper server bound to loopback.

    Audio stays on this Mac: the URL must be 127.0.0.1 or ::1, redirects are
    refused (never followed), proxy settings from the environment are ignored
    (a proxy would carry the audio off the Mac), and no key is sent."""

    def __init__(self, model: str, base_url: str, language: str = "", timeout_s: float = 60.0):
        super().__init__(model or LOCAL_DEFAULT_MODEL, None, loopback_url(base_url), LOCAL_VENDOR, language)
        self.timeout_s = timeout_s

    @property
    def key_missing(self) -> bool:
        return False  # a Whisper server on this Mac takes no key

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            trust_env=False, follow_redirects=False, timeout=httpx.Timeout(self.timeout_s, connect=2.0)
        )

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        # sources.py has not been ported yet; this line moves with it.
        from .sources import resample

        t0 = time.perf_counter()
        data = self.form()
        self.last_request = data
        wav = pcm_to_wav(resample(pcm, rate, LOCAL_RATE), LOCAL_RATE)
        url = f"{self.base_url}/audio/transcriptions"
        try:
            async with self._client() as c:
                resp = await c.post(url, data=data, files={"file": ("audio.wav", wav, "audio/wav")})
        except httpx.TransportError as exc:
            raise RuntimeError(
                f"no local speech-to-text server answers at {self.base_url} ({type(exc).__name__}). "
                "Start it as in the README section Voice that stays on this computer, or run: drishti doctor"
            ) from exc
        self.last_ms = (time.perf_counter() - t0) * 1000
        if resp.is_redirect or 300 <= resp.status_code < 400:
            raise RuntimeError(f"local speech-to-text answered with a redirect (HTTP {resp.status_code}); refused")
        if resp.status_code >= 400:
            raise RuntimeError(f"local STT HTTP {resp.status_code}: {_safe_error_text(resp.content, 200)}")
        return transcript_text(resp, who="the local speech server")


async def probe_local(base_url: str, timeout_s: float = 1.0) -> str:
    """Does a local Whisper server answer? Plain words, never raises.

    Asks for a tiny GET (the model list when the server has one, else its
    front page); sends no audio. Same loopback, no-redirect, no-proxy rules."""
    try:
        base = loopback_url(base_url)
    except LocalURLError as exc:
        return f"REFUSED: {exc}"
    origin = str(httpx.URL(base).copy_with(path="/", query=None, fragment=None))
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=timeout_s) as c:
        for url in (f"{base}/models", origin):
            try:
                r = await c.get(url)
            except httpx.TransportError:
                return f"not running ({base})"
            if r.is_redirect:
                return f"REFUSED: {url} redirects elsewhere"
            if r.status_code < 400:
                return f"answers at {base}"
    return f"answers at {base} (HTTP {r.status_code} on GET; transcription not checked)"


class AudioTooLong(RuntimeError):
    """The speech service takes shorter audio than this. Nothing was sent."""

    def __init__(self, vendor_label: str, seconds: float, limit_s: float):
        super().__init__(
            f"{vendor_label} speech-to-text takes at most {limit_s:.0f} s at a time; "
            f"this was {math.ceil(seconds)} s, so nothing was sent"
        )
        self.vendor_label, self.seconds, self.limit_s = vendor_label, seconds, limit_s


def pcm_seconds(pcm: bytes, rate: int) -> float:
    """Length of 16-bit mono PCM."""
    return len(pcm) / (2 * rate) if rate > 0 else 0.0


class DeepSeekTranscription:
    """The endpoint has no model field and detects the language itself."""

    MAX_SECONDS = 120.0  # DeepSeek's per-request audio cap

    def __init__(self, api_key: str | None, base_url: str):
        self.name = "deepseek:asr"
        self._key = api_key
        self.base_url = base_url
        self.last_ms = 0.0

    @property
    def key_missing(self) -> bool:
        return not self._key

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        if self.key_missing:
            raise MissingSTTKey(self.name)
        # Checked before upload: a longer recording would only come back as an
        # error after leaving the Mac. (Push to talk can run past 2 minutes.)
        if (seconds := pcm_seconds(pcm, rate)) > self.MAX_SECONDS:
            raise AudioTooLong("DeepSeek", seconds, self.MAX_SECONDS)
        t0 = time.perf_counter()
        resp = await client(self.base_url).post(
            f"{self.base_url}/v1/tools/asr",
            headers={"authorization": f"Bearer {self._key}"},
            files={"file": ("audio.wav", pcm_to_wav(pcm, rate), "audio/wav")},
            timeout=httpx.Timeout(30.0),
        )
        self.last_ms = (time.perf_counter() - t0) * 1000
        if resp.status_code >= 400:
            raise RuntimeError(f"STT HTTP {resp.status_code}: {_safe_error_text(resp.content, 200)}")
        return transcript_text(resp, who=self.name)


class FakeSTT:
    def __init__(self, text: str = ""):
        self.text = text
        self.name = "fake"
        self.calls = 0

    async def transcribe(self, pcm: bytes, rate: int) -> str:
        self.calls += 1
        # Partial transcripts grow with audio length, like a real recognizer.
        words = self.text.split()
        secs = len(pcm) / 2 / rate
        n = max(1, min(len(words), int(secs * 3)))
        return " ".join(words[:n])


def choose_spec(config: Config, *, installed_models: tuple[str, ...] | None = None) -> tuple[str, str]:
    """The recogniser that will answer, and one sentence when it is not the named one.

    A keyed recogniser with no key cannot answer, and the headline interaction of
    this product is "hold the keys and say what you want": refusing to listen with
    the model sitting on the machine is the same mistake as refusing to plan with a
    local model sitting on the machine. So when the named recogniser's key is
    missing, a speech model this brain runs itself is used if one is installed
    (`drishti speech-model install ...`), and the sentence says which one and why.
    Nothing is downloaded or started here, and a keyed recogniser that can answer is
    never replaced. A thin client passes the brain’s installed-model reading.
    """
    spec = str(getattr(config, "stt", "") or "").strip()
    if not spec:
        return spec, ""
    vendor, _model = split_spec(spec)
    if vendor in {"fake", LOCAL_VENDOR} or _local_speech().is_local(spec):
        return spec, ""
    if vendor not in config.key_envs or config.api_key(vendor):
        return spec, ""
    # The Indic tier is the recogniser this product ships for Telugu and Hindi, and it is
    # not in local_speech's catalog, so the loop below cannot see it: a machine with the
    # 186 MB Telugu model on disk answered "No key for OpenAI speech to text" and never
    # listened. A FLEURS Telugu clip sent through the client's own audio path
    # (Client.audio -> the brain, on the default config) is what found it; the same clip
    # with `stt = swanada:te` came back word for word. The language decides, not the
    # order: whisper-small was measured wrong on Telugu (evals/stt/RESULTS.md).
    indic = _indic()
    language = str(getattr(config, "stt_language", "") or "").strip().lower()[:2]
    if language in indic.WEIGHTS and indic.installed(language):
        chosen = f"{INDIC_VENDOR}:{language}"
        return chosen, f"No key for speech to text {spec}, so the speech model on this machine answers: {chosen}."
    speech = _local_speech()
    if installed_models is None:
        installed_models = tuple(name for name in speech.MODELS if speech.installed(name)) if speech.runtime_available() else ()
    for name in speech.MODELS:
        if name in installed_models:
            return name, (
                f"No key for speech to text {spec}, so the speech model on this machine answers: {name}."
            )
    # No language was named and nothing else is installed: a fresh install has exactly
    # the model the brain prefetches (session_build._prefetch, Telugu), and answering
    # with it beats a sentence saying voice cannot listen. The sentence says which model
    # answered, so a person speaking something else is told what they are hearing.
    if not language and indic.installed("te"):
        chosen = f"{INDIC_VENDOR}:te"
        return chosen, f"No key for speech to text {spec}, so the speech model on this machine answers: {chosen}."
    return spec, (
        f"No key for speech to text {spec}. Two ways need no key: install a speech model on this machine "
        "(`drishti speech-model install parakeet:v3`), or run a whisper server on this machine and use "
        "--stt whisper-local. Until one is there, voice cannot listen; typing still works."
    )


def voice_stays_local(config: Config) -> bool:
    """True when speech-to-text is the loopback Whisper server or a speech
    model the brain runs itself ("Voice stays on this Mac"). Live mode, which
    streams the mic to its model, is refused then."""
    # The recogniser that will answer, which is the one a missing key falls back to.
    # The Indic tier belongs in it: `stt = swanada:te` is on-device and it answered
    # False here, so a session that was listening locally was still offered live mode,
    # which streams the microphone to a cloud model.
    spec = choose_spec(config)[0]
    return split_spec(spec)[0] in {LOCAL_VENDOR, INDIC_VENDOR} or bool(_local_speech().is_local(spec))


def make_stt(spec: str, config: Config) -> STT:
    vendor, model = split_spec(spec)
    language = getattr(config, "stt_language", "")
    if vendor == "fake":
        return FakeSTT(model)
    if vendor == LOCAL_VENDOR:
        return LocalWhisper(model, config.base_url_unchecked(LOCAL_VENDOR), language)
    if vendor in {"openai", "groq", "openai-compatible"}:
        return OpenAITranscription(
            model,
            config.api_key(vendor),
            config.base_url(vendor),
            vendor,
            language,
            getattr(config, "stt_prompt", "") or "",
        )
    if vendor == "deepseek":
        return DeepSeekTranscription(config.api_key("deepseek"), config.base_url("deepseek"))
    if vendor == INDIC_VENDOR:
        # The Indic tier is a family with one model per language, and it is the one Telugu
        # and Hindi actually run on. It was reachable from `speech-model status|install` and
        # from the router's tier order, and NOT from here - so `--stt swanada:te` answered
        # "unknown STT" in a build whose recogniser was installed and ready. That is the gap
        # the packaged-brain Telugu check found.
        if model not in _indic().WEIGHTS:
            raise ValueError(f"unknown STT {spec!r}")
        return cast(STT, IndicTranscription(spec, model))
    if _local_speech().is_local(spec):
        return cast(STT, _local_speech().LocalTranscription(spec, normalize_language(language)))
    if vendor == "gemini":
        return GeminiTranscription(model, config.api_key("gemini"), config.base_url("gemini"), language)
    raise ValueError(f"unknown STT {spec!r}")
