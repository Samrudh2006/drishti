"""Typed configuration from TOML + environment + CLI overrides.

Lookup order (later wins): defaults, ~/.config/drishti/config.toml,
./drishti.toml, environment (DRISHTI_*), CLI flags. The
working-directory file may not set keys, endpoints or safety settings
(CWD_CONFIG_UNTRUSTED).

API keys are never stored in config. Config only names the environment
variable that holds each key, so `secret-run exec --use NAME` style injection
works without the key touching disk.

Ported from the vendored engine; the folder helpers at the end of the module
are Drishti's own and were already here.
"""

from __future__ import annotations

import ipaddress
import os
import sys
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit


if TYPE_CHECKING:
    from drishti.engine.role_brains import RoleChains


# ---- where Drishti keeps its own files (moved here from drishti/config.py) ----


def config_dir() -> Path:
    override = os.environ.get("DRISHTI_HOME")
    if override:
        return Path(override)
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "drishti"


def ensure_config_dir() -> Path:
    folder = config_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def output_dir() -> Path:
    folder = Path(os.environ.get("DRISHTI_OUT", Path.cwd()))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


# vendor -> env var names tried in order
DEFAULT_KEY_ENVS: dict[str, list[str]] = {
    "openai": ["OPENAI_API_KEY"],
    "anthropic": ["ANTHROPIC_API_KEY", "CLAUDE_API_KEY"],
    "gemini": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
    "openrouter": ["OPENROUTER_API_KEY"],
    "groq": ["GROQ_API_KEY"],
    "deepseek": ["DEEPSEEK_API_KEY"],
    "vercel": ["AI_GATEWAY_API_KEY"],
    "openai-compatible": ["OPENAI_COMPATIBLE_API_KEY"],
    "deepgram": ["DEEPGRAM_API_KEY"],
    "typesafe": ["TYPESAFE_API_KEY"],
    "dashscope": ["DASHSCOPE_API_KEY"],
    # Bearer key of a dexter-server started with DEXTER_SERVER_KEY (optional).
    "dexter": ["DRISHTI_DEXTER_KEY"],
}

DEFAULT_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
    "deepseek": "https://api.deepseek.com",
    "vercel": "https://ai-gateway.vercel.sh/v1",
    "ollama": "http://localhost:11434/v1",
    # llama.cpp's llama-server, started on a GGUF file this machine already has.
    "llamacpp": "http://127.0.0.1:8080/v1",
    "lmstudio": "http://localhost:1234/v1",
    "vllm": "http://localhost:8000/v1",
    "openai-compatible": "http://localhost:8000/v1",
    # Local Whisper server for speech-to-text (README: Voice that stays on your Mac). Loopback only:
    # audio/stt.py refuses any other host.
    "whisper-local": "http://127.0.0.1:8178/v1",
}


CWD_CONFIG = Path("drishti.toml")
# The name this file had while the engine was vendored. Still read, so a repo
# that already carries one keeps working, and it says once that it is old.
LEGACY_CWD_CONFIG = Path("vendored.toml")
_warned_legacy = False


def config_paths() -> list[Path]:
    """The user's config file, then one that may ride along with a repo.

    The user's file lives where this platform keeps it, and DRISHTI_HOME moves
    it, the same as it moves the rest of Drishti's own files.
    """
    return [config_dir() / "config.toml", CWD_CONFIG]


# A config file in the working directory can ride along with a cloned repo.
# It may not reroute API traffic, screen frames or voice (provider, stt,
# live_provider, grounder, decider), pick which env vars are
# read as keys, weaken the safety check, or choose a program to run (codex_bin).
# The user config and an explicit --config path keep full trust; environment
# variables still apply.
CWD_CONFIG_UNTRUSTED = frozenset(
    {
        "base_urls",
        "keys",
        "key_envs",
        "decider",
        "risk_check",
        "risk_threshold",
        "risk_timeout_s",
        "risk_fast_path",
        "confirmations",
        # The master switch: a run that is not a dry run acts on the machine.
        # Everything else here narrows what an action may do; this one decides
        # whether there is an action at all.
        "dry_run",
        "pointer",
        "dexter_url",
        "dexter_allow_cleartext",
        "codex_bin",
        # Where the screen and the voice go: a cloned repo must not pick
        # another company than the one the user chose.
        "provider",
        "stt",
        # A local model is a provider too, so a cloned repo may not point the
        # screen at one it started.
        "local_llm",
        # Whether anything may leave the machine, and whether a local model may
        # answer when the named one has no key: both decide where the screen goes.
        "offline",
        "local_when_no_key",
        # Live mode streams screen frames and the microphone to live_provider,
        # and sends screen crops to the grounder.
        "live_provider",
        "grounder",
        # Session logs and run records: a cloned repo must not turn logging on
        # or point it into a folder it controls, where it could be committed.
        "data_dir",
        "runs_dir",
        "log_sessions",
        # Which display is captured, and the frame guard's allowed box.
        "display",
        "pointer_guard_box",
        # The address a picture's words go to. A cloned repo must not be able to point
        # what a person typed at a host it controls.
        "image_route",
        # Per-app notes go into the planner prompt: a user who turned them off
        # keeps them off whatever a cloned repo says.
        "app_notes",
        # Sent as-is to OpenAI-compatible servers: on a paid endpoint a higher
        # effort bills more reasoning tokens, so a cloned repo may not raise it.
        "reasoning_effort",
        # Only the machine owner can pick which local services a tunnel uses.
        "tunnel_brain_port",
        "tunnel_consent_port",
        "tunnel_origin_port",
    }
)


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    # "[::1]" as written in a URL, "localhost." as a fully qualified name.
    name = host.strip("[]").lower().rstrip(".")
    if name == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False  # any other name may resolve off this Mac
    # ::ffff:127.0.0.1 is 127.0.0.1 (Python 3.11's is_loopback says no).
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def ws_proxy(url: str) -> bool | None:
    """`proxy=` for websockets' connect: None (direct) for a loopback host, so
    a local server never sends its key and frames through a proxy (as the
    httpx clients and dexter do); True (the system proxy) otherwise."""
    return None if _is_loopback(urlsplit(url).hostname) else True


def check_base_url(vendor: str, url: str) -> None:
    """Raise ValueError for a provider URL that would leak keys or screenshots.

    Keys and frames go to this URL. Credentials in the URL end up in logs, and
    cleartext http to another host sends both over the network unencrypted.
    The error never echoes the URL, which may hold a credential.
    """
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port  # raises on a malformed port
    except ValueError:
        raise ValueError(f"base URL for {vendor!r} is not a valid URL") from None
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ValueError(f"base URL for {vendor!r} must not contain credentials")
    if parts.scheme not in ("http", "https") or not host:
        raise ValueError(f"base URL for {vendor!r} must be an http:// or https:// URL")
    cleartext_ok = os.environ.get("DRISHTI_ALLOW_CLEARTEXT_BASE_URL") == "1"
    if parts.scheme == "http" and not _is_loopback(host) and not cleartext_ok:
        raise ValueError(
            f"base URL for {vendor!r} uses cleartext http:// to {host!r}, which would send keys and screenshots "
            "unencrypted; use https://, an SSH tunnel to a local port, or set DRISHTI_ALLOW_CLEARTEXT_BASE_URL=1"
        )


# Turn limits when the user has not set max_turns. Six was too low to finish a real
# task: 4 of 14 measured Drive runs stopped at six before finishing, and a multi-step
# task such as "control YouTube and Spotify by voice" is one window and one job at a
# time. Thirty in Drive and twenty elsewhere, and a run that reaches the cap says so
# and offers a continue rather than stopping with a number in a log. These are a
# starting point, not a measurement: a real task that still hits thirty is the signal
# to raise them. The repeat detector and Esc twice still stop a run that goes nowhere.
DEFAULT_MAX_TURNS = 20
DRIVE_MAX_TURNS = 30


@dataclass
class Config:
    adaptive_chains: RoleChains | None = field(default=None, init=False, repr=False)  # runtime only
    status_tts: Any = field(default=None, init=False, repr=False)  # shipping voice output backend
    provider: str = "openrouter:google/gemini-3.1-flash-lite"
    # The first run's demo: a scripted model, no key and no network, offered before a key
    # or a download so the first minute can show the pipeline working. Off unless a person
    # presses the demo row, and it never becomes the provider for a real task.
    demo: bool = False
    # How the person calls the agent. The chord that has always shipped is the one
    # combination this build knows is free on Windows; the other preset is a double tap of
    # Ctrl, which is detected rather than registered. A name this build does not know is
    # ignored by the hotkey itself, which falls back to the default rather than going deaf.
    hotkey: str = "ctrl+alt+space"
    decider: str = "openai:gpt-6-luna"
    dry_run: bool = True

    # capture
    max_edge: int = 1280
    fps: float = 4.0
    jpeg_quality: int = 70
    change_threshold: float = 1.5  # mean abs diff (0..255) on a small gray thumbnail
    heartbeat_s: float = 2.0  # keep a frame at least this often even if unchanged
    ring_size: int = 8
    display: int = 0  # 0 = display under the cursor, else CGDirectDisplayID index (1-based)
    exclude_bundle_ids: list[str] = field(default_factory=list)

    # brain
    # 0: the mode's default, DRIVE_MAX_TURNS in Drive (and a live terminal
    # run), DEFAULT_MAX_TURNS otherwise. Any other value, from the config
    # file, DRISHTI_MAX_TURNS or --max-turns, is used in every mode.
    max_turns: int = 0
    max_seconds: float = 120.0
    max_tokens: int = 600
    frames_per_turn: int = 1
    app_response_timeout_s: float = 1.5
    # The done check is on by default. It was off while it was being built, and the
    # flag existed so the plumbing could land before it was trusted; leaving it off
    # in a shipped build means a done the screen does not support is still a pass.
    # Off is still available for a run that wants the old behaviour, and saying so
    # out loud is the difference between a setting and an accident.
    done_needs_change: bool = True
    # The model tier of the done verdict: when the element table cannot settle a
    # claim, ask the decider whether the screen shows it. Off, because a vision call
    # per task is not affordable on a free tier where a run gets about two turns a
    # minute. Off means the table tier answers and an unanswerable claim is
    # unverified, never a pass.
    done_model_verdict: bool = False
    # How long a model call may take before the task ends with a reason. The first
    # token is bounded separately because a person watching the pill cannot tell a
    # slow model from a dead one. Read by the one place a provider reply is read.
    model_call_timeout_s: float = 30.0
    model_first_token_s: float = 20.0
    # The artifact lane: write the file the instruction asks for instead of driving
    # the screen to make it. It was read by the engine as a setting that existed
    # nowhere, so turning it off was impossible; DRISHTI_DIRECT_TOOLS sets it.
    direct_tools: bool = True
    # Where a built file goes. Empty: ~/Documents, or DRISHTI_ARTIFACTS when that
    # is set. Also read by the engine as a field nothing carried.
    artifact_dir: str = ""
    # Where a picture comes from. A picture is not a poster: nothing in this build can
    # draw what "an image of a donkey" asks for, so the words go to a service that
    # draws. This is the address they go to, with {prompt}, {width} and {height} filled
    # in. It is empty on purpose: the free route this build was tested against stamps its
    # own logo in the corner of every picture (measured, with and without its `nologo`
    # parameter), and a branded picture is not one this product made. A person who names
    # an address here gets pictures from it, with the sentence saying where the words
    # went; with nothing here, the answer is one sentence saying why there is no picture.
    image_route: str = ""
    # One utterance can carry several instructions: split them into queued tasks.
    # The guard that read this was reading a field on neither config class, so the
    # setting did nothing and splitting was always on. DRISHTI_QUEUE_SPLIT sets it.
    queue_split: bool = True
    coordinate_space: str = "auto"  # how the planner writes X Y: auto (per provider) | pixels | norm1000

    # safety
    risk_threshold: float = 0.6  # normalized 0..1; at or above needs confirmation
    risk_timeout_s: float = 2.5
    risk_check: str = "mutating"  # "mutating" | "off"
    # First tier of the risk check: `press #N` on, or `type #N` of one plain
    # line into, an ordinary named text field of the accessibility table
    # skips the decider call; pixel lines never do (docs/safety.md layer 4).
    # False: every mutating command waits for the decider.
    risk_fast_path: bool = True
    # Ask before irreversible, high-risk actions (send, delete, pay,
    # credentials). False lets a live session skip eligible low/medium prompts
    # only; required confirmations and hard denies still apply.
    confirmations: bool = True

    # pointer lane: the planner writes `point "Click the Apply button"` and a
    # pointer model does the mouse work. Off unless set. DRISHTI_POINTER and
    # DRISHTI_DEXTER_URL set these from the environment.
    pointer: str = ""  # "" | "dexter" | "dexter:ws://host:port/ws"
    dexter_url: str = ""
    pointer_max_seconds: float = 20.0
    # When the screen does not show the effect, Dexter presses again. Cap it.
    pointer_max_presses: int = 2
    # "x0,y0,x1,y1" in frame pixels (with a target app the frame is the app
    # crop, so these are crop-relative): refuse any frame lit outside this box
    # (privacy.check). For benches and tests against one fixture app.
    pointer_guard_box: str = ""
    # ws:// to a host that is not this Mac is refused unless this is set.
    dexter_allow_cleartext: bool = False

    # voice
    stt: str = "openai:gpt-4o-mini-transcribe"  # "whisper-local" keeps the audio on this Mac
    # Spoken language as an ISO 639-1 code ("es", "fr", "pt-BR" -> "pt"); ""
    # = detect. Sent to the transcription call and named in the planner prompt.
    stt_language: str = ""
    # Words to prime the transcriber with, for speech that mixes languages. The
    # OpenAI transcription API takes a `prompt` field; a sentence that is Telugu
    # and English together is where a recogniser is least reliable, and this is
    # the only lever the API offers. Empty means nothing is sent.
    stt_prompt: str = ""
    partial_every_s: float = 1.0

    # live mode (README: Live mode)
    live_provider: str = "gemini-live:gemini-4-live"
    grounder: str = "gemini-computer-use:gemini-3.5-flash-lite"  # "" = AX only
    live_silence_ms: int = 300  # end-of-speech silence before the live model answers

    # ChatGPT plan (provider "chatgpt:"): runs the user's own Codex CLI. Off
    # unless that provider is picked. "" = find a trusted `codex` in the usual
    # install folders, then absolute PATH folders; else an absolute path. Never
    # installed or downloaded by the app, and never set by ./drishti.toml.
    codex_bin: str = ""
    codex_effort: str = "low"  # reasoning effort per planner turn; "" = the model's default

    # Ollama: thinking is off by default so thinking models
    # answer with command lines fast. [ollama] think = true keeps it on for
    # every model; think = ["qwen3-vl:8b"] keeps it on for those models only.
    ollama: dict[str, Any] = field(default_factory=dict)
    # A model on this machine, used ahead of the hosted provider: "ollama:qwen3:8b"
    # or "llamacpp:local". "" is off, which is the default: nothing local is
    # started, loaded or downloaded unless the person asks for it by name. The
    # hosted provider stays behind it and takes the turn when the local one is
    # not there, not pulled, or too slow (see local_first_token_s).
    local_llm: str = ""
    # "" measures the GPU and suggests a size class; "cpu", "8b", "mid" or
    # "large" picks one instead. A suggestion the person overrides, never a
    # forced choice: nothing here loads, pulls or replaces a model.
    local_tier: str = ""
    # A local model that has not produced its first token in this many seconds is
    # too slow to be useful, and the turn goes to the hosted provider with one
    # sentence saying so.
    local_first_token_s: float = 4.0
    # Offline: nothing this process runs sends a byte off this machine. A hosted
    # provider is refused where it would be built (engine/provider/__init__.py), the
    # planning brain uses the local model with no fallback behind it, the safety
    # checker is the keyless one, and every feature that is only a call to someone
    # else's server answers with a sentence naming it (src/drishti/offline.py).
    # False is the default: a hosted model is the default, and turning it off is a
    # choice a person makes.
    offline: bool = False
    # A machine with a vision model already running on it and no key for the named
    # provider used to fail every task on "no OpenRouter API key" with the model
    # sitting right there. True: when the named provider has no key and a local
    # server has a model, that model answers, and one sentence says why. It never
    # replaces a provider that can answer, and it never pulls or starts anything.
    local_when_no_key: bool = True
    # OpenAI-compatible servers (openai-compatible, lmstudio, vllm, and
    # ollama with thinking kept on): sent as `reasoning_effort` when set, e.g.
    # "none" to turn thinking off on a server that thinks by default. "" =
    # not sent. OpenRouter, DeepSeek and Vercel never send it.
    reasoning_effort: str = ""

    # Optional phone tunnel. A port of zero asks the OS for a free port.
    tunnel_brain_port: int = 8765
    tunnel_consent_port: int = 8788
    tunnel_origin_port: int = 0

    # storage
    runs_dir: str = "runs"
    log_sessions: bool = False  # serve: write one JSONL timing log per app session to runs_dir
    data_dir: str = str(Path.home() / ".drishti")
    # Per-app notes (data_dir/app-notes.json, `drishti notes`): sent to the
    # model only for the app they are written for. False: never sent. A
    # client can turn them off per session (session.create `app_notes: false`).
    app_notes: bool = True

    key_envs: dict[str, list[str]] = field(default_factory=lambda: {k: list(v) for k, v in DEFAULT_KEY_ENVS.items()})
    base_urls: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_BASE_URLS))

    # ---- secrets (never stored, read from env at call time) ----
    def api_key(self, vendor: str) -> str | None:
        for name in self.key_envs.get(vendor, []):
            value = os.environ.get(name)
            if value:
                return value
        return None

    def api_key_source(self, vendor: str) -> str | None:
        """Name of the env var that supplies the key (never the value)."""
        for name in self.key_envs.get(vendor, []):
            if os.environ.get(name):
                return name
        return None

    def base_url(self, vendor: str) -> str:
        url = self.base_url_unchecked(vendor)
        if url:
            check_base_url(vendor, url)
        return url

    def base_url_unchecked(self, vendor: str) -> str:
        """The configured URL before check_base_url. Only for callers with a
        stricter check of their own (whisper-local: loopback only, in
        audio/stt.loopback_url)."""
        env = os.environ.get(f"DRISHTI_{vendor.upper().replace('-', '_')}_BASE_URL")
        return (env or self.base_urls.get(vendor) or "").rstrip("/")

    def ollama_think(self, model: str) -> bool:
        """True when config keeps Ollama thinking on for `model`."""
        think = self.ollama.get("think", False)
        if isinstance(think, list):
            return model in think
        return think is True

    def set_key_env(self, vendor: str, env_name: str) -> None:
        from drishti.redact import remember_env

        remember_env(env_name)  # its value is scrubbed from provider errors
        envs = self.key_envs.setdefault(vendor, [])
        if env_name in envs:
            envs.remove(env_name)
        envs.insert(0, env_name)

    def turns_for(self, mode: str) -> int:
        """The turn limit for a run in `mode` (dry-run, background, drive,
        guide). The user's own max_turns wins; otherwise Drive gets more
        turns than the other modes."""
        if self.max_turns > 0:
            return self.max_turns
        return DRIVE_MAX_TURNS if mode == "drive" else DEFAULT_MAX_TURNS

    def public_dict(self) -> dict[str, Any]:
        """Config for logs. Contains env var names only, never values.

        Runtime-only fields are skipped: `adaptive_chains` holds a live provider
        chain and `status_tts` a voice backend, so this dict has to stay something
        json.dumps can write into a session log. Same rule as `_apply` and
        `load_config`, which read `f.init` for the same reason.
        """
        return {f.name: getattr(self, f.name) for f in fields(self) if f.init}


def _checked(key: str, current: Any, value: Any) -> Any:
    """Validate one TOML value against the field it sets.

    tomllib keeps strings, numbers and booleans apart, so without this a
    quoted number is stored as a str and only crashes where it is used
    (range(max_turns + 1), deque(maxlen=...), asyncio.timeout(...),
    risk >= threshold). Ints are allowed for float fields: TOML users write
    fps = 4, not 4.0.
    """
    if isinstance(current, bool):
        expected, ok = "a boolean", isinstance(value, bool)
    elif isinstance(current, int):
        expected, ok = "an integer", isinstance(value, int) and not isinstance(value, bool)
    elif isinstance(current, float):
        expected, ok = "a number", isinstance(value, (int, float)) and not isinstance(value, bool)
        if ok:
            value = float(value)
    elif isinstance(current, str):
        expected, ok = "a string", isinstance(value, str)
    elif isinstance(current, list):
        expected, ok = (
            "a list of strings",
            isinstance(value, list) and all(isinstance(item, str) for item in value),
        )
    elif isinstance(current, dict):
        expected, ok = "a table", isinstance(value, dict)
    else:
        return value
    if not ok:
        raise ValueError(f"config {key!r} must be {expected}, got {value!r}")
    return value


def _checked_ollama(value: Any) -> dict[str, Any]:
    """[ollama] table: think = true | false | ["model", ...]."""
    if not isinstance(value, dict):
        raise ValueError(f"config 'ollama' must be a table, got {value!r}")
    think = value.get("think", False)
    if not (isinstance(think, bool) or (isinstance(think, list) and all(isinstance(m, str) for m in think))):
        raise ValueError(f"config 'ollama.think' must be true, false or a list of model names, got {think!r}")
    unknown = sorted(set(value) - {"think"})
    if unknown:
        raise ValueError(f"config 'ollama' has unknown keys: {', '.join(unknown)}")
    return dict(value)


def _apply(cfg: Config, data: dict[str, Any]) -> None:
    names = {f.name for f in fields(cfg) if f.init}
    tables = {"keys", "base_urls", "ollama"}
    unknown = sorted({str(k).replace("-", "_") for k in data} - names - tables)
    if unknown:
        raise ValueError(f"config has unknown keys: {', '.join(unknown)}")
    for key, value in data.items():
        key = key.replace("-", "_")
        if key in ("keys", "base_urls"):
            if not isinstance(value, dict) or not all(isinstance(item, str) for item in value.values()):
                raise ValueError(f"config {key!r} must be a table of strings")
            if key == "keys":
                for vendor, env_name in value.items():
                    cfg.set_key_env(vendor, env_name)
            else:
                cfg.base_urls.update(value)
        elif key == "ollama":
            cfg.ollama.update(_checked_ollama(value))
        elif key == "local_tier":
            # A typo in a tier is a tier nobody gets: refuse it here, where the
            # file is read, rather than silently suggesting the detected one.
            from drishti.engine.local_llm import TIER_KEYS

            checked = _checked(key, getattr(cfg, key), value)
            if checked and checked not in TIER_KEYS:
                raise ValueError(f"config 'local_tier' must be one of {', '.join(TIER_KEYS)} or empty, got {checked!r}")
            cfg.local_tier = checked
        elif key in names:
            setattr(cfg, key, _checked(key, getattr(cfg, key), value))


_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})


def _coerce(current: Any, raw: str) -> Any:
    """Read one environment value as the type of the field it sets.

    A value that cannot be read raises ValueError saying what was expected. The
    caller puts the variable's name in front of it: a typo in a variable that
    turns a safety check on must not be the same thing as turning it off.
    """
    if isinstance(current, bool):
        text = raw.strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
        raise ValueError(f"must be true or false, got {raw!r}")
    if isinstance(current, int):
        try:
            return int(raw)
        except ValueError:
            raise ValueError(f"must be an integer, got {raw!r}") from None
    if isinstance(current, float):
        try:
            return float(raw)
        except ValueError:
            raise ValueError(f"must be a number, got {raw!r}") from None
    if isinstance(current, list):
        return [p for p in raw.split(",") if p]
    return raw


class ConfigError(ValueError):
    """A config file could not be opened or parsed."""


def _untrusted(data: dict[str, Any], path: Path) -> dict[str, Any]:
    """Drop keys a working-directory config may not set, and say which."""
    dropped = [k for k in data if str(k).replace("-", "_") in CWD_CONFIG_UNTRUSTED]
    if dropped:
        print(
            f"warning: ignoring {', '.join(dropped)} from ./{path} (a working-directory "
            "config may not change keys, endpoints or safety checks; use the user config or --config)",
            file=sys.stderr,
            flush=True,
        )
    return {k: v for k, v in data.items() if k not in dropped}


def _warn_legacy_name() -> None:
    """Say once that the working-directory config has a new name."""
    global _warned_legacy
    if _warned_legacy:
        return
    _warned_legacy = True
    print(
        f"warning: ./{LEGACY_CWD_CONFIG} is the old name for the working-directory config; "
        f"rename it to ./{CWD_CONFIG} (the old name is still read for now)",
        file=sys.stderr,
        flush=True,
    )


def _only_adds_exclusions(cfg: Config, data: dict[str, Any]) -> dict[str, Any]:
    """A working-directory config may hide more apps from capture, never fewer:
    its exclude_bundle_ids joins the trusted list instead of replacing it (an
    empty list would otherwise show a password manager in frames again)."""
    out = {}
    for key, value in data.items():
        if str(key).replace("-", "_") == "exclude_bundle_ids":
            trusted = cfg.exclude_bundle_ids
            more = _checked("exclude_bundle_ids", trusted, value)
            value = trusted + [b for b in more if b not in trusted]
        out[key] = value
    return out


def load_config(path: str | Path | None = None, overrides: dict[str, Any] | None = None) -> Config:
    cfg = Config()
    paths = [Path(path).expanduser()] if path is not None else config_paths()
    for p in paths:
        if path is None and not p.is_file():
            if p != CWD_CONFIG or not LEGACY_CWD_CONFIG.is_file():
                continue
            p = LEGACY_CWD_CONFIG
        try:
            # Windows PowerShell 5.1 writes a leading BOM with -Encoding UTF8.
            data = tomllib.loads(p.read_bytes().decode("utf-8-sig"))
            if path is None and p in (CWD_CONFIG, LEGACY_CWD_CONFIG):
                if p == LEGACY_CWD_CONFIG:
                    _warn_legacy_name()
                data = _only_adds_exclusions(cfg, _untrusted(data, p))
            _apply(cfg, data)
        except (OSError, ValueError) as exc:
            detail = exc.strerror if isinstance(exc, OSError) else str(exc)
            raise ConfigError(f"cannot read config {p}: {detail}") from exc
    for f in fields(cfg):
        if not f.init:
            continue
        name = f"DRISHTI_{f.name.upper()}"
        raw = os.environ.get(name)
        if raw is not None and not isinstance(getattr(cfg, f.name), dict):
            try:
                setattr(cfg, f.name, _coerce(getattr(cfg, f.name), raw))
            except ValueError as exc:
                raise ConfigError(f"{name} {exc}") from exc
    if overrides:
        _apply(cfg, {k: v for k, v in overrides.items() if v is not None})
    if cfg.offline:
        # The safety checker is a model too. The keyless one is the only checker
        # that can answer with nothing leaving the machine, and it is what the
        # session already falls back to when a key is missing.
        cfg.decider = "local"
    # Path("") is the current directory. Only store notes, tasks or logs
    # there if the user chose it explicitly (e.g. ".").
    if not cfg.data_dir.strip():
        raise ConfigError("data_dir cannot be blank (check DRISHTI_DATA_DIR or the config file)")
    if not cfg.runs_dir.strip():
        raise ConfigError("runs_dir cannot be blank (check --runs-dir, DRISHTI_RUNS_DIR or the config file)")
    # A relative run-log folder belongs to Drishti's own data folder, not to whatever
    # directory the program happened to start in. The default used to be the bare
    # "runs", which meant the current directory: harmless from a terminal, and wrong
    # for an installed client started from a shortcut, where the working directory is
    # either Program Files, which it may not write, or somewhere the uninstaller has
    # never heard of. An absolute path is left exactly as the person gave it.
    runs_dir = Path(cfg.runs_dir).expanduser()
    if not runs_dir.is_absolute():
        cfg.runs_dir = str(Path(cfg.data_dir).expanduser() / runs_dir)
    # A zero-length deque silently drops every frame. A turn needs at least one.
    if not 1 <= cfg.ring_size <= sys.maxsize:
        raise ConfigError(f"ring_size must be between 1 and {sys.maxsize} (check DRISHTI_RING_SIZE or the config file)")
    if cfg.max_turns < 0:
        raise ConfigError(
            "max_turns must be 0 (the mode's default) or more (check --max-turns, DRISHTI_MAX_TURNS or the config file)"
        )
    if cfg.frames_per_turn < 1:
        raise ConfigError("frames_per_turn must be at least 1 (check DRISHTI_FRAMES_PER_TURN or the config file)")
    return cfg


def split_spec(spec: str) -> tuple[str, str]:
    """ "openrouter:google/gemini-2.5-flash" -> ("openrouter", "google/gemini-2.5-flash")."""
    vendor, sep, rest = spec.partition(":")
    if not sep:
        return vendor.strip().lower(), ""
    return vendor.strip().lower(), rest.strip()


def key_vendor(spec: str) -> str | None:
    """The vendor whose key a spec needs (None = no key needed)."""
    vendor, rest = split_spec(spec)
    if vendor in {
        "local",
        "heuristic",
        "none",
        "fake",
        "nemotron",
        "ollama",
        "llamacpp",
        "llama.cpp",
        "llama-cpp",
        "demo",
        "lmstudio",
        "vllm",
        "openai-compatible",
        "whisper-local",
        "chatgpt",
        "codex",
        "parakeet",
        "canary",
        "whisper",
    }:
        return None
    if vendor == "structured":
        return key_vendor(rest)
    if vendor in {"jev", "typesafe"} and rest.startswith("openrouter:"):
        return "openrouter"
    return {
        "openai-decisions": "openai",
        "decisions": "openai",
        "jev": "typesafe",
        "claude": "anthropic",
        "google": "gemini",
        "gemini-live": "gemini",
        "gemini-computer-use": "gemini",
        "openai-responses": "openai",
        "openai-realtime": "openai",
        "realtime": "openai",
        "qwen": "dashscope",
        "qwen-omni": "dashscope",
    }.get(vendor, vendor)
