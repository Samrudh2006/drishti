"""The Drishti command line: what `drishti` runs.

One parser for everything the product does. The commands the engine needs
(`run`, `doctor`, `replay`, `bench`, `serve`, `mcp`, `notes`, `speech-model`,
`models`, `update`) came from the vendored CLI and behave as they did there; the
commands the product added (`make`, `do`, `status`, `skills`, `lessons`, `live`, `browser`
and the rest) are ours and keep their behaviour. `serve` is the vendored session
server, because `mcp` talks to the control channel it opens.

`doctor` reports configuration and never calls a model, so every sentence it gives about
a key is about a key that is not set - it cannot know that a key was rejected. A key that
exists and is refused is a failure, and its sentence is the provider's own
(`engine/provider/errors.py`). That is why the two cannot drift back together here, and
why the fixes below name the keyless routes before the key.
"""

from __future__ import annotations

from collections.abc import Iterator

import argparse
import asyncio
import ctypes
import errno
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from contextlib import aclosing
from pathlib import Path
from typing import Any, TextIO, cast

from . import APP_NAME, __version__, platform_hints
from .config import Config, ConfigError, ensure_config_dir, load_config, split_spec
from .config import key_vendor as _key_vendor
from .deliver import Refusal, build, route
from .free_models import FREE_VISION_MODELS, config_block
from .tasks import TaskOutcome, split_tasks, summarize

DEFAULT_PING_MODELS = {
    "openai": "openai:gpt-6-luna",
    "anthropic": "anthropic:claude-haiku-5-5",
    "gemini": "gemini:gemini-3.1-flash-lite",
    "openrouter": "openrouter:google/gemini-3.1-flash-lite",
    "deepseek": "deepseek:deepseek-flash",
}


# --------------------------------------------------------------------- helpers
def _apply_key_envs(cfg: Config, pairs: list[str] | None) -> None:
    for pair in pairs or []:
        vendor, sep, env = pair.partition("=")
        if not sep or not env:
            raise SystemExit(f"--key-env expects VENDOR=ENV_NAME, got {pair!r}")
        cfg.set_key_env(vendor.strip().lower(), env.strip())


def _config_from_args(args: argparse.Namespace) -> Config:
    overrides = {
        "provider": getattr(args, "provider", None),
        "decider": getattr(args, "decider", None),
        "max_turns": getattr(args, "max_turns", None),
        "fps": getattr(args, "fps", None),
        "display": getattr(args, "display", None),
        "stt": getattr(args, "stt", None),
        "stt_language": getattr(args, "stt_language", None),
        "runs_dir": getattr(args, "runs_dir", None),
        "pointer": getattr(args, "pointer", None),
    }
    cfg = load_config(getattr(args, "config", None), overrides)
    from drishti.audio.stt import normalize_language

    try:
        cfg.stt_language = normalize_language(cfg.stt_language)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    if getattr(args, "exclude_app", None):
        cfg.exclude_bundle_ids = list(cfg.exclude_bundle_ids) + list(args.exclude_app)
    _apply_key_envs(cfg, getattr(args, "key_env", None))
    return cfg


def _vendor_has_key(cfg: Config, spec: str) -> bool:
    key_vendor = _key_vendor(spec)
    return key_vendor is None or cfg.api_key(key_vendor) is not None


# ---------------------------------------------------------------------- doctor
def _perm_checks_windows() -> list[tuple[str, str, str]]:
    """Windows has no TCC-style permission prompts; report what applies."""
    rows = []
    try:
        from ctypes import windll  # type: ignore[attr-defined]

        elevated = bool(windll.shell32.IsUserAnAdmin())
    except Exception:
        elevated = False
    rows.append(("Screen capture", "ok", "capture (no permission prompt on Windows)"))
    rows.append(
        (
            "Input injection",
            "ok" if elevated else "limited",
            "--live" + ("" if elevated else " (elevated targets need running as administrator)"),
        )
    )
    try:
        import sounddevice  # noqa: F401

        rows.append(("Microphone", "ok", "--voice (optional extra installed)"))
    except Exception:
        rows.append(("Microphone", "not checked", "--voice needs pip install 'drishti[voice]'"))
    return rows


def _perm_checks_macos() -> list[tuple[str, str, str]]:
    rows = []
    # Ask before reporting. A row that says MISSING here then means "still refused"
    # rather than "nobody ever asked", which is what it meant before: macOS keeps
    # the answer, so asking on every doctor run prompts once and reads after that.
    try:
        from .act import perm

        perm.ask()
    except Exception:
        pass
    try:
        import Quartz as Q

        rows.append(("Screen Recording", "ok" if Q.CGPreflightScreenCaptureAccess() else "MISSING", "capture"))
        rows.append(
            (
                "Input Monitoring",
                "ok" if Q.CGPreflightListenEventAccess() else "MISSING",
                "user-input interrupt, Esc x2",
            )
        )
        rows.append(("Post events", "ok" if Q.CGPreflightPostEventAccess() else "MISSING", "--live injection"))
    except Exception as exc:
        rows.append(("Quartz", f"ERROR {exc}", ""))
    from .act.ax import is_trusted

    rows.append(("Accessibility", "ok" if is_trusted() else "MISSING", "AX inspect, --live injection"))
    try:
        import AVFoundation as AV

        status = AV.AVCaptureDevice.authorizationStatusForMediaType_(AV.AVMediaTypeAudio)
        names = {0: "not asked yet", 1: "restricted", 2: "DENIED", 3: "ok"}
        rows.append(("Microphone", names.get(int(status), str(status)), "--voice"))
    except Exception as exc:
        rows.append(("Microphone", f"unknown ({type(exc).__name__})", "--voice"))
    return rows


def _perm_checks() -> list[tuple[str, str, str]]:
    if sys.platform == "win32":
        return _perm_checks_windows()
    if sys.platform == "darwin":
        return _perm_checks_macos()
    # Linux has no TCC panes. Reporting them made `doctor` tell a Linux user to open
    # System Settings, so the rows describe what this host actually needs.
    rows = [
        (
            "Screen capture",
            "X display" if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") else "none",
            "capture (needs DISPLAY or WAYLAND_DISPLAY)",
        )
    ]
    # Injection on Linux is XTest, so the question is whether this session has an X
    # server that carries it - not whether a Windows module imported. Saying "needs a
    # Windows desktop" on a Linux box with a working X server was a false row.
    from drishti.act.linux import available as xtest_available

    if xtest_available():
        rows.append(("Input injection", "ok", "live injection (XTest)"))
    else:
        rows.append(("Input injection", "unavailable", "live injection needs an X server with XTest"))
    # Reading the tree and reading a text field back are two more questions a Linux
    # session has, and both need the accessibility bus rather than a permission pane.
    # A doctor that named only the display left a person with a client that captured
    # and clicked but could never name a control, and nothing said why.
    has_gdbus = shutil.which("gdbus") is not None
    has_bus = bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS"))
    if has_gdbus and has_bus:
        rows.append(("Element tree", "ok", "AT-SPI over gdbus"))
        rows.append(("Text read-back", "ok", "AT-SPI over gdbus"))
    else:
        missing = []
        if not has_gdbus:
            missing.append("gdbus (apt install libglib2.0-bin)")
        if not has_bus:
            missing.append("a session bus (start the client inside the desktop session)")
        rows.append(("Element tree", "unavailable", "; ".join(missing)))
        rows.append(("Text read-back", "unavailable", "; ".join(missing)))
    return rows


def _ping_specs(cfg: Config) -> list[str]:
    from drishti.engine.provider import VENDORS

    # Match adapters, not keys: Gemini Live shares a key with the text adapter.
    selected, _ = split_spec(cfg.provider)
    return [
        cfg.provider if VENDORS.get(selected) == VENDORS[vendor] else default
        for vendor, default in DEFAULT_PING_MODELS.items()
        if cfg.api_key(vendor)
    ]


async def _ping(spec: str, cfg: Config) -> tuple[bool, str]:
    from drishti.engine.provider import get_provider
    from drishti.engine.provider.base import Message

    try:
        p = get_provider(spec, cfg)
        t0 = time.perf_counter()
        first = None
        text = ""
        async for chunk in p.stream([Message("user", "Reply with the single word: ok")], max_tokens=20):
            if first is None:
                first = (time.perf_counter() - t0) * 1000
            text += chunk
        total = (time.perf_counter() - t0) * 1000
        if not text.strip():
            return False, "FAIL no text returned within the 20-token ping limit"
        return True, f"ok  first token {first or 0:.0f} ms, total {total:.0f} ms, reply {text.strip()[:20]!r}"
    except Exception as exc:
        return False, f"FAIL {type(exc).__name__}: {str(exc)[:160]}"


def _is_loopback(url: str) -> bool:
    import ipaddress
    from urllib.parse import urlparse

    host = (urlparse(url).hostname or "").strip().lower()
    if host in {"localhost", "::1"} or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _local_server_status(r: Any, url: str) -> str:
    if r.status_code != 200:
        return f"HTTP {r.status_code} ({url})"
    try:
        payload = r.json()
    except Exception:
        return f"unexpected response ({url})"
    if not isinstance(payload, dict) or "data" not in payload:
        return f"unexpected response ({url})"
    data = payload["data"]
    if data is None:
        return f"reachable at {url} (0 models)"
    if not isinstance(data, list):
        return f"unexpected response ({url})"
    return f"reachable at {url} ({len(data)} models)"


async def _local_servers(cfg: Config, transport: Any = None) -> list[tuple[str, str]]:
    import httpx

    out = []
    # Loopback servers skip HTTP(S)_PROXY: a proxy cannot reach this Mac's localhost.
    async with (
        httpx.AsyncClient(timeout=0.5, trust_env=False, transport=transport) as local_c,
        httpx.AsyncClient(timeout=0.5, transport=transport) as remote_c,
    ):
        for vendor in ("ollama", "lmstudio", "vllm"):
            try:
                url = cfg.base_url(vendor)
            except ValueError as exc:
                out.append((vendor, f"misconfigured: {exc}"))
                continue
            c = local_c if _is_loopback(url) else remote_c
            try:
                r = await c.get(f"{url}/models")
                out.append((vendor, _local_server_status(r, url)))
            except Exception:
                out.append((vendor, f"not running ({url})"))
    return out


LOCAL_SERVERS = {
    "ollama": ("Ollama", "ollama serve"),
    "lmstudio": ("LM Studio", "start the server in LM Studio"),
    "vllm": ("vLLM", "vllm serve <model>"),
}


def _local_up(local: list[tuple[str, str]]) -> set[str]:
    """Local servers that answered with at least one model: a server with none cannot run a turn."""
    return {v for v, s in local if s.startswith("reachable") and not s.endswith("(0 models)")}


KEY_ENV_FOR = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "vercel": "AI_GATEWAY_API_KEY",
}

# Drishti.app: provider names in Settings -> brain vendor. Keys live in the
# login Keychain (service ai.drishti.app, account = env var name) and reach
# only the brain the app starts, as that process's environment.
APP_ID = "ai.drishti.app"
# The service name before the rename. A key saved by an older Drishti.app is
# still found: the lookup tries APP_ID first and then this one, so nobody has
# to re-enter a key they already saved. Writing under APP_ID and removing the
# old item is the app's job (this tree never writes to the Keychain), and it
# can go from here once the app ships the migration.
LEGACY_APP_ID = "ai.vendored.app"
APP_PROVIDERS = {
    "openrouter": "openrouter",
    "openai": "openai",
    "anthropic": "anthropic",
    "gemini": "gemini",
    "deepseek": "deepseek",
    "vercel": "vercel",
    "vercel ai gateway": "vercel",
    "local": "ollama",
    "demo": "fake",
}
# Set by Drishti.app on the brain it starts: the key env var names it supplied
# from the Keychain (names only, never values). Present = the app started us.
APP_KEYS_ENV = "DRISHTI_APP_KEYS"


def app_keychain_service() -> str:
    return os.environ.get("DRISHTI_KEYCHAIN_SERVICE") or APP_ID


def app_keychain_services() -> list[str]:
    """The services to look in, in order: the app's, then the one it renamed from.

    An override names exactly one service: someone pointing the brain at their
    own item does not want a second guess behind it."""
    override = os.environ.get("DRISHTI_KEYCHAIN_SERVICE")
    return [override] if override else [APP_ID, LEGACY_APP_ID]


def _run_quiet(argv: list[str]) -> Any:
    import subprocess

    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None


def app_selection(run: Any = _run_quiet) -> tuple[str | None, bool | None]:
    """(provider picked in Drishti.app, is its key saved in the Keychain).

    Reads the app's settings and asks the Keychain whether an item exists
    (`security find-generic-password` without -g/-w: attributes only, the key
    is never read or printed, and there is no prompt)."""
    r = run(["/usr/bin/defaults", "read", APP_ID, "provider"])
    if r is None or r.returncode != 0 or not r.stdout.strip():
        return None, None
    name = r.stdout.strip()
    account = KEY_ENV_FOR.get(APP_PROVIDERS.get(name.lower(), ""))
    if account is None:
        return name, None
    k: Any = None
    for service in app_keychain_services():
        k = run(["/usr/bin/security", "find-generic-password", "-s", service, "-a", account])
        if k is not None and k.returncode == 0:
            return name, True
    return name, (None if k is None else False)


def selected_key_report(cfg: Config, app_provider: str | None, app_key_saved: bool | None) -> list[str]:
    """Plain words: the selected model, and whether its key is available. Never a key value."""
    lines = []
    from drishti import offline

    if offline.on(cfg):
        # Offline: the key of the hosted spec in the config is not the thing that
        # answers, so a FAIL on it would send a person to set a key for a model
        # this machine will not call.
        spec, _sentence = offline.spec_for(cfg)
        lines.append(
            f"Offline: on (offline = true). The model on this machine answers: {spec}. "
            "Hosted providers and network features are refused, and nothing leaves this machine."
        )
        return lines
    key_vendor = _key_vendor(cfg.provider)
    if key_vendor is None:
        lines.append(f"Selected model: {cfg.provider} (needs no key)")
    else:
        env = " or ".join(cfg.key_envs.get(key_vendor, [])) or f"a {key_vendor} key"
        src = cfg.api_key_source(key_vendor)
        lines.append(
            f"Selected model: {cfg.provider}. Its key {env} is available here (from ${src})."
            if src
            else f"Selected model: {cfg.provider}. FAIL: its key {env} is NOT set in this terminal, so every "
            "request to a brain started here fails."
        )
    if app_provider:
        account = KEY_ENV_FOR.get(APP_PROVIDERS.get(app_provider.lower(), ""))
        if account is None:
            lines.append(f"Drishti.app uses {app_provider}, which needs no key.")
        elif app_key_saved:
            lines.append(
                f"Drishti.app uses {app_provider}. Its key {account} is saved in the Keychain and goes "
                "only to the brain the app starts. A brain you start here reads this terminal instead."
            )
        elif app_key_saved is False:
            lines.append(
                f"FAIL: Drishti.app uses {app_provider}, but no {account} is saved in the app yet, so every "
                "request in the app fails. Paste it in Drishti > Settings > Models."
            )
        else:
            lines.append(f"Drishti.app uses {app_provider}; could not check the Keychain for {account}.")
    return lines


PERM_PANES = {
    "Screen Recording": (
        "Privacy_ScreenCapture",
        "Screen & System Audio Recording",
        "Drishti cannot see the screen, so the model gets no frames.",
    ),
    "Accessibility": ("Privacy_Accessibility", "Accessibility", "Drishti cannot press buttons or type in live mode."),
    "Input Monitoring": (
        "Privacy_ListenEvent",
        "Input Monitoring",
        "Esc twice (the stop key) and stop-on-touch do not work.",
    ),
    "Post events": ("Privacy_Accessibility", "Accessibility", "live mode cannot post clicks or keys."),
}


def _host_app() -> str:
    """Plain name of the app that owns this terminal's permissions."""
    term = os.environ.get("TERM_PROGRAM", "")
    return {
        "Apple_Terminal": "Terminal",
        "iTerm.app": "iTerm",
        "vscode": "Visual Studio Code (or Cursor)",
        "WezTerm": "WezTerm",
        "ghostty": "Ghostty",
        "WarpTerminal": "Warp",
    }.get(term, term or "your terminal app")


def doctor_fixes(
    perms: list[tuple[str, str, str]],
    key_vendors: set[str],
    local_up: set[str],
    cfg: Config,
    host_app: str = "your terminal app",
    app: tuple[str | None, bool | None] = (None, None),
) -> list[str]:
    """Plain-word fixes for what `doctor` found. Empty list = nothing to fix.

    `app` is app_selection(): the provider picked in Drishti.app and whether
    its key is saved. A keyed provider with no key fails every request, so it
    is always a fix, never "All good"."""
    fixes: list[str] = []
    for name, status, _why in perms:
        if name == "Microphone":
            if status == "DENIED":
                fixes.append(
                    f"Microphone is blocked for {host_app}. Only needed for --voice. Turn it on in "
                    "System Settings > Privacy & Security > Microphone, then restart the app."
                )
            continue
        if status == "ok" or name not in PERM_PANES:
            continue
        pane, label, effect = PERM_PANES[name]
        fixes.append(
            f"{name} is off, so {effect} Open System Settings > Privacy & Security > {label}, turn on "
            f"{host_app}, then quit and reopen it. Shortcut: "
            f"open 'x-apple.systempreferences:com.apple.preference.security?{pane}'"
        )
    vendor, _ = split_spec(cfg.provider)
    usable = bool(key_vendors) or bool(local_up)
    if not usable and sys.platform == "win32":
        fixes.append(
            "No model is reachable. Run a model with no key at all: drishti local names one this "
            "machine can run (start it with ollama serve). Or set $env:OPENROUTER_API_KEY in "
            "PowerShell. drishti free-models lists the OpenRouter models that cost nothing. "
            "For an offline demo run drishti run --provider fake:demo --text hi"
        )
    elif not usable and sys.platform != "darwin":
        fixes.append(
            "No model is reachable: no API key in the environment and no local server running. Pick one: "
            "drishti local names a model this machine can run with no key (start it with ollama serve), "
            "export OPENROUTER_API_KEY=... (one key, many models), or drishti free-models for the "
            "OpenRouter models that cost nothing. "
            "To try it with no model at all: drishti run --provider fake:demo --text hi"
        )
    elif not usable:
        fixes.append(
            "No model is reachable: no API key in the environment and no local server running. Pick one: "
            "drishti local names a model this machine can run with no key (start it with ollama serve), "
            "export OPENROUTER_API_KEY=... (one key, many models), drishti free-models for the OpenRouter "
            "models that cost nothing, or use your ChatGPT plan: install the Codex CLI, run codex login, "
            "then --provider chatgpt:. Using the app instead? Paste the key in Drishti.app > Settings > "
            "Models; the app hands it only to the brain it starts, not to this terminal. To try it with no "
            "model at all: drishti run --provider fake:demo --text hi"
        )
    elif not _vendor_has_key(cfg, cfg.provider):
        # The key's vendor, not the spec's: claude:... and openai-responses:...
        # need the Anthropic and OpenAI keys the app's providers use.
        key_vendor = _key_vendor(cfg.provider) or vendor
        env = KEY_ENV_FOR.get(key_vendor, f"the {key_vendor} key")
        alt = next((DEFAULT_PING_MODELS[v] for v in DEFAULT_PING_MODELS if v in key_vendors), None)
        hint = f", or use a model you have a key for: --provider {alt}" if alt else ""
        # The same order as the no-model fix: the route with no key, then the key that is
        # actually missing, then the one that bills nothing. Offering the key he already
        # has for another vendor was this branch's version of telling him the key is the
        # answer.
        fix = (
            f"The configured model {cfg.provider} needs {env}, which is not set. Run a model with no key "
            f"at all: drishti local names one this machine can run. Set {env} in your environment{hint}. "
            "drishti free-models lists the OpenRouter models that cost nothing."
        )
        app_name = app[0]
        if app_name and APP_PROVIDERS.get(app_name.lower()) != key_vendor:
            fix += f" This is only for a brain you start in this terminal: Drishti.app uses {app_name}."
        fixes.append(fix)
    elif vendor in LOCAL_SERVERS and vendor not in local_up:
        name, start = LOCAL_SERVERS[vendor]
        try:
            where = f" at {cfg.base_url(vendor)}"
        except ValueError:
            where = ""
        alt = next((f"--provider {v}:<model>" for v in LOCAL_SERVERS if v in local_up), None)
        alt = alt or next(
            (f"--provider {DEFAULT_PING_MODELS[v]}" for v in DEFAULT_PING_MODELS if v in key_vendors), None
        )
        hint = f", or use a model that is ready: {alt}" if alt else ""
        fixes.append(
            f"The configured model {cfg.provider} runs on {name}, which is not serving any model{where}. "
            f"Start it ({start}) and load a model{hint}."
        )
    app_name, app_key_saved = app
    app_account = KEY_ENV_FOR.get(APP_PROVIDERS.get((app_name or "").lower(), ""))
    if app_name and app_account and app_key_saved is False:
        fixes.append(
            f"Drishti.app uses {app_name}, which needs {app_account}, but none is saved in the app, so "
            f"every request in the app fails. Paste the key in Drishti > Settings > Models, or pick "
            "Local there to use Ollama on this machine with no key."
        )
    return fixes


def doctor_notes(cfg: Config) -> list[str]:
    """Things that work but could be better. Not problems."""
    notes = []
    if not _vendor_has_key(cfg, cfg.decider):
        notes.append(
            f"The safety checker {cfg.decider} has no key, so Drishti uses the offline 'local' checker. "
            "That works; set OPENAI_API_KEY for a smarter one."
        )
    return notes


def pointer_check(cfg: Config, probe: Any = None) -> tuple[str, str | None]:
    """(status line, fix or None) for the pointer lane. Sends no frames."""
    if not cfg.pointer or cfg.pointer.strip().lower() in ("off", "none"):
        return "off (optional: DRISHTI_POINTER=dexter and DRISHTI_DEXTER_URL=ws://host:port/ws)", None
    from drishti.engine.point import PointerError, pointer_url
    from drishti.engine.point.dexter import cleartext_remote
    from drishti.engine.point.dexter import probe as dexter_probe

    try:
        url = pointer_url(cfg.pointer, cfg)
    except PointerError as exc:
        return f"MISCONFIGURED: {exc}", f"The pointer lane is on but {exc}."
    try:
        status = asyncio.run((probe or dexter_probe)(url, cfg.api_key("dexter")))
    except PointerError as exc:
        return f"NOT REACHABLE: {exc}", (
            f"The pointer lane is on but no dexter-server answers at {url}. Start one (on a Mac: "
            "dexter-server serve --host 127.0.0.1 --port 8770 --device mlx), fix DRISHTI_DEXTER_URL, "
            "or unset DRISHTI_POINTER."
        )
    line = f"{url} ok, {status}"
    if cleartext_remote(url):
        line += " (WARNING: ws:// to another host sends app frames unencrypted; use wss:// or an SSH tunnel)"
    return line + ". Frames flow only from a client with a target app.", None


LOCAL_STT_START = (
    "whisper-server --host 127.0.0.1 --port 8178 --inference-path /v1/audio/transcriptions -l auto -m <model.bin>"
)


def voice_check(cfg: Config, probe: Any = None) -> tuple[str, str | None]:
    """(status line, fix or None) for speech-to-text. Sends no audio."""
    from drishti.audio.stt import LOCAL_VENDOR, language_name, probe_local

    vendor, _ = split_spec(cfg.stt)
    lang = f", language {language_name(cfg.stt_language)}" if cfg.stt_language else ", language auto"
    if vendor == "fake":
        return f"{cfg.stt} (scripted, no audio is sent anywhere){lang}", None
    if vendor != LOCAL_VENDOR:
        where = "sent to " + (cfg.base_url(vendor) or vendor)
        key = _key_vendor(cfg.stt)
        missing = key is not None and cfg.api_key(key) is None
        line = f"{cfg.stt}, audio is {where}{lang}" + (" (key missing)" if missing else "")
        fix = None
        if missing:
            assert key is not None
            fix = (
                f"Voice uses {cfg.stt}, which needs {KEY_ENV_FOR.get(key, 'a ' + key + ' key')}. Set it, or keep "
                "the voice on this machine with a local Whisper server: --stt whisper-local (README: Voice that stays on this machine)."
            )
        return line, fix
    base = cfg.base_url_unchecked(LOCAL_VENDOR)
    status = asyncio.run((probe or probe_local)(base))
    line = f"{cfg.stt}, audio stays on this machine: {status}{lang}"
    if status.startswith("answers"):
        return line, None
    if status.startswith("REFUSED"):
        return line, (
            f"The local speech-to-text URL is not on this machine ({base}). Set "
            "DRISHTI_WHISPER_LOCAL_BASE_URL=http://127.0.0.1:8178/v1."
        )
    return line, (
        f"Voice is set to stay on this machine, but no local Whisper server answers at {base}. "
        f"Start one (README: Voice that stays on this machine): {LOCAL_STT_START}"
    )


def chatgpt_plan_check(cfg: Config, find: Any = None, status: Any = None) -> tuple[str, str | None]:
    """(status line, fix or None) for "Use my ChatGPT plan". Runs only
    `codex login status` and reports its category: never a token, never the
    CLI's own output, and Codex's credential files are never opened."""
    from drishti.engine.provider import chatgpt

    codex = (find or chatgpt.find_codex)(cfg)
    selected = split_spec(cfg.provider)[0] in ("chatgpt", "codex")
    if not codex:
        if chatgpt.ownership_issue():
            line = "Codex CLI lookup skipped (file ownership checks unavailable on this platform)"
            fix: str | None = "Drishti cannot verify Codex CLI file ownership. Choose another provider."
            return line, fix if selected else None
        return (
            "Codex CLI not found (optional: lets Drishti use your ChatGPT plan, provider chatgpt:)",
            chatgpt.INSTALL_HINT if selected else None,
        )
    state = (status or chatgpt.login_status)(codex)
    words = {
        "chatgpt": "signed in with ChatGPT",
        "api-key": "signed in with an API key (not a ChatGPT plan)",
        "signed-out": "not signed in",
        "unknown": "sign-in state unknown",
    }[state]
    line = f"Codex CLI at {codex}, {words}" + ("; selected" if selected else "; use it with --provider chatgpt:")
    fix = None
    if selected and state in ("signed-out", "unknown"):
        fix = f"The ChatGPT plan is selected but the Codex CLI is {words}. {chatgpt.SIGN_IN_HINT}"
    return line, fix


def agent_accounts_check(detect: Any = None) -> list[str]:
    """`codex login status`, `claude auth status` and `agy login --status`, at
    once, each with a deadline; categories only, no credential file opened."""
    from drishti import accounts

    return accounts.summary((detect or accounts.detect)())


def _port_open(host: str, port: int) -> bool:
    import socket

    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex((host, port)) == 0


def cmd_doctor(args: argparse.Namespace) -> int:
    cfg = _config_from_args(args)
    print(f"drishti {__version__} doctor\n")
    print("Permissions (granted to the app that runs this terminal):")
    perms = _perm_checks()
    for name, status, why in perms:
        print(f"  {name:<17} {status:<14} {why}")
    try:
        from drishti._x11 import X11Error
        from drishti.capture.displays import cursor_position, list_displays
        from drishti.platforms import local_platform

        print("\nDisplays:")
        # The displays listed here are this machine's own, so this is the one place
        # where the local OS is the right question and the client's is not: a unit
        # describes the screen it was measured on.
        #
        # Not fixed here and not to be forgotten: when the client is a different
        # machine from the brain, this whole list is the brain's screens, so the
        # doctor is reporting the wrong displays, not merely the wrong unit.
        # Pixels on Windows and Linux, points on macOS: X11 has no backing scale.
        unit = "pt" if local_platform() == "macos" else "px"
        for d in list_displays():
            main = " main" if d.is_main else ""
            print(
                f"  id {d.display_id}{main}: origin ({d.x:.0f},{d.y:.0f}) {d.width_pt:.0f}x{d.height_pt:.0f} {unit} @{d.scale:g}x"
            )
        cx, cy = cursor_position()
        print(f"  cursor at ({cx:.0f},{cy:.0f})")
    except ModuleNotFoundError as exc:
        # The display list comes from Quartz on macOS, Win32 on Windows and XRandR on
        # Linux. A host missing the framework printed the interpreter's import error
        # as though it were a permission problem, which reads as "Drishti is broken
        # here" rather than "this host has no screen to capture".
        print(f"\nDisplays: not listed on this host (no display backend loaded; missing {exc.name})")
    except X11Error as exc:
        # Linux with no X server: the sentence a person can act on is the one that
        # names DISPLAY, not a traceback from a shared library.
        print(f"\nDisplays: not listed on this host ({exc})")
    except Exception as exc:
        print(f"\nDisplays: error {exc}")
    print("\nProvider keys (env var names only, values never printed):")
    for vendor in (
        "openai",
        "anthropic",
        "gemini",
        "openrouter",
        "deepseek",
        "vercel",
        "openai-compatible",
        "typesafe",
        "deepgram",
    ):
        src = cfg.api_key_source(vendor)
        status = f"found in ${src}" if src else "missing (" + " | ".join(cfg.key_envs.get(vendor, [])) + ")"
        print(f"  {vendor:<18} {status}")
    print("\nLocal OpenAI-compatible servers:")
    local = asyncio.run(_local_servers(cfg))
    for vendor, status in local:
        print(f"  {vendor:<18} {status}")
    print(f"\nConfigured: provider={cfg.provider} decider={cfg.decider} stt={cfg.stt}")
    selection = (None, None) if sys.platform == "win32" else app_selection()
    for line in selected_key_report(cfg, *selection):
        print(line)
    brain_up = _port_open("127.0.0.1", 8765)
    if sys.platform == "win32":
        how = "start with drishti serve"
    elif sys.platform == "darwin":
        how = "Drishti.app starts one by itself; by hand: drishti serve"
    else:
        # Drishti.app is the macOS app. On any other host the only way is the command.
        how = "by hand: drishti serve"
    print("Brain on 127.0.0.1:8765: " + ("running" if brain_up else f"not running ({how})"))
    failed_pings = []
    if args.ping:
        print("\nPing (tiny text requests, provider charges may apply):")
        specs = args.ping_spec or _ping_specs(cfg)
        for spec in specs:
            ok, message = asyncio.run(_ping(spec, cfg))
            print(f"  {spec:<40} {message}")
            if not ok:
                failed_pings.append(spec)
    point_line, point_fix = pointer_check(cfg)
    print(f"Pointer lane: {point_line}")
    voice_line, voice_fix = voice_check(cfg)
    print(f"Voice (speech-to-text): {voice_line}")
    plan_line, plan_fix = chatgpt_plan_check(cfg)
    print(f"ChatGPT plan: {plan_line}")
    # "on this Mac" was printed on every platform, so a Linux or Windows user was
    # told about a Mac they are not on. The list is the same question everywhere.
    here = {"darwin": "this Mac", "win32": "this PC"}.get(sys.platform, "this machine")
    print(f"Agent CLIs signed in on {here} (their own status command only):")
    for line in agent_accounts_check():
        print(f"  {line}")
    keys = {v for v in KEY_ENV_FOR if cfg.api_key(v)}
    up = _local_up(local)
    if "signed in with ChatGPT" in plan_line:
        up.add("chatgpt")  # the user's ChatGPT plan is a usable model with no key
    fixes = doctor_fixes(perms, keys, up, cfg, _host_app(), selection)
    if failed_pings:
        fixes.append(f"Check the ping results above for {', '.join(failed_pings)}. Verify the model name and access.")
    if point_fix:
        fixes.append(point_fix)
    if voice_fix:
        fixes.append(voice_fix)
    if plan_fix:
        fixes.append(plan_fix)
    for note in doctor_notes(cfg):
        print(f"\nNote: {note}")
    if not fixes:
        print('\nAll good. Try a safe dry run: drishti run --text "open the Downloads folder"')
    else:
        print(f"\nTo fix ({len(fixes)}):")
        for i, fix in enumerate(fixes, 1):
            print(f"  {i}. {fix}")
    print("\nThis machine:")
    engine_ok = True
    for name, ok, detail in _machine_checks():
        print(f"  {'OK ' if ok else 'FIX'} {name}: {detail}")
        if name == "engine":
            engine_ok = ok
    return 0 if engine_ok else 1


# ------------------------------------------------------------------------- run
def watch_user_input(brain: Any, executor: Any, loop: Any) -> Any:
    """Connect the CLI input monitor to the brain. Returns the monitor's
    on_user_input hook: each event goes to brain.interrupt on the loop. A
    type line stops only on a takeover the brain did not ignore (not on the
    keys that answer a terminal confirmation, which the raw monitor count
    would include).

    Our own injected input comes back through the same monitor, so a hook that
    forwarded everything would stop the run on the agent's own typing. The monitor
    passes the event's `extra` where the platform has one (the Windows hook reads it
    back as dwExtraInfo); an event carrying our signature is ignored, and an event
    without it is the person's however close it arrives to ours."""
    from .engine import inputtag

    executor.user_event_count = lambda: brain.takeovers

    def on_user_input(kind: str, keycode: int | None = None, extra: int | None = None) -> None:
        if inputtag.marked(extra):
            return
        loop.call_soon_threadsafe(brain.interrupt, f"user {kind}", keycode)

    return on_user_input


async def _run_async(args: argparse.Namespace, cfg: Config) -> int:
    from .act.backend import make_input_backend
    from .act.executor import Executor
    from drishti.brain import Brain, BrainConfig, Printer, timing_table
    from drishti.capture.backends import make_backend
    from drishti.capture.capturer import Capturer
    from drishti.capture.displays import cursor_position, pick_display
    from drishti.capture.gate import ChangeGate
    from drishti.capture.ring import FrameRing
    from drishti.clock import SessionClock
    from .decide import get_decider
    from drishti.engine.provider import get_provider
    from drishti.engine.provider._http import aclose_all
    from drishti.engine.appperms import AppPermissions
    from drishti.engine.gated import GatedSink
    from drishti.engine.safety import SafetyGate, terminal_confirm
    from drishti.killswitch import KillSwitch
    from drishti.engine.tasks import TaskStore
    from drishti.telemetry import Telemetry

    live = bool(args.live)
    clock = SessionClock()
    out = Printer(clock)
    tele = Telemetry(cfg.runs_dir, clock)
    mode = "LIVE" if live else "dry-run (nothing is injected)"
    out(f"drishti {__version__} | mode={mode} | session {tele.session_id}")

    # A provider or decider spec that names nothing used to reach the user as a
    # Python traceback: `drishti run --provider bogus:x` printed ValueError and
    # twenty frames of the interpreter. It is a mistyped argument, so it gets the
    # same treatment as any other: one sentence naming what is wrong and exit 2.
    # The terminal run is a session like the app's, so it gets the same provider:
    # the local model when one is named, when the machine is offline, or when the
    # named provider has no key and a vision model is already running here. It used
    # to build the hosted provider directly, so `drishti run` with a local model in
    # config and no key failed on the key while the app's session worked.
    from drishti import offline
    from drishti.engine import local_llm as local_llm_module
    from drishti.engine.local_llm import pair

    async def tell(sentence: str) -> None:
        out(sentence)

    try:
        if offline.on(cfg):
            spec, sentence = offline.spec_for(cfg)
            provider = get_provider(spec, cfg)
            if sentence:
                out(sentence)
        else:
            provider = pair(cfg, get_provider(cfg.provider, cfg), tell=tell)
    except ValueError as exc:
        out(f"provider: {exc}")
        tele.close()
        return 2
    decider_spec = cfg.decider
    if not _vendor_has_key(cfg, decider_spec):
        out(f"decider {decider_spec}: key missing, using offline 'local' decider")
        decider_spec = "local"
    try:
        decider = get_decider(decider_spec, cfg)
    except ValueError as exc:
        out(f"decider: {exc}")
        tele.close()
        return 2
    out(f"provider={provider.name} decider={getattr(decider, 'name', decider_spec)}")
    tele.event(
        "session",
        version=__version__,
        live=live,
        provider=provider.name,
        decider=decider_spec,
        config={k: v for k, v in cfg.public_dict().items() if k not in {"key_envs", "base_urls"}},
    )

    try:
        display = pick_display(cfg.display)
        backend = make_backend(args.capture_backend, cfg.exclude_bundle_ids)
    except Exception as exc:
        out(f"capture unavailable: {exc}")
        tele.close()
        return 2
    killswitch = KillSwitch()
    exec_backend = make_input_backend(live)
    executor = Executor(exec_backend, clock, killswitch, live=live)
    call_soon = asyncio.get_running_loop().call_soon_threadsafe

    def capture_lost() -> None:
        # Block new input immediately. Release held input on the planner
        # thread even if the model never sends another token.
        killswitch.trigger("screen capture failed")
        call_soon(executor.release_all)

    ring = FrameRing(cfg.ring_size)
    capturer = Capturer(
        backend,
        display,
        clock,
        ring,
        fps=cfg.fps,
        max_edge=cfg.max_edge,
        jpeg_quality=cfg.jpeg_quality,
        gate=ChangeGate(cfg.change_threshold, cfg.heartbeat_s),
        on_capture_lost=capture_lost,
    )
    unit = "px" if sys.platform == "win32" else "pt"
    out(
        f"capture: {backend.name} display {display.display_id} {display.width_pt:.0f}x{display.height_pt:.0f} {unit} "
        f"@{display.scale:g}x, <= {cfg.max_edge} px, {cfg.fps:g} fps max, change-gated"
    )
    capturer.start()

    gate = SafetyGate(
        decider,
        threshold=cfg.risk_threshold,
        timeout_s=cfg.risk_timeout_s,
        mode=cfg.risk_check if not live else "mutating",
        confirm=terminal_confirm,
        live=live,
        confirmations=cfg.confirmations and not getattr(args, "no_confirm", False),
        fast_path=cfg.risk_fast_path,
        # What this terminal run may do in each app, from the same file the window reads.
        permissions=AppPermissions.in_data_dir(cfg.data_dir),
    )
    # The question for reading the clipboard names where its contents go: a hosted
    # planner is an address, a model on this machine is not, and `drishti disclosure`
    # reads the same config the same way.
    from .disclosure import planner_destination

    gate.clipboard_destination = planner_destination(cfg, getattr(provider, "name", "") or "")

    async def _resolve_open(target: str) -> str | None:
        """What `open <target>` would open. A terminal run is always this machine."""
        from . import opening

        try:
            resolved = opening.resolve(target, apps=opening.app_index())
        except Exception:
            return None
        if not resolved.ok or resolved.target is None:
            return None
        return str(resolved.target)

    gate.open_resolver = _resolve_open
    tasks = TaskStore(Path(cfg.data_dir) / "tasks.sqlite", session=tele.session_id)
    gate.audit_preference = tasks.audit_approval
    from .act.ax import element_chain
    from .elements import ElementStore, ElementTable, parse_table
    from .intelligence import open_lessons, open_skills

    class _LocalElementStore(ElementStore):
        """Reads the foreground window's accessibility tree on Windows/Linux for terminal runs."""

        async def wait_for(
            self, seq: int, width: int, height: int, timeout: float = 0.3
        ) -> ElementTable | None:
            if sys.platform not in ("win32", "linux"):
                return await super().wait_for(seq, width, height, timeout=timeout)
            try:
                from .structure import reader as structure_reader

                found = await asyncio.to_thread(structure_reader.read_elements)
            except Exception as exc:
                self.note = f"elements unavailable ({type(exc).__name__}: {exc})"
                return self.for_frame(width, height)
            if not found:
                self.note = "elements: the reader ran and found nothing"
                return self.for_frame(width, height)
            sx = width / max(1, int(getattr(display, "width", width) or width))
            sy = height / max(1, int(getattr(display, "height", height) or height))
            rows = []
            for idx, el in enumerate(found[:400], start=1):
                rect = el.rect
                # An element the reader could not place has no rectangle, and a row built
                # from a missing one would put the control at the origin of the screen.
                if rect is None:
                    continue
                row: dict[str, Any] = {
                    "n": idx,
                    "role": el.role or "control",
                    "x": int(round(rect.x * sx)),
                    "y": int(round(rect.y * sy)),
                    "w": max(1, int(round(rect.width * sx))),
                    "h": max(1, int(round(rect.height * sy))),
                    "enabled": bool(el.enabled),
                }
                if el.name:
                    row["name"] = str(el.name)[:200]
                if el.value:
                    row["value"] = str(el.value)[:200]
                rows.append(row)
            try:
                table = parse_table(
                    {"table": f"local-{seq}", "frame_seq": int(seq), "frame": [int(width), int(height)], "elements": rows}
                )
            except ValueError as exc:
                self.note = f"elements table rejected ({exc})"
                return self.for_frame(width, height)
            self.put(table)
            return self.for_frame(width, height)

    brain = Brain(
        provider=provider,
        decider=decider,
        ring=ring,
        executor=GatedSink(executor, gate=gate, runs_dir=str(getattr(cfg, "runs_dir", "") or "")),
        gate=gate,
        clock=clock,
        telemetry=tele,
        tasks=tasks,
        killswitch=killswitch,
        printer=out,
        cursor=cursor_position,
        ax_chain=None if sys.platform == "win32" else element_chain,
        elements=_LocalElementStore() if sys.platform in ("win32", "linux") else None,
        # The same two the app's session hands its brain: a terminal run learns from
        # its failed lines and follows a skill exactly as the window does.
        lessons=open_lessons(cfg.data_dir),
        skills=open_skills(cfg.data_dir),
        config=BrainConfig(
            # The terminal run keeps the same work memory the window does: one folder,
            # so "do that again" finds what either of them did.
            data_dir=cfg.data_dir,
            max_turns=cfg.turns_for("drive" if live else "dry-run"),
            max_seconds=cfg.max_seconds,
            max_tokens=cfg.max_tokens,
            frames_per_turn=cfg.frames_per_turn,
            app_response_timeout_s=cfg.app_response_timeout_s,
            coordinate_space=cfg.coordinate_space,
            language=cfg.stt_language,
            done_needs_change=cfg.done_needs_change,
            done_model_verdict=cfg.done_model_verdict,
            model_call_timeout_s=cfg.model_call_timeout_s,
            model_first_token_s=cfg.model_first_token_s,
            direct_tools=cfg.direct_tools,
            artifact_dir=cfg.artifact_dir,
            dry_run=not live,
            show_events=not args.quiet,
            # A small local model with nothing behind it reads the compact prompt;
            # every other turn keeps the full one (local_llm.answers_alone).
            compact_prompt=local_llm_module.answers_alone(cfg),
        ),
    )

    monitor = None
    if not args.no_tap:
        from .act.interrupt import UserInputMonitor

        loop = asyncio.get_running_loop()
        on_user_input = watch_user_input(brain, executor, loop)

        def say_kill() -> None:
            loop.call_soon_threadsafe(out, "KILL SWITCH: Esc x2, stopping")

        monitor = UserInputMonitor(
            killswitch,
            on_user_input=on_user_input if live else None,
            on_kill=say_kill,
        ).start()
        brain.user_idle = monitor.idle_for
        if monitor.error:
            out(f"warning: {monitor.error}; Esc x2 and user-input interruption are OFF")
            if live:
                out("refusing --live without the input monitor")
                monitor.stop()
                tasks.close()
                tele.close()
                await aclose_all()
                capturer.stop()
                return 2
        else:
            out(
                "input tap on: Esc twice within 1 s stops everything"
                + ("; your input pauses the agent" if live else "")
            )

    task_text = args.text
    voice_task = None
    try:
        if args.voice or args.voice_file:
            from drishti.audio.voice import TranscriptionFailed, VoiceDecisionFailed

            try:
                task_text = await _voice_start(args, cfg, decider, brain, out)
            except TranscriptionFailed as exc:
                out(
                    f"speech-to-text failed: {exc}; check the speech-to-text service, its key and the network. Nothing to do"
                )
                return 3
            except VoiceDecisionFailed:
                out(
                    "voice decision failed. Speech was transcribed, but the model could not tell "
                    "whether you were addressing Drishti. Check --decider and try again."
                )
                return 3
            except Exception as exc:
                out(f"voice input unavailable: {exc}")
                return 2
            if task_text is None:
                # Say what was heard before saying nothing was addressed to us: the two are
                # different facts, and a person with a microphone and a check that wants to
                # know whether the recogniser worked both need the first one.
                heard = getattr(brain, "_voice_heard", None) or []
                for line in heard:
                    out(f"voice heard: {line!r}")
                out("no utterance addressed to the agent; nothing to do")
                return 1
            voice_task = brain._voice_task  # type: ignore[attr-defined]
        if not task_text:
            out("nothing to do: pass --text or --voice/--voice-file")
            return 2
        # The database outlives this process. A new request owns its notes,
        # even if a previous command left an unfinished task active.
        request = tasks.add(task_text, activate=True)
        brain.note_task_id = request.id
        out(f"task: {task_text}")
        result = await brain.run(task_text)
    except KeyboardInterrupt:
        killswitch.trigger("Ctrl+C")
        raise
    else:
        # The planner can activate another task or finish this one explicitly.
        if result.status == "done" and (record := tasks.get(request.id)) and record.status != "done":
            tasks.done(request.id)
    finally:
        executor.release_all()
        capturer.stop()
        if monitor:
            monitor.stop()
        if voice_task:
            voice_task.cancel()
        await aclose_all()

    if result.status == "unverified":
        out(
            f"result: unverified after {result.turns} turn(s), {result.commands} command(s); "
            f"model claimed: {result.summary}"
        )
        out(f"  why: {result.error}")
    else:
        out(
            f"result: {result.status} after {result.turns} turn(s), {result.commands} command(s)"
            + (f": {result.summary}" if result.summary else "")
            + (f" [{result.error}]" if result.error else "")
        )
    print(
        "\nPer-action clocks (ms): obs=observation net=transport inf=inference line=writing the line "
        "disp=dispatch app=app response fb=feedback"
    )
    print(timing_table(result.timings))
    cs = capturer.stats
    print(
        f"\ncapture: {cs['grabs']} grabs, {cs['kept']} kept by change gate, last grab {cs['grab_ms']} ms, "
        f"encode {cs['encode_ms']} ms" + (f", errors {cs['errors']} ({capturer.last_error})" if cs["errors"] else "")
    )
    print(f"log: {tele.path}")
    tele.close()
    tasks.close()
    ok = {"done", "asked", "max_turns"} | ({"unverified"} if not live else set())  # dry-run cannot verify
    return 0 if result.status in ok else 1


async def _voice_start(args: argparse.Namespace, cfg: Config, decider: Any, brain: Any, out: Any) -> Any:
    """Start the voice pipeline; return the first utterance addressed to us
    (possibly a partial, before the user finished speaking)."""
    from drishti.audio.stt import choose_spec, make_stt
    from drishti.audio.voice import VoicePipeline
    from drishti.audio.sources import mic_chunks, wav_chunks
    from drishti.audio.stt import missing_key
    from drishti.audio.voice import TranscriptionFailed, VoiceDecisionFailed

    # The recogniser that can actually answer: a speech model on this machine when
    # the named one has no key, and one sentence saying so. Only when neither exists
    # does voice refuse, and then the sentence names both routes that need no key.
    stt_spec, stt_note = choose_spec(cfg)
    try:
        stt = make_stt(stt_spec, cfg)
    except ValueError as exc:  # unknown spec, or a local STT URL that is not loopback
        raise SystemExit(f"speech-to-text: {exc}") from None
    if missing_key(stt):
        # Listening without a key turns every utterance into a failure that a
        # live microphone never reports: refuse before recording anything.
        raise SystemExit(f"{stt_note} Nothing was recorded.")
    if stt_note:
        out(stt_note)
    first: asyncio.Future[str | None] = asyncio.get_running_loop().create_future()

    def on_intent(text: str) -> None:
        out(f"voice intent: {text!r}")
        brain.task_from_partial = True
        if not first.done():
            first.set_result(text)

    def on_final(text: str) -> None:
        out(f"voice final: {text!r}")
        brain.add_utterance(text)

    pipe = VoicePipeline(stt, decider, partial_every_s=cfg.partial_every_s, on_intent=on_intent, on_final=on_final)
    source: Any = wav_chunks(args.voice_file, realtime=True) if args.voice_file else mic_chunks()
    out(f"voice: {'file ' + args.voice_file if args.voice_file else 'microphone'} -> VAD -> {stt.name}")

    async def mic_with_feedback() -> Any:
        # A microphone has no end of file. Report each kind of final failure
        # once while waiting for the first request, then let the user retry.
        warned_stt = warned_decision = False
        async for chunk in source:
            yield chunk
            if first.done():
                continue
            if not warned_stt and pipe.stt_failures:
                out(f"speech-to-text failed ({pipe.stt_failures[-1]}). Check --stt. Still listening.")
                warned_stt = True
            if not warned_decision and pipe.had_final_decision_failure:
                out(
                    "voice decision failed. Drishti could not tell if you were addressing it. "
                    "Check --decider. Still listening."
                )
                warned_decision = True

    async def run_pipe() -> None:
        try:
            async with aclosing(source):
                await pipe.run(source if args.voice_file else mic_with_feedback())
        except asyncio.CancelledError:
            first.cancel()
            raise
        except Exception as exc:
            if not first.done():
                first.set_exception(exc)
            elif not first.cancelled():
                out(f"voice input stopped: {exc}")
        else:
            if not first.done():
                if pipe.stt_failures:
                    # Speech was heard and could not be transcribed: not the
                    # same as silence (public issue #166).
                    n, reasons = len(pipe.stt_failures), ", ".join(dict.fromkeys(pipe.stt_failures))
                    first.set_exception(
                        TranscriptionFailed(
                            f"{stt.name} could not transcribe {n} utterance{'s' if n > 1 else ''} ({reasons})"
                        )
                    )
                elif pipe.had_final_decision_failure:
                    first.set_exception(VoiceDecisionFailed())
                else:
                    first.set_result(None)

    worker = asyncio.create_task(run_pipe())
    brain._voice_task = worker
    # The pipeline's own record of what it heard, so a caller can say it after the fact.
    # getattr, because a pipeline that does not keep one is still a pipeline.
    brain._voice_heard = getattr(pipe, "heard", [])
    try:
        return await first
    except asyncio.CancelledError:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        raise


def cmd_run(args: argparse.Namespace) -> int:
    cfg = _config_from_args(args)
    if args.voice or args.voice_file:
        from drishti.audio import local_speech

        if local_speech.is_local(cfg.stt) and (why := local_speech.problem(cfg.stt)):
            print(f"error: {why}", file=sys.stderr)
            return 2
    if args.live:
        if split_spec(cfg.provider)[0] == "fake":
            print(
                f"refusing --live: {cfg.provider} is a scripted model that does not look at the screen, "
                "so it runs in dry-run only. Pick a real model for --live."
            )
            return 2
        if sys.platform == "win32" and args.no_tap:
            print("Windows live input requires the Esc and user-input hooks. Remove --no-tap.")
            return 2
    # Before the live confirmation and before capture starts.
    if not (args.voice or args.voice_file or (args.text or "").strip()):
        print("nothing to do: pass --text or --voice/--voice-file")
        return 2
    if args.live:
        cfg.dry_run = False
        if not args.yes_live:
            print("LIVE mode moves your mouse and types on this computer. Esc twice stops it.")
            try:
                answer = input("Type 'live' to continue: ")
            except EOFError:
                print("aborted: no terminal to type the confirmation in; use --yes-live to skip it")
                return 2
            if answer.strip() != "live":
                print("aborted")
                return 2
    try:
        return asyncio.run(_run_async(args, cfg))
    except KeyboardInterrupt:
        print("\nstopped (Ctrl+C); held keys released")
        return 130


# ------------------------------------------------------------------------ undo
def cmd_undo(args: argparse.Namespace) -> int:
    """Take back the last action the agent took, or the last few.

    It reads the same journal the loop writes and sends its reversals through the same
    executor a live run uses, so there is one record of what happened and one path for
    input. The safety gate is not asked, on purpose: the gate asks whether an action may
    run at all, and this one may run only when the field itself proves it is still the
    field that was typed into, which is a stronger question than a model's opinion.

    Nothing here writes a reversal it did not attempt: a refusal and a "nothing to put
    back" are written to the journal as their own lines, because a log that shows the
    action and not the refusal to take it back is the half-truth this exists to fix.
    """
    from drishti.engine.journal import Journal, records
    from drishti.engine.undo import SILENT, Undoer, entries, preview

    cfg = _config_from_args(args)
    path = Path(cfg.runs_dir) / "journal.jsonl"
    if not path.exists():
        print(f"nothing to take back: there is no action journal at {path}")
        return 1
    broken = Journal(path).verify()
    if broken is not None:
        # The chain is what says which line is the last one. Without it the wrong action
        # could be reversed, so this is the one case that must not guess.
        print(
            f"the journal does not follow at line {broken}, so I cannot tell which action was last. Nothing was touched."
        )
        return 2
    if not [entry for entry in entries(records(path)) if entry.verb not in SILENT]:
        print("nothing to take back: the journal holds no action yet")
        return 1

    last = max(1, int(args.last or 1))
    if args.dry_run:
        print("preview only; nothing is sent and nothing is written")
        for item in preview(Journal(path), last):
            print(f"  {item.sentence}")
        return 0

    from drishti.act.backend import make_input_backend
    from drishti.act.executor import Executor
    from drishti.clock import SessionClock
    from drishti.engine.commands import Command
    from drishti.engine.focusfield import read as read_field
    from drishti.engine.gated import GatedSink
    from drishti.engine.safety import SafetyGate
    from drishti.killswitch import KillSwitch

    try:
        backend = make_input_backend(True)
    except RuntimeError as exc:
        print(f"nothing was taken back: {exc}")
        return 2
    gate = SafetyGate()
    executor = GatedSink(Executor(backend, SessionClock(), KillSwitch(), live=True), gate=gate, runs_dir=str(cfg.runs_dir or ""))

    def send(key: str) -> str | None:
        command = Command(verb="press", args={"keys": [key]}, raw=f"press {key}")

        async def _send_guarded() -> str | None:
            assessment = await gate.assess(command, None, f"undo press {key}")
            decision = await gate.finalize(command, assessment)
            if decision.action != "allow":
                return str(decision.reason or "refused by safety gate")
            result = await executor.execute(command, None)
            error = getattr(result, "error", None)
            return str(error) if error else None

        return asyncio.run(_send_guarded())

    taken = Undoer(Journal(path), send, read_field, report=print).undo(last)
    if not taken:
        print("nothing to take back")
        return 1
    return 0 if any(item.sent for item in taken) else 1


# ----------------------------------------------------------------------- watch
def cmd_watch(args: argparse.Namespace) -> int:
    """Say when something appears on screen, and say nothing until it does.

    A watch is a condition, not a clock: the person asked to hear about the thing
    appearing, and a schedule that fires whether or not it appeared is a timer they
    did not ask for. The rule that decides when to speak lives in `engine/watch.py`,
    including why a sighting has to survive before it counts.

    Nothing here takes the screen: the reads are the window list, an accessibility walk
    and a folder listing, and the announcement is a line on this terminal. The same
    module is what a session uses, so the rule proved here is the rule the product runs.
    """
    from .engine.watch import CONFIRM_S, INTERVAL_S, Files, FolderDesk, Phrase, Watch, Window, WindowsDesk

    words = " ".join(args.words).strip()
    if not words and not args.file:
        print("nothing to watch for: give a phrase, a window title or a folder")
        return 2
    if args.file:
        condition: Any = Files(folder=args.file, words=words)
        desk: Any = FolderDesk(args.file)
    elif args.title:
        condition = Window(words)
        desk = WindowsDesk()
    else:
        condition = Phrase(words, window=args.window or "")
        desk = WindowsDesk()
    if not args.file and sys.platform != "win32":
        print(
            "watching the screen needs Windows: the window list and the accessibility text are read with "
            "Win32 and UI Automation. Watching a folder works here with --file."
        )
        return 2

    def say(sentence: str) -> None:
        print(f"watch: {sentence}", flush=True)

    watching = lambda: print(f"watching for {condition.sentence()}", flush=True)  # noqa: E731
    watch = Watch(
        condition,
        desk,
        notify=say,
        watching=watching,
        interval_s=args.interval if args.interval is not None else INTERVAL_S,
        confirm_s=args.confirm if args.confirm is not None else CONFIRM_S,
        timeout_s=args.timeout or 0.0,
        repeat=bool(args.repeat),
    )
    # The line is printed by the watch itself, after its first sample: "watching for X"
    # is then true of a watch that has started, not of one about to start.
    try:
        ending = watch.run()
    except KeyboardInterrupt:
        watch.stop()
        print("stopped watching")
        return 130
    print(ending.sentence)
    return 0 if ending.kind == "fired" else 1


# --------------------------------------------------------------------- handoff
# A desktop read is a call into another program's window tree, and a program that has
# stopped pumping its message queue will never answer. Ten seconds is longer than any
# healthy read and shorter than a person's patience.
HANDOFF_SCREEN_TIMEOUT_S = 10.0


def _screen_within(desk: Any, seconds: float) -> Any | None:
    """The desk's reading, or None if it did not answer inside `seconds`.

    The work runs on a daemon thread so a read that never returns cannot hold the
    command open: the thread is abandoned, the process still exits, and the caller says
    what it could not find out. Without this, `drishti handoff` on the Windows runner
    never printed anything at all.
    """
    answer: list[Any] = []

    def read() -> None:
        try:
            answer.append(desk.screen())
        except Exception:
            answer.append(None)

    worker = threading.Thread(target=read, name="handoff-screen", daemon=True)
    worker.start()
    worker.join(seconds)
    return answer[0] if answer else None


def cmd_handoff(args: argparse.Namespace) -> int:
    """Show the task that was stopped part-way, and what changed since.

    Read-only unless `--clear`. What resuming means is decided when the person says
    "continue": this command is how they can see what is waiting before they do, in the
    same words the model will be told.
    """
    from .engine.handoff import Store, WindowsDesk, drift

    cfg = _config_from_args(args)
    store = Store(Path(cfg.runs_dir) / "handoff.json")
    if args.clear:
        store.clear()
        print("forgotten: there is nothing waiting to be handed back")
        return 0
    checkpoint = store.load()
    if checkpoint is None:
        print("nothing is waiting to be handed back")
        return 1
    print(f"stopped: {checkpoint.task!r} ({checkpoint.reason})")
    for step in checkpoint.steps:
        mark = "done" if step.verified else ("sent, not confirmed" if step.sent else "failed")
        print(f"  {mark}: {step.line}")
    if sys.platform != "win32":
        # The window list and the focused field are Windows reads. On a machine without
        # them the checkpoint is still readable and the drift is not, and saying "these
        # windows closed" about a desktop nothing could read would be a lie.
        print("since then: I cannot read this machine's windows, so I cannot say what changed")
    else:
        now = _screen_within(WindowsDesk(), HANDOFF_SCREEN_TIMEOUT_S)
        if now is None:
            # A read-only command must not wait forever for a desktop that will not
            # answer. The Windows lane proved it does: `drishti handoff` on a runner sat
            # in this line until a thirty-minute step timeout ended the run, so the
            # checkpoint a person asked to see was never printed either.
            print(
                "since then: the windows could not be read within "
                f"{HANDOFF_SCREEN_TIMEOUT_S:.0f}s, so I cannot say what changed"
            )
        else:
            moved = drift(checkpoint.screen, now)
            print("since then: " + ("; ".join(moved.sentences()) or "nothing moved"))
    print('say "continue" to hand it back')
    return 0


# ---------------------------------------------------------------------- replay
def cmd_replay(args: argparse.Namespace) -> int:
    from drishti.brain import timing_table
    from drishti.clock import ActionTiming
    from drishti.telemetry import RunRecordError, iter_run

    def emit(text: str, *, file: TextIO = sys.stdout) -> None:
        # Redirected Windows streams may use a code page that can't represent the log.
        try:
            print(text, file=file)
        except UnicodeEncodeError:
            safe = text.encode(file.encoding, errors="backslashreplace").decode(file.encoding)
            print(safe, file=file)

    path = Path(args.run)
    if path.is_dir():
        latest = max(
            (entry for entry in path.glob("*.jsonl") if entry.is_file()),
            key=lambda entry: (entry.stat().st_mtime_ns, entry.name),
            default=None,
        )
        if latest is None:
            emit(f"no runs in {path}")
            return 1
        path = latest
    events = []
    incomplete = False
    try:
        for event in iter_run(path):
            events.append(event)
    except RunRecordError as exc:
        if not exc.unterminated or not events:
            emit(f"cannot replay {path}: {exc}", file=sys.stderr)
            return 1
        incomplete = True
        emit(
            f"warning: {path}: {exc} at the end of the log; showing complete records only",
            file=sys.stderr,
        )
    except OSError as exc:
        emit(f"cannot replay {path}: {exc.strerror}", file=sys.stderr)
        return 1
    timings = []
    emit(f"replay {path}")
    for ev in events:
        kind = ev["type"]
        if kind == "session":
            emit(f"session: provider={ev.get('provider')} decider={ev.get('decider')} live={ev.get('live')}")
        elif kind == "turn":
            emit(f"[{ev['t']:7.3f}] turn {ev['turn']} frame #{ev['frame_seq']}")
        elif kind == "turn_done":
            for line in (ev.get("text") or "").splitlines():
                if line.strip():
                    emit(f"           | {line}")
        elif kind == "timing":
            fields: dict[str, Any] = {k: ev.get(k) for k in ActionTiming.__dataclass_fields__}
            timings.append(ActionTiming(**fields))
        elif kind == "run_done":
            emit(f"[{ev['t']:7.3f}] {ev['status']}: {ev.get('summary', '')}")
    if timings:
        emit("\n" + timing_table(timings))
    return 1 if incomplete else 0


# --------------------------------------------------------------------- journal
def cmd_journal(args: argparse.Namespace) -> int:
    """Read the action journal back, in order, and do nothing else.

    This is the read side of the file `drishti replay` does not touch: one line per
    action, each chained to the one before it. The only things it can do are print
    the lines and write the page it was asked for - it sends no input, calls no
    model and looks at no screen - so a person can look back at a run without the
    look being able to change anything.
    """
    from drishti.journal_view import as_dict, moment, read, render_text, write_html

    if args.last is not None and args.last < 0:
        print("error: --last takes a count, and a negative one is not a count", file=sys.stderr)
        return 2
    if args.journal_path:
        path = Path(args.journal_path)
    else:
        path = Path(_config_from_args(args).runs_dir) / "journal.jsonl"
    try:
        since = moment(args.since) if args.since else None
        until = moment(args.until) if args.until else None
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    replay = read(path).within(since, until, args.last)
    if args.json:
        print(json.dumps(as_dict(replay), ensure_ascii=False, indent=1))
        return 1 if replay.missing else 0
    if args.html:
        if replay.missing:
            print(f"no journal at {path}: nothing to replay, and no page written")
            return 1
        out = write_html(replay, Path(args.html))
        print(f"{len(replay.steps)} actions, chain {replay.chain}")
        print(f"wrote {out}")
        return 0
    print(render_text(replay))
    return 1 if replay.missing else 0


def cmd_recall(args: argparse.Namespace) -> int:
    """Ask the action journal a question, in the language it was asked in.

    This is the read side of the journal with a question in front of it: it opens the
    file, answers from the lines that are in it, and prints the answer with what it read
    and what it could not tell apart. It sends no input, calls no model and looks at no
    screen, so an answer cannot be a guess at what probably happened.

    Exit 1 when there is no journal to read or the question is not one the record can
    answer, so a script can tell an answer from a sentence about why there is none.
    """
    from drishti.history import answer, as_dict, render

    path = Path(args.journal) if args.journal else Path(_config_from_args(args).runs_dir) / "journal.jsonl"
    found = answer(args.question, path)
    if args.json:
        print(json.dumps(as_dict(found), ensure_ascii=False, indent=1))
    else:
        print(render(found))
    return 0 if found.known and not found.missing else 1


# ------------------------------------------------------------------------ look
def cmd_enrol(args: argparse.Namespace) -> int:
    """Learn this machine's speaker, or say who is enrolled, or forget them.

    The recording is the person's own voice and it stays on this machine: one file of
    eight numbers beside the rest of the state, written only by this command. Nothing is
    sent anywhere, and the microphone is opened only for the seconds this asks for.

    Exit 1 when nothing could be enrolled (no microphone, no speech in the recording), so
    a person can tell "it did not hear me" from "it heard me".
    """
    from drishti.voice import speaker

    path = speaker.profile_path()
    if args.status or args.forget:
        if args.forget:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            print(f"forgot the enrolled voice: {path} is gone" if not path.exists() else "could not forget it")
            return 0
        gate = speaker.load_gate(path=path)
        state = speaker.as_dict(gate)
        if args.json:
            print(json.dumps({"profile": str(path), **state}))
            return 0
        if state["switched_off"]:
            print(f"the voice gate is switched off ({speaker.ENV_SWITCH}=off), so every voice is answered")
        elif state["active"]:
            print(f"your voice is enrolled: {state['enrolled_blocks']} blocks in {path}")
        else:
            print(f"no voice is enrolled yet: run `drishti enrol` to record one ({path})")
        return 0

    import asyncio

    from drishti.audio.sources import mic_chunks

    blocks: list[bytes] = []
    print(f"recording {args.seconds:.0f} s of your voice. Say something you would say to Drishti.", flush=True)

    async def record() -> None:
        wanted = int(args.seconds * 1000 / 200)
        async for pcm, _rate in mic_chunks():
            blocks.append(pcm)
            if len(blocks) >= wanted:
                return

    try:
        asyncio.run(record())
    except RuntimeError as exc:
        print(f"could not record: {exc}", flush=True)
        return 1
    try:
        enrolment = speaker.Enrolment.from_blocks(blocks, source="drishti enrol")
    except ValueError as exc:
        print(f"nothing was enrolled: {exc}", flush=True)
        return 1
    enrolment.save(path)
    if args.json:
        print(json.dumps({"profile": str(path), "blocks": enrolment.blocks}))
        return 0
    print(f"enrolled your voice from {enrolment.blocks} blocks of speech: {path}")
    print("A turn now starts on your voice. `drishti enrol --forget` deletes it, and")
    print(f"{speaker.ENV_SWITCH}=off turns the gate off without deleting anything.")
    return 0


def cmd_look(args: argparse.Namespace) -> int:
    """Answer a question about what is on this screen, with a model on this machine.

    This is the answering half of the product, reachable the way the acting half is: a
    person asks, and it answers. The picture is taken, read once by the local vision
    model and dropped - nothing is written to disk, nothing is sent anywhere else, and
    no input is posted, so an answer cannot change anything.

    Exit 1 when the question was not answered (no local model, a password field that may
    have focus, no screen, no reply), so a script can tell an answer from the sentence
    that says why there is none.
    """
    from drishti import screenanswer

    built = screenanswer.for_this_machine(_config_from_args(args))
    found = asyncio.run(built.answer(args.question))
    if args.json:
        print(json.dumps(
            {
                "state": found.state,
                "answered": found.answered,
                "answer": found.text,
                "model": found.model,
                "frame_sent": found.frame_sent,
            },
            ensure_ascii=False,
            indent=1,
        ))
    else:
        print(found.text)
    return 0 if found.answered else 1


# ----------------------------------------------------------------------- bench
def cmd_bench(args: argparse.Namespace) -> int:
    if args.target == "live" and sys.platform == "win32":
        print("bench live runs on macOS only: it drives the macOS capture path", file=sys.stderr)
        return 2
    if args.target == "live":
        from drishti.bench_live import bench_live

        cfg = _config_from_args(args)
        try:
            return asyncio.run(bench_live(args, cfg))
        except KeyboardInterrupt:
            return 130
    from drishti.capture.backends import make_backend
    from drishti.capture.displays import pick_display
    from drishti.capture.gate import encode_jpeg

    cfg = _config_from_args(args)
    try:
        display = pick_display(cfg.display)
        backend = make_backend(args.capture_backend, cfg.exclude_bundle_ids)
    except Exception as exc:
        print(f"capture unavailable: {exc}", file=sys.stderr)
        return 2
    grabs, encs, sizes = [], [], []
    for _ in range(args.n):
        t0 = time.perf_counter()
        img = backend.grab(display, cfg.max_edge)
        t1 = time.perf_counter()
        jpeg = encode_jpeg(img, cfg.jpeg_quality)
        t2 = time.perf_counter()
        grabs.append((t1 - t0) * 1000)
        encs.append((t2 - t1) * 1000)
        sizes.append(len(jpeg))

    def med(xs: list[Any]) -> Any:
        return sorted(xs)[len(xs) // 2]

    print(
        f"capture {backend.name}: {img.width}x{img.height}, grab median {med(grabs):.1f} ms, "
        f"jpeg q{cfg.jpeg_quality} median {med(encs):.1f} ms, {med(sizes) // 1024} KB"
    )
    if args.provider:
        for _ in range(args.provider_n):
            _, message = asyncio.run(_ping(args.provider, cfg))
            print(f"{args.provider}: {message}")
    return 0


# ---------------------------------------------------------------------- models
def cmd_models(args: argparse.Namespace) -> int:
    """Public model list of OpenRouter or Vercel AI Gateway, no key sent.

    With no `--provider` this is the command it always was: the free vision
    models, exactly as `free-models` prints them. The catalog needs a vendor to
    list, so asking for one is how you get it.
    """
    if not getattr(args, "catalog_vendor", None):
        return _cmd_free_models(args)
    from drishti import catalog

    cfg = _config_from_args(args)
    try:
        cat = catalog.load(args.catalog_vendor, cfg, refresh=args.refresh)
    except (catalog.CatalogError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    models = cat.filtered(vision=args.vision, tools=args.tools)
    if args.json:
        print(json.dumps(catalog.to_json(cat, models), indent=1))
        return 0
    wants = " and ".join(w for w, on in (("take images", args.vision), ("call tools", args.tools)) if on)
    print(
        f"{cat.vendor} models{' that ' + wants if wants else ''}: {len(models)} of {len(cat.models)} "
        f"(catalog from {cat.date}, {cat.source})"
    )
    for m in models:
        mark = "  tested with Drishti" if m.tested else ""
        caps = ",".join(c for c, on in (("images", m.vision), ("tools", m.tools)) if on) or "-"
        print(f"  {cat.vendor}:{m.id:<48} {caps:<13}{mark}")
    if not args.vision or not args.tools:
        print(f"Drishti needs both: drishti models --provider {cat.vendor} --vision --tools")
    return 0


# ------------------------------------------------------------------------ main
STT_LANGUAGE_HELP = (
    "spoken language as an ISO 639-1 code (es, fr, de, pt-BR, ar, hi, zh, ja, ko, ru ...) "
    "or auto (default): sent to speech-to-text and named in the planner prompt"
)


def _running_apps() -> list[tuple[str, str]]:
    """(bundle file name, name macOS shows) for each running app; empty off
    macOS or without AppKit."""
    if sys.platform != "darwin":
        return []
    try:
        from AppKit import NSWorkspace
    except Exception:
        return []
    out = []
    for running in NSWorkspace.sharedWorkspace().runningApplications():
        shown, url = running.localizedName(), running.bundleURL()
        if shown and url is not None:
            out.append((str(url.lastPathComponent()), str(shown)))
    return out


def cmd_notes(args: argparse.Namespace) -> int:
    from drishti.app_notes import MAX_APPS, MAX_CHARS, MAX_LINES, AppNotes, AppNotesError, shown_name_hint

    try:
        cfg = _config_from_args(args)
    except ConfigError as exc:
        if not getattr(args, "json", False):
            raise
        # Drishti.app shows this line in Settings instead of a silent failure.
        message = f"The brain's config file has an error, so notes cannot be read or changed until it is fixed: {exc}"
        print(json.dumps({"ok": False, "error": message, "app": None, "apps": {}, "enabled": True}))
        return 2
    store = AppNotes.in_data_dir(cfg.data_dir)
    if getattr(args, "json", False):
        return _notes_json(args, cfg, store)
    try:
        match args.notes_cmd or "list":
            case "add":
                app, lines = store.add(args.app, args.text)
                print(f"{app}: {len(lines)} of {MAX_LINES} notes")
                if shown := shown_name_hint(app, _running_apps()):
                    print(
                        f'note: macOS shows this app as "{shown}" here, and notes are matched by that name, '
                        f'so these will not be used. Add them under it: drishti notes add "{shown}" "..."',
                        file=sys.stderr,
                    )
            case "remove":
                removed = store.remove(args.app)
                if removed is None:
                    print(f"no notes for {args.app.strip()}")
                    return 1
                print(f"removed the notes for {removed}")
            case "clear":
                store.clear()
                print("removed all app notes")
            case _:
                notes = store.all()
                if not notes:
                    print('no app notes yet: drishti notes add <App> "<note>"')
                for app, lines in notes.items():
                    print(f"{app}:")
                    for line in lines:
                        print(f"  - {line}")
                print(
                    f"(up to {MAX_APPS} apps, {MAX_LINES} notes each, {MAX_CHARS} characters per note; "
                    f"stored in {store.path})"
                )
                if not cfg.app_notes:
                    print("note: app_notes is off in the config, so these are not sent to the model")
    except AppNotesError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_permissions(args: argparse.Namespace) -> int:
    """Show or change what Drishti may do in one app.

    The levels are per app, and the default is the safe one: an app nobody has set asks
    before it changes anything. `read_only` refuses every acting line in that app before
    the client sees it, and `free` lets ordinary work go ahead - a spend, a send or a
    delete still asks, because that is not what "act freely" buys.
    """
    from drishti.engine.appperms import LEVELS, AppPermissions, AppPermissionsError

    try:
        cfg = _config_from_args(args)
    except ConfigError as exc:
        if not getattr(args, "json", False):
            raise
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": f"The brain's config file has an error, so permissions cannot be read or changed until it is fixed: {exc}",
                    "app": None,
                    "apps": {},
                    "levels": list(LEVELS),
                }
            )
        )
        return 2
    store = AppPermissions.in_data_dir(cfg.data_dir)
    out: dict[str, Any] = {"ok": True, "error": None, "app": None, "apps": {}, "levels": list(LEVELS)}
    try:
        match args.permissions_cmd or "list":
            case "set":
                out["app"], _ = store.set(args.app, args.level)
            case "clear":
                out["app"] = store.clear(args.app)
                if out["app"] is None:
                    out.update(ok=False, error=f"{args.app.strip()} has no level of its own")
            case "clear-all":
                store.clear_all()
    except AppPermissionsError as exc:
        out.update(ok=False, error=str(exc))
    out["apps"] = store.rows()
    if getattr(args, "json", False):
        print(json.dumps(out, ensure_ascii=True))
        return 0 if out["ok"] else 1
    if not out["ok"]:
        print(f"error: {out['error']}", file=sys.stderr)
        return 1
    if args.permissions_cmd == "set":
        print(f"{out['app']}: {store.level(out['app'])}")
    elif args.permissions_cmd == "clear":
        print(f"{out['app']} is back to the default: {store.level(out['app'])}")
    elif args.permissions_cmd == "clear-all":
        print("every app is back to the default: confirm")
    if not out["apps"]:
        print(
            "no app has a level of its own: every app is at the default (confirm). "
            "Set one with: drishti permissions set <App> read_only|confirm|free"
        )
    for app, level in sorted(out["apps"].items()):
        print(f"  {app}: {level}")
    print(f"(stored in {store.path}; an app nobody has set asks before it changes anything)")
    return 0


def _notes_json(args: argparse.Namespace, cfg: Config, store: Any) -> int:
    """One JSON object for Drishti.app (Settings > Privacy): the outcome, the
    app name the notes are stored under, every app's notes, and whether notes
    are sent at all. Exit 0 when the action worked. ASCII only (\\u escapes,
    which Swift decodes): the output survives any locale's stdout encoding."""
    from drishti.app_notes import AppNotesError

    out: dict[str, Any] = {"ok": True, "error": None, "app": None, "apps": {}, "enabled": bool(cfg.app_notes)}
    try:
        match args.notes_cmd or "list":
            case "add":
                out["app"], _ = store.add(args.app, args.text)
            case "remove":
                out["app"] = store.remove(args.app)
                if out["app"] is None:
                    out.update(ok=False, error=f"no notes for {args.app.strip()}")
            case "clear":
                store.clear()
    except AppNotesError as exc:
        out.update(ok=False, error=str(exc))
    try:
        out["apps"] = store.all()  # what is stored now, also after a refused change
    except AppNotesError as exc:
        out.update(ok=False, error=out["error"] or str(exc))
    print(json.dumps(out, ensure_ascii=True))
    return 0 if out["ok"] else 1


def serve_notes(cfg: Config) -> list[str]:
    """Adjust cfg for an unattended brain and say what changed, in plain words."""
    notes = []
    if not _vendor_has_key(cfg, cfg.decider):
        notes.append(f"safety checker {cfg.decider} has no key, using the offline 'local' checker")
        cfg.decider = "local"
    if (
        not _vendor_has_key(cfg, cfg.stt)
        and _key_vendor(cfg.provider) == "deepseek"
        and _vendor_has_key(cfg, cfg.provider)
    ):
        # Only when DeepSeek is the planner: it already gets the screen, so
        # voice never goes to a company the app did not name.
        notes.append(f"speech-to-text {cfg.stt} has no key, using deepseek:asr")
        cfg.stt = "deepseek:asr"
    from drishti import offline

    if offline.on(cfg):
        spec, _sentence = offline.spec_for(cfg)
        notes.append(
            f"offline is on: Drishti will try {spec} on this machine. Hosted providers and network features are refused."
        )
        return notes
    from_app = os.environ.get(APP_KEYS_ENV)
    key_vendor = _key_vendor(cfg.provider)
    if not _vendor_has_key(cfg, cfg.provider):
        envs = cfg.key_envs.get(key_vendor or "", [])
        env = envs[0] if envs else KEY_ENV_FOR.get(key_vendor or "", f"a {key_vendor} key")
        if from_app is not None:
            note = f"model {cfg.provider} needs {env}, which is not saved in Drishti.app. Add it in Settings > Models."
        else:
            note = f"model {cfg.provider} needs {env}, which is not set. Set or export it before starting this brain."
        # Reachability is decided when a task needs a planner, not at startup.
        if named := cfg.local_llm.strip():
            vendor, model = split_spec(named)
            note += f" Your local model: {model or named} ({vendor}); Drishti checks it when planning starts."
        elif cfg.local_when_no_key:
            note += " A ready local vision model can plan tasks without a key; Drishti checks when planning starts."
        notes.append(note)
    elif key_vendor is not None:
        src = cfg.api_key_source(key_vendor)
        supplied = set(filter(None, (from_app or "").split(",")))
        where = "from Drishti.app (Keychain)" if src in supplied else "from this environment"
        notes.append(f"model {cfg.provider} uses {src}, {where}")
    from drishti.audio.stt import LOCAL_VENDOR, LocalURLError, language_name, loopback_url

    if split_spec(cfg.stt)[0] == LOCAL_VENDOR:
        try:
            notes.append(
                f"speech-to-text {cfg.stt} at {loopback_url(cfg.base_url_unchecked(LOCAL_VENDOR))}: "
                "audio stays on this machine"
            )
        except LocalURLError as exc:
            notes.append(f"speech-to-text {cfg.stt} is refused: {exc}")
    if cfg.stt_language:
        notes.append(f"spoken language: {language_name(cfg.stt_language)} ({cfg.stt_language})")
    return notes


def interpreter_line(executable: str | None = None, prefix: str | None = None, base_prefix: str | None = None) -> str:
    """One startup line naming the Python that runs this brain, so a log shows
    whether the app used its bundled runtime, a venv, or another Python."""
    import platform

    exe = executable or sys.executable
    prefix = prefix or sys.prefix
    base_prefix = base_prefix or sys.base_prefix
    p = Path(prefix)
    if p.name == "python" and p.parent.name == "brain" and (p.parent / "manifest.json").exists():
        origin = "bundled in Drishti.app"
    elif prefix != base_prefix:
        origin = f"venv {prefix}"
    else:
        origin = "not bundled"
    return f"brain python: {exe} (Python {platform.python_version()}, {origin})"


def _watchable(stream: Any) -> bool:
    """Whether this is a stream an app's lifetime can be read from: a real descriptor.

    The watcher below ends the process when the read ends, which is right for the pipe the
    app holds open and wrong for anything that is not a pipe. pytest's stdin is not one -
    reading it raises - so a watcher armed on it would read a failure as the app going
    away and kill the process that is running the tests, from a daemon thread, with no
    summary. A stream with no descriptor is a stream whose lifetime means nothing here.
    """
    try:
        stream.fileno()
    except (AttributeError, OSError, ValueError):
        return False
    return True


def exit_with_app(stdin: Any = None) -> None:
    """Drishti.app keeps our stdin open; when the app goes away (even a crash
    or force quit) stdin closes and the brain it started exits with it, so a
    stale brain with old keys never outlives the app."""
    import signal
    import threading

    stream = stdin or sys.stdin.buffer
    if not _watchable(stream):
        return

    def watch() -> None:
        try:
            while stream.read(4096):
                pass
        except (OSError, ValueError):
            pass
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=watch, name="exit-with-app", daemon=True).start()


def runs_dir_problem(runs_dir: str) -> str:
    """Why the run log directory cannot be written, or "" when it can.

    A brain that cannot write its run log used to start anyway and then log
    nothing at all: the session looked healthy and the evidence was gone. Two
    entry points start a brain (`serve` and the client's own command), so the
    check is one function rather than a copy in each.
    """
    try:
        probe = Path(runs_dir).expanduser()
        probe.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=probe, prefix=".write-check-", delete=True):
            pass
    except OSError as exc:
        return f"cannot write the run log directory {runs_dir}: {exc.strerror or exc}"
    return ""


def _scripted_no_confirm(args: argparse.Namespace, cfg: Config) -> bool:
    """The switch is for fixed, local fixtures, never a live model's consent."""
    from drishti.server.dispatch import scripted

    if not getattr(args, "no_confirm", False):
        return False
    if not scripted(cfg.provider) or cfg.local_llm.strip() or args.host not in {"127.0.0.1", "::1", "localhost"}:
        raise ValueError("--no-confirm is only for a loopback server with a fixed fake: script and no local model.")
    return True


def _brain_log(cfg: Any) -> None:
    """Give the brain's stderr a home when this build has no console.

    A windowed frozen build has `sys.stderr` None, so every line the session writes with
    `log(...)` - the seven reasons an element table can be missing among them - went
    nowhere. On a real laptop there was no `brain.log` at all and `elements: 0` on every
    turn: the reasons existed and there was no file to hold them. The client passes its
    own log to a brain it starts, so this only fires for a brain started some other way.
    """
    if sys.stderr is not None:
        return
    try:
        path = Path(str(getattr(cfg, "data_dir", "") or ".")) / "brain.log"
        sys.stderr = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        # No file, no console: the run continues, and the one thing it loses is its own
        # record, which is said nowhere because saying it needs the file that failed.
        return


def cmd_serve(args: argparse.Namespace) -> int | None:
    from drishti.client.instance import hold_installer_mutex
    from drishti.server import serve

    # A brain can run with no client at all (a terminal, the bundled build's child, a
    # previous version's leftover). The installer replaces this program's file, so this
    # program is what has to say it is running - not only the client.
    hold_installer_mutex()

    cfg = _config_from_args(args)
    _brain_log(cfg)
    try:
        scripted_no_confirm = _scripted_no_confirm(args, cfg)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "runs_dir", None):
        cfg.log_sessions = True
    if cfg.log_sessions:
        # A brain that cannot write its run log used to start anyway and then log
        # nothing at all, so the session looked healthy and the evidence was gone.
        # The directory is opened here, before the socket, and a failure is one
        # sentence and exit 2 rather than a brain with no record.
        problem = runs_dir_problem(cfg.runs_dir)
        if problem:
            print(problem, file=sys.stderr)
            return 2
    print(interpreter_line(), flush=True)
    for note in serve_notes(cfg):
        print(f"note: {note}", flush=True)
    if os.environ.get("DRISHTI_EXIT_WITH_APP") == "1":
        exit_with_app()
    from drishti.audio import local_speech

    if local_speech.is_local(cfg.stt):
        if why := local_speech.problem(cfg.stt):
            print(f"note: push to talk will not work yet. {why}", flush=True)
        local_speech.preload(cfg.stt)
    if cfg.pointer and cfg.pointer.strip().lower() not in ("off", "none"):
        from drishti.engine.point import PointerError, pointer_url

        try:
            print(
                f"pointer lane: {cfg.pointer} at {pointer_url(cfg.pointer, cfg)} "
                "(used only by clients with a target app)",
                flush=True,
            )
        except PointerError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    def say_listening() -> None:
        # Called by `serve()` once the port is bound. Printed before that, the line
        # claimed a port nothing was listening on yet, and a client that read it and
        # connected at once was refused.
        print(
            f"brain listening on ws://{args.host}:{args.port}/v1/session "
            f"(provider={cfg.provider} decider={cfg.decider})",
            flush=True,
        )

    # The plan panel. The serve path had none, so the one thing a person watches while it
    # works was missing from the run most people start (`run.bat`). A machine that cannot
    # show a window still serves: the painter is only attached when one opened.
    on_paint = None
    try:
        from drishti.indicator import PillPainter

        painter = PillPainter()
        if painter.available() and painter.open():
            on_paint = painter.paint
    except Exception as exc:  # noqa: BLE001 - a panel is never a condition of serving
        print(f"the panel is not available: {type(exc).__name__}: {exc}", file=sys.stderr)

    try:
        if scripted_no_confirm:
            asyncio.run(
                serve(
                    args.host,
                    args.port,
                    cfg,
                    scripted_no_confirm=True,
                    on_listening=say_listening,
                    on_paint=on_paint,
                )
            )
        else:
            asyncio.run(serve(args.host, args.port, cfg, on_listening=say_listening, on_paint=on_paint))
    except OSError as exc:
        # 48 on macOS, 98 on Linux; Windows sockets report WSAEADDRINUSE (10048).
        if exc.errno in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", None)):
            check = f"netstat -ano | findstr :{args.port}" if sys.platform == "win32" else f"lsof -i :{args.port}"
            print(
                f"error: port {args.port} is already in use. Another brain may be running "
                f"(check with: {check}), or pass --port.",
                file=sys.stderr,
            )
            return 2
        raise
    except KeyboardInterrupt:
        return 0
    return 0


def cmd_speech_model(args: argparse.Namespace) -> int:
    """Short lines Drishti.app reads. status: "unavailable" (wrong Python), or
    "needs-runtime" if the local-stt extra is missing, then "<spec>
    ready|missing" per model. install: "progress 0.42" lines, then "ready"
    or "error <why>". The local-stt extra ships with the brain; nothing here
    installs Python packages."""
    import signal
    import threading

    from drishti.audio import local_speech
    from drishti.voice import swanada as indic

    if args.model.startswith("swanada:"):
        return _speech_model_indic(args, indic)
    if args.action == "remove":
        try:
            local_speech.remove(args.model)
        except local_speech.LocalSpeechError as exc:
            print(f"error {exc}", flush=True)
            return 1
        print("missing", flush=True)
        return 0
    runtime = local_speech.runtime_available()
    if args.action == "status":
        if not local_speech.python_supported():
            print("unavailable", flush=True)
            print(local_speech.UNSUPPORTED, file=sys.stderr)
            return 0
        if not runtime:
            print("needs-runtime", flush=True)
        for spec in local_speech.MODELS:
            print(spec, "ready" if runtime and local_speech.installed(spec) else "missing", flush=True)
        # The Indic tier is a separate family with its own folder per language, and
        # it is the one Telugu and Hindi actually run on, so it belongs in the same
        # list rather than being invisible to the app and to CI.
        for language in indic.WEIGHTS:
            print(f"swanada:{language}", "ready" if indic.installed(language) else "missing", flush=True)
        return 0
    from drishti import offline

    try:
        speech_cfg = load_config(getattr(args, "config", None))
    except Exception:
        speech_cfg = Config()
    if offline.on(speech_cfg):
        print(f"error {offline.feature_refused('the on-device speech download', 'the network')}", flush=True)
        return 1
    # Cancel in the app is a SIGTERM: exit through the cleanup, which deletes
    # the partial file.
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    shown = -1

    def progress(p: float) -> None:
        nonlocal shown
        if int(p * 100) > shown:
            shown = int(p * 100)
            print(f"progress {p:.2f}", flush=True)

    try:
        if not local_speech.python_supported():
            raise local_speech.LocalSpeechError(local_speech.UNSUPPORTED)
        if not runtime:
            raise local_speech.LocalSpeechError(local_speech.NO_RUNTIME)
        # The size, before the first byte: the app reads this line and shows it, and a
        # terminal shows it too. A progress line with no size is a number going up.
        print(local_speech.start_line(args.model), flush=True)
        local_speech.install(args.model, progress)
    except local_speech.LocalSpeechError as exc:
        print(f"error {exc}", flush=True)
        return 1
    print("ready", flush=True)
    return 0


def _speech_model_indic(args: argparse.Namespace, indic: Any) -> int:
    """The Indic tier's own install/status/remove, in the same short lines.

    It is a different model family with a different layout (one folder per
    language, five pinned files each), so it is handled here rather than bent
    into local_speech's four-spec catalog.
    """
    language = args.model.split(":", 1)[1]
    if args.action == "status":
        print(args.model, "ready" if indic.installed(language) else "missing", flush=True)
        return 0
    if args.action == "remove":
        import shutil

        folder = indic.folder(language)
        try:
            shutil.rmtree(folder)
        except FileNotFoundError:
            pass
        print("missing", flush=True)
        return 0
    shown = -1
    total = indic.WEIGHTS[language].total
    sent = 0

    def counted(remote: str) -> Iterator[bytes]:
        nonlocal sent, shown
        for block in indic.http_stream(remote):
            sent += len(block)
            percent = int(sent * 100 / total) if total else 0
            if percent > shown:
                shown = percent
                print(f"progress {min(0.99, sent / total):.2f}", flush=True)
            yield block

    print(indic.start_line(language), flush=True)
    try:
        indic.fetch(language, stream=counted)
    except indic.SwanadaUnavailable as exc:
        print(f"error {exc}", flush=True)
        return 1
    print("ready", flush=True)
    return 0


def cmd_mcp(args: argparse.Namespace) -> None:
    from .mcp import run

    run(args.http)


def _machine_checks() -> list[tuple[str, bool, str]]:
    """What this machine has that the product needs, in the doctor's own words."""
    checks: list[tuple[str, bool, str]] = []
    checks.append(("python", sys.version_info >= (3, 11), sys.version.split()[0]))
    try:
        import drishti.engine  # noqa: F401
        import drishti.telemetry  # noqa: F401

        engine = True
        detail = "the engine imports"
    except Exception as exc:
        engine = False
        detail = str(exc)
    checks.append(("engine", engine, detail))
    client = shutil.which("drishti-client") or shutil.which("drishti-client.exe")
    checks.append(("windows client", bool(client), client or platform_hints.client_install_hint()))
    checks.append(("ffmpeg (mp4)", bool(shutil.which("ffmpeg")), shutil.which("ffmpeg") or "optional"))
    try:
        import faster_whisper  # noqa: F401

        whisper = True
        detail = "installed"
    except Exception:
        whisper = False
        detail = "pip install faster-whisper (needed for stt.backend=whisper)"
    checks.append(("faster-whisper", whisper, detail))
    checks.append(("config dir", True, str(ensure_config_dir())))
    return checks


def _free_port() -> int:
    """A port the OS picks, so `serve --port 0` can say which one it got."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _client_command() -> str:
    """The client command in this install, for the line the brain prints at startup.

    It used to print `drishti-client`, which a source install does not put on PATH - so
    the one instruction on a person's screen named a command that answers "not found",
    at the exact second they are looking for what to do next. The exe when this install
    has one, the module form otherwise; the module form always runs.
    """
    if shutil.which("drishti-client") or shutil.which("drishti-client.exe"):
        return "drishti-client"
    return "python -m drishti.client"


def _cmd_serve(args: argparse.Namespace) -> int:
    """Run the brain the clients talk to: the v1 websocket and the control channel.

    The pre-flight lines are the vendored serve's, in the order the app reads
    them: the interpreter that runs this brain, what it adjusted to run
    unattended, then the address. `--port 0` is resolved first so the line names
    the port the OS actually gave us.
    """
    from drishti.server import serve

    cfg = _config_from_args(args)
    if getattr(args, "adaptive_brains", False):
        from drishti.engine.brain_budget import probe
        from drishti.engine.role_brains import configured_chains
        from drishti.engine.select import VENDORED, engine_from_env, resolve

        # The adaptive roles answer through the vendored loop's turn hook, which
        # carries the verified frame and accessibility table. Our engine's adapter
        # has no such hook, so this preview is gated to the loop that has one, and
        # says which one it needs. Only an explicit --adaptive-brains can be refused
        # here: a plain `serve` never is, whatever engine is the default.
        if resolve(engine_from_env()) != VENDORED:
            print(
                "--adaptive-brains needs the vendored screen loop: run it with DRISHTI_ENGINE=vendored.",
                file=sys.stderr,
            )
            return 2
        if args.provider:
            print("--adaptive-brains chooses its own providers: drop --provider.", file=sys.stderr)
            return 2
        if args.no_confirm:
            print("--adaptive-brains requires confirmations: drop --no-confirm.", file=sys.stderr)
            return 2
        if args.decider not in (None, "local"):
            print("Adaptive brains use the offline safety decider, separate from planning.", file=sys.stderr)
            return 2
        # Cloud use is explicit. A Groq key alone does not prove a free plan.
        groq = cfg.api_key("groq") if getattr(args, "confirm_groq_free", False) else None
        openrouter = cfg.api_key("openrouter") if getattr(args, "enable_openrouter_free", False) else None
        if argv_json := getattr(args, "status_tts_command", None):
            from drishti.pluggable import make_tts_backend

            try:
                argv = json.loads(argv_json)
            except ValueError:
                argv = None
            if not isinstance(argv, list) or not argv or not all(isinstance(part, str) and part for part in argv):
                print(
                    "--status-tts-command needs a JSON array of arguments for the existing voice backend",
                    file=sys.stderr,
                )
                return 2
            cfg.status_tts = make_tts_backend({"backend": "command", "command": argv})
        budget = probe()
        try:
            chains = configured_chains(
                groq=groq,
                openrouter=openrouter,
                local=cfg.local_llm,
                local_first_seconds=cfg.local_first_token_s,
            )
        except ValueError as exc:
            # A local_llm that names a hosted provider is a sentence, not a
            # traceback on the way to starting a server.
            print(f"--adaptive-brains cannot use this local model: {exc}", file=sys.stderr)
            return 2
        cfg.adaptive_chains = chains
        cfg.decider = "local"
        cfg.risk_fast_path = False
        cfg.risk_check = "mutating"
        cfg.confirmations = True
        cfg.provider = "roles:adaptive"
        route = " → ".join(rung.name for rung in chains.rungs["vision"]) or "no authorized free host"
        print(budget.line(f"screen model route: {route} → stop if none answer"), flush=True)
    if cfg.local_llm.strip() and not getattr(args, "adaptive_brains", False):
        # Said once, at the start, so the person knows which model answers and why
        # it may not be the local one. The per-turn handover says it again in the
        # session, only when it actually happens.
        from drishti.engine import local_llm

        choice = local_llm.choose(cfg)
        print(
            f"note: {choice.sentence or f'local model: using {choice.spec} ahead of {cfg.provider}.'}",
            flush=True,
        )
    try:
        scripted_no_confirm = _scripted_no_confirm(args, cfg)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "runs_dir", None):
        cfg.log_sessions = True
    if cfg.log_sessions:
        # A brain that cannot write its run log used to start anyway and then log
        # nothing at all, so the session looked healthy and the evidence was gone.
        # The directory is opened here, before the socket, and a failure is one
        # sentence and exit 2 rather than a brain with no record.
        problem = runs_dir_problem(cfg.runs_dir)
        if problem:
            print(problem, file=sys.stderr)
            return 2
    print(interpreter_line(), flush=True)
    for note in serve_notes(cfg):
        print(f"note: {note}", flush=True)
    if os.environ.get("DRISHTI_EXIT_WITH_APP") == "1":
        exit_with_app()
    from drishti.audio import local_speech

    if local_speech.is_local(cfg.stt):
        if why := local_speech.problem(cfg.stt):
            print(f"note: push to talk will not work yet. {why}", flush=True)
        local_speech.preload(cfg.stt)
    if cfg.pointer and cfg.pointer.strip().lower() not in ("off", "none"):
        from drishti.engine.point import PointerError, pointer_url

        try:
            print(
                f"pointer lane: {cfg.pointer} at {pointer_url(cfg.pointer, cfg)} "
                "(used only by clients with a target app)",
                flush=True,
            )
        except PointerError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    port = args.port or _free_port()

    def say_listening() -> None:
        # Bound now, so both lines are true: `serve()` calls this once the port is open.
        print(
            f"brain listening on ws://{args.host}:{port}/v1/session (provider={cfg.provider} decider={cfg.decider})",
            flush=True,
        )
        print(f"start Drishti with: {_client_command()} --url ws://{args.host}:{port}/v1/session", flush=True)

    try:
        if scripted_no_confirm:
            asyncio.run(serve(args.host, port, cfg, scripted_no_confirm=True, on_listening=say_listening))
        else:
            asyncio.run(serve(args.host, port, cfg, on_listening=say_listening))
    except OSError as exc:
        # 48 on macOS, 98 on Linux; Windows sockets report WSAEADDRINUSE (10048).
        if exc.errno in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", None)):
            check = f"netstat -ano | findstr :{port}" if sys.platform == "win32" else f"lsof -i :{port}"
            print(
                f"error: port {port} is already in use. Another brain may be running "
                f"(check with: {check}), or pass --port.",
                file=sys.stderr,
            )
            return 2
        raise
    except KeyboardInterrupt:
        return 0
    return 0


def _artifact_config(args: argparse.Namespace) -> Config | None:
    """The config an artifact build reads, or None when it cannot be read.

    Only a picture needs one - the address its words may go to - and a config that
    cannot be read is not a reason for `make` or `do` to fail before they start. None
    there means the picture lane refuses in its own words, which is the honest answer.
    """
    try:
        return _config_from_args(args)
    except Exception:
        return None


def _cmd_make(args: argparse.Namespace) -> int:
    try:
        artifact = build(args.instruction, args.out, kind=args.format, config=_artifact_config(args))
    except Refusal as exc:
        # The lane will not answer this one wrongly, and its sentence is the answer.
        print(exc.said)
        return 1
    except Exception as exc:
        print(f"could not build the file: {exc}")
        return 1
    print(f"{artifact.kind}: {artifact.path}  ({artifact.bytes} bytes)")
    return 0


def _screen_runner(instruction: str) -> dict[str, Any]:
    """No screen runner is wired into this command, and this says so.

    `drishti do` builds files, runs recorded skills and answers questions. Running a
    task on the screen is a session operation: the `run_task` op the brain serves over
    its websocket (`drishti serve` plus the client), or the engine's own
    `python -m drishti run --text ...`. Neither is a function this command can call,
    and `vendored.tasks.routines` never held a runner at all: it has Step, Routine and
    Recording, and no `run_task`.

    The old code imported that missing name, so every screen goal reported "the screen
    engine is not reachable in this install" while the engine was there and simply was
    not this command's to run. Until this command has a runner, it says that instead.
    """
    return {
        "ok": False,
        "summary": (
            f'no screen runner in this command: run `python -m drishti run --text "{instruction}"`, '
            "or `drishti serve` with the client"
        ),
        "reason": "no screen runner in this command",
        "steps": 0,
    }


def _run_skill_with_browser(goal: str, skills_root: str) -> Any:
    """Run a recorded skill: on a live page when it is a browser task, else plainly."""
    from .intelligence import open_skills
    from .record import Recording
    from .skillrun import browser_steps, recorded_url, run_skill
    from .skills import load_skills, match

    # No --skills means every folder this machine reads, which includes the person's
    # own - that is where a skill learned from a task lands, and `drishti do` has to
    # find it there or the learning never reaches the command that runs skills.
    catalogue = load_skills(Path(skills_root)) if skills_root else open_skills()
    found = match(goal, catalogue)
    if found is None:
        return run_skill(goal, root=skills_root, skills=catalogue)
    recording = Recording.load(found.path)
    url = recorded_url(recording) if recording is not None else ""
    if recording is None or not url:
        return run_skill(goal, root=skills_root, skills=catalogue)
    try:
        from .browser.cdp import open_page
    except Exception:
        return run_skill(goal, root=skills_root, skills=catalogue)
    try:
        chrome, page = open_page("about:blank")
    except Exception:
        return run_skill(goal, root=skills_root, skills=catalogue)
    try:
        resolve, execute = browser_steps(page, recording)
        return run_skill(goal, root=skills_root, skills=catalogue, resolve=resolve, execute=execute)
    finally:
        page.close()
        chrome.close()


def _journal_answer(goal: str, journal: Path | None) -> str:
    """The answer when a goal is a question the action journal can answer, else "".

    The instruction lane carries questions as well as instructions - "where did I put the
    invoice" arrives through the same door as "open notepad" - and a question about what
    already happened is answered from the journal before the intent gate sees it: no
    model, no screen and no task in the queue. An empty string means the journal has
    nothing to say about this goal, and the lane carries on as it always did.
    """
    if journal is None:
        return ""
    from .history import answer, asks

    if not asks(goal):
        return ""
    found = answer(goal, journal)
    return found.spoken if found.known else ""


def _again_answer(goal: str, data_dir: str) -> dict[str, Any] | None:
    """The answer when the instruction is "do that again", or None when it is not.

    This command has no screen to drive, so it resolves the run those words mean and
    says what it would be. It never falls through to a plan: a fresh plan under those
    words would look like the same work and be something else.
    """
    from .intelligence import open_memory
    from .workmemory import again_text

    if not again_text(goal):
        return None
    store = open_memory(data_dir)
    if store is None:
        return {
            "ok": False,
            "summary": "this build keeps no memory of its work, so there is nothing to repeat",
            "steps": 0,
            "reason": "no memory",
        }
    run = store.choose()
    if run is None:
        return {
            "ok": False,
            "summary": "nothing to repeat yet: this machine has no finished run recorded",
            "steps": 0,
            "reason": "nothing recorded",
        }
    reason = run.why_not_replayable()
    if reason:
        return {
            "ok": False,
            "summary": f'not repeating "{run.asked}" ({run.when()}): {reason}',
            "steps": 0,
            "reason": reason,
        }
    return {
        "ok": False,
        "summary": _again_sentence(run),
        "steps": 0,
        "reason": "an app command, not this one",
    }


def _cmd_do(args: argparse.Namespace) -> int:
    """Several instructions in one breath, run in order, recorded in the task store."""
    from .scheduler import Scheduler

    try:
        from .engine.tasks import TaskStore
    except Exception as exc:
        print(f"the engine's task store is not importable: {exc}")
        return 1
    try:
        store = TaskStore(str(ensure_config_dir() / "tasks.sqlite"))
    except Exception:
        store = TaskStore(":memory:")

    # Where the action journal is, for the questions it can answer. A config that cannot
    # be read turns that off rather than failing the instruction: the journal is a
    # convenience here, and the work is not conditional on it.
    try:
        config = _config_from_args(args)
        journal: Path | None = Path(config.runs_dir) / "journal.jsonl"
        data_dir = str(getattr(config, "data_dir", "") or "")
    except Exception:
        journal = None
        data_dir = ""

    def run_one(goal: str) -> dict[str, Any]:
        # A question about what already happened is answered from the action journal
        # before the intent gate: it is a question, the journal holds the answer, and
        # answering it needs no model and no screen. A question the record cannot answer
        # falls through to the gate below, which says so in its own words.
        answered = _journal_answer(goal, journal)
        if answered:
            return {"ok": True, "summary": answered, "steps": 0, "reason": "the action journal"}
        # "do that again" is a request about the record rather than a new task, and it is
        # resolved here - before the intent gate, before a skill, before a plan.
        remembered = _again_answer(goal, data_dir)
        if remembered is not None:
            return remembered
        # The intent gate runs before anything is queued or routed.
        from .intent import classify, refusal, should_act

        intent = classify(goal)
        if not should_act(intent):
            return {"ok": True, "summary": refusal(intent), "steps": 0, "reason": intent.kind}
        # A skill with a recording runs its fixed steps; the model is asked only
        # at a gap. Anything else falls through to the normal path below.
        outcome = _run_skill_with_browser(goal, args.skills)
        if outcome.matched and outcome.recorded:
            return {
                "ok": outcome.ok,
                "summary": outcome.summary(),
                "steps": len(outcome.done),
                "reason": outcome.reason,
            }
        if route(goal) == "artifact":
            try:
                artifact = build(goal, args.out, config=_artifact_config(args))
            except Refusal as exc:
                return {"ok": False, "summary": exc.said, "steps": 0, "reason": "refused"}
            except Exception as exc:
                return {"ok": False, "summary": f"{type(exc).__name__}: {exc}", "steps": 0, "reason": str(exc)}
            return {"ok": True, "summary": f"{artifact.kind}: {artifact.path}", "steps": 1, "reason": ""}
        return _screen_runner(goal)

    splitter = (lambda text: [text.strip()] if text.strip() else []) if args.no_split else split_tasks
    scheduler = Scheduler(store, split=splitter)
    try:
        results = scheduler.run(
            args.instruction,
            run_one,
            on_start=lambda step: print(f"[{step.index}/{step.total}] {step.task.title}"),
        )
    finally:
        store.close()
    if not results:
        print("nothing to do")
        return 1
    for item in results:
        mark = "ok" if item.get("ok") else "failed"
        print(f"  {mark}: {item['task']} - {item.get('summary', '')}")
    print(
        summarize(
            [
                TaskOutcome(**{k: item.get(k, "") for k in ("task", "ok", "summary", "steps", "reason")})
                for item in results
            ]
        )
    )
    return 0 if all(item.get("ok") for item in results) else 1


def _cmd_free_models(args: argparse.Namespace) -> int:
    for model in FREE_VISION_MODELS:
        print(f"{model.id}\n  ctx {model.context:,}  in {'+'.join(model.inputs)}\n  {model.note}")
    print()
    print(config_block())
    return 0


def _cmd_local(args: argparse.Namespace) -> int:
    """What this machine could run locally, what it has, and what Drishti would use.

    Reads only: it never pulls a tag, downloads a GGUF or starts a server. The
    command it prints is the one the person runs themselves.
    """
    from .engine import local_llm

    for line in local_llm.report(_config_from_args(args)):
        print(line)
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    """Say, from the code that would be built, which pieces are ours."""
    from .engine.select import report

    for name, value in report(args.engine).items():
        print(f"{name}: {value}")
    return 0


def _cmd_disclosure(args: argparse.Namespace) -> int:
    """Every service that receives a screen, a word or a voice, from the config."""
    from .config import load_config
    from .disclosure import text

    print(text(load_config(getattr(args, "config", None))))
    return 0


def _cmd_skills(args: argparse.Namespace) -> int:
    from .config import load_config
    from . import learning
    from .intelligence import open_skills, user_root
    from .record import Recording
    from .skills import SkillError, import_skill, load_skills, match, warnings_for

    # No --root means every folder this machine reads skills from: the user's own, then
    # the ones that shipped with the build. Naming a root still means exactly that root,
    # which is what the tests and a person debugging one folder want.
    root = str(getattr(args, "root", "") or "")
    data_dir = getattr(load_config(getattr(args, "config", None)), "data_dir", "")

    if getattr(args, "keep", False) or getattr(args, "drop", False):
        # The answer to the sentence a run ended with. Nothing is written until this,
        # which is the point: a skill is the person's to keep, not the product's to assume.
        pending = learning.Offers.load(data_dir).pending()
        if pending is None:
            print("nothing was offered to keep")
            return 1
        try:
            if getattr(args, "keep", False):
                print(learning.accept(pending, data_dir=data_dir))
            else:
                print(learning.decline(pending, data_dir=data_dir))
        except SkillError as exc:
            print(f"could not keep it: {exc}")
            return 1
        return 0

    waiting = learning.Offers.load(data_dir).pending()
    if waiting is not None:
        print(f"waiting on an answer: {waiting.sentence()}")
    if args.import_from:
        try:
            target = Path(root) if root else user_root(data_dir)
            imported = import_skill(Path(args.import_from), target, overwrite=args.overwrite)
        except SkillError as exc:
            print(f"could not import: {exc}")
            return 1
        print(f"imported {imported.name} into {imported.path}")
        for note in warnings_for(imported):
            print(f"  note: {note}")
        return 0

    # `open_skills` is given the data folder so the list includes the one an import
    # lands in; without it, `--import-from` wrote a skill into `<data_dir>/skills` that
    # this very command then did not read.
    skills = load_skills(Path(root)) if root else open_skills(data_dir)
    if not skills:
        print(f"no skills under {root}" if root else "no skills found: none shipped and none imported")
        return 0
    if args.request:
        chosen = match(args.request, skills)
        if chosen is None:
            print("no skill matches that request")
            return 1
        print(f"{chosen.name}  ({chosen.path})")
        for step in chosen.steps:
            print(f"  - {step}")
        recording = Recording.load(chosen.path)
        if recording is not None:
            print(
                f"  recorded: {len(recording.steps)} steps"
                + (" (uses points - breaks if the window moves)" if recording.uses_points else "")
            )
        return 0
    for skill in skills:
        recording = Recording.load(skill.path)
        recorded = f", {len(recording.steps)} recorded steps" if recording else ""
        print(f"{skill.name}: {len(skill.steps)} steps{recorded} - when: {', '.join(skill.when)}")
    return 0


def _cmd_languages(args: argparse.Namespace) -> int:
    """Every language the instant lane answers without a model call, counted.

    The number a person or a page may quote is this one: it is counted from the tables
    that actually answer, so it cannot drift away from what the build does.
    """
    from .instant_phrases import inventory

    rows = inventory()
    total = sum(int(row["phrases"]) for row in rows)
    if getattr(args, "json", False):
        print(json.dumps({"languages": rows, "total": total}, ensure_ascii=False))
        return 0
    width = max(len(str(row["name"])) for row in rows)
    for row in rows:
        print(f"{str(row['code']):>3}  {str(row['name']):<{width}}  {row['phrases']:>3} phrases  {row['source']}")
    print(f"{len(rows)} languages, {total} phrases: whole commands a native speaker wrote, each one")
    print("rewritten to an English phrase the local grammar already answers.")
    return 0


def _cmd_lessons(args: argparse.Namespace) -> int:
    """What this machine has learned from its own failed lines, and how to forget it."""
    from .config import load_config
    from .intelligence import open_lessons

    cfg = load_config(getattr(args, "config", None))
    store = open_lessons(getattr(cfg, "data_dir", ""))
    if store is None:
        print("this build has no data folder, so there is nowhere to keep a lesson")
        return 1
    if args.forget:
        dropped = store.forget("" if args.forget == "all" else args.forget)
        print(f"forgot {dropped} lesson(s)" + ("" if args.forget == "all" else f" for {args.forget}"))
        return 0
    lessons = store.all()
    if args.json:
        print(json.dumps({"path": str(store.path), "lessons": [lesson.as_dict() for lesson in lessons]}, indent=2))
        return 0
    if not lessons:
        print(f"nothing learned yet: no line has failed on this machine ({store.path})")
        return 0
    print(f"{len(lessons)} lesson(s) from this machine's own runs, in {store.path}:")
    for lesson in lessons:
        print(f"  {lesson.app}: {lesson.verb or 'a line'} {lesson.code} x{lesson.count}")
        print(f"    do this instead: {lesson.fix}")
    print("forget one app with: drishti lessons --forget <app>  (or --forget all)")
    return 0


def _cmd_memory(args: argparse.Namespace) -> int:
    """What this machine has done: the runs it can repeat, and where a control was."""
    from .intelligence import open_memory

    store = open_memory(getattr(_config_from_args(args), "data_dir", ""))
    if store is None:
        print("this build has no data folder, so there is nowhere to keep a record of its work")
        return 1
    action = (args.action or "").strip().lower()
    if action == "forget":
        if not args.what:
            print("say what to forget: an id, an app, or 'all'")
            return 1
        report = store.forget(args.what)
        print(report.sentence())
        return 0 if report.count else 1
    if action == "correct":
        if not args.what or not args.said:
            print('say which run and what to do instead: drishti memory correct <id> "the save button is in the File menu"')
            return 1
        run = store.correct(args.what, args.said)
        if run is None:
            print(f"no run with id {args.what!r} in {store.path}")
            return 1
        print(f'kept it on "{run.asked}": the next task in {run.app or "that app"} is told to do that instead')
        return 0
    if action == "show":
        run = store.get(args.what) if args.what else None
        if run is None:
            print(f"no run with id {args.what!r} in {store.path}" if args.what else "say which run: drishti memory show <id>")
            return 1
        if args.json:
            print(json.dumps(run.as_dict(), indent=2, ensure_ascii=False))
            return 0
        print(f'"{run.asked}"')
        print(f"  {run.when()}, {run.app or 'an app it did not name'}" + (f', "{run.window}"' if run.window else ""))
        print(f"  ended: {run.result}" + (f" ({run.detail})" if run.detail else ""))
        if run.steps:
            print("  steps:")
            for index, step in enumerate(run.steps, 1):
                print(f"    {index}. {step.describe()}")
        reason = run.why_not_replayable()
        if reason:
            print("  repeatable: no - " + reason)
        elif run.needs_text:
            print(f"  repeatable: yes - it will ask for the words typed into {run.needs_text} step(s)")
        else:
            print("  repeatable: yes")
        for correction in run.corrections:
            print(f"  correction: {correction.describe()}")
        return 0
    if action == "find":
        if not args.what:
            print('say what to look for: drishti memory find "save the note"')
            return 1
        found = store.find(args.what)
        if not found:
            print(f"nothing in the record matches {args.what!r} ({store.path})")
            return 1
        for run in found:
            print(f"  {run.id}  {run.when()}  {run.result:<10} {run.app or '?':<14} {run.asked}")
        return 0
    runs = store.runs()
    if args.json:
        print(json.dumps({"summary": store.summary(), "runs": [run.as_dict() for run in runs]}, indent=2, ensure_ascii=False))
        return 0
    if not runs:
        print(f"nothing remembered yet: no run has finished on this machine ({store.path})")
        return 0
    summary = store.summary()
    print(
        f"{summary['count']} run(s) kept in {store.path} "
        f"(the last {summary['max_records']}, {summary['max_age_days']} days, newest {summary['keep_newest']} always)"
    )
    for run in runs[: max(1, int(args.limit))]:
        print(f"  {run.id}  {run.when()}  {run.result:<10} {run.app or '?':<14} {run.asked}")
    print('"drishti memory show <id>" for one run, "drishti memory forget <id|app|all>" to forget it')
    return 0


def _again_sentence(run: Any) -> str:
    """One sentence: this is an app command, and here is what it would repeat."""
    return (
        f'"do that again" is an app command: it repeats "{run.asked}" from {run.when()} in '
        f'{run.app or "the app it ran in"}, and only the window can drive a screen. Say it there.'
    )


def _cmd_again(args: argparse.Namespace) -> int:
    """Refuse, in one sentence, because a terminal has no screen to repeat a run on."""
    from .intelligence import open_memory

    store = open_memory(getattr(_config_from_args(args), "data_dir", ""))
    if store is None:
        print("this build has no data folder, so it keeps no memory of its work")
        return 1
    run = store.choose(args.app)
    if run is None:
        print("nothing to repeat yet: this machine has no finished run recorded")
        return 1
    sentence = _again_sentence(run)
    if args.json:
        print(json.dumps({"app_command": True, "sentence": sentence, "run": run.as_dict()}, indent=2, ensure_ascii=False))
        return 1
    print(sentence)
    return 1


def _cmd_indicator(args: argparse.Namespace) -> int:
    """Show the pill, or write its design preview, or walk it through its states."""
    if args.preview:
        from .pill.preview import write_preview

        path = write_preview(args.preview, scale=args.scale)
        print(f"design preview: {path}")
        print("rendered from the widget's own drawing code, not a screenshot")
        return 0
    import time

    from .indicator import build

    indicator = build(gui=not args.headless)
    states = [args.state] * 60 if args.state else ["idle", "listening", "thinking", "acting", "stopped", "idle"]
    for state in states:
        indicator.feed("client.state", state=state)
        time.sleep(args.seconds)
    return 0


def _cmd_app(args: argparse.Namespace) -> int:
    """Open the unified Drishti Studio desktop window (or browser fallback)."""
    from .studio import launch

    return launch(
        port=int(args.port),
        browser=bool(args.browser),
        no_open=bool(args.no_open),
        live=bool(args.live),
    )


def _cmd_capture_probe(args: argparse.Namespace) -> int:
    """Report the capture ladder: which rungs exist here and which one serves."""
    from .capture.ladder import CaptureUnavailable, frame_stats
    from .capture.win_capture import default_ladder

    ladder = default_ladder()
    if not args.grab:
        print(json.dumps(ladder.describe(), indent=2))
        return 0
    try:
        img = ladder.grab(_ProbeDisplay(), args.max_edge)
    except CaptureUnavailable as exc:
        print(f"no usable frame: {exc}")
        print(json.dumps(ladder.describe(), indent=2))
        return 1
    stats = frame_stats(img)
    if args.out:
        # The frame is already in hand, so a probe that can print its numbers can
        # leave the picture behind too - which is what makes a CI artifact evidence
        # rather than a claim about one.
        written = Path(args.out).expanduser()
        written.parent.mkdir(parents=True, exist_ok=True)
        img.save(written)
        print(f"frame written: {written} ({written.stat().st_size} bytes)")
    print(
        f"rung={ladder.current} size={img.width}x{img.height} "
        f"mean_luma={stats.mean_luma:.1f} black={stats.black_fraction:.3f}"
    )
    print(json.dumps(ladder.describe(), indent=2))
    return 0


class _ProbeDisplay:
    """The primary display's geometry, for a one-off grab from the CLI.

    Read from Windows itself rather than from the engine's display list, so the
    probe still works when the engine's own geometry is what is being doubted.
    """

    def __init__(self) -> None:
        self.x = 0.0
        self.y = 0.0
        self.width_pt = 1920.0
        self.height_pt = 1080.0
        if sys.platform != "win32":
            return
        try:
            user32 = ctypes.WinDLL("user32")
            width = int(user32.GetSystemMetrics(0))
            height = int(user32.GetSystemMetrics(1))
        except Exception:
            return
        if width > 0 and height > 0:
            self.width_pt = float(width)
            self.height_pt = float(height)


def _cmd_elements(args: argparse.Namespace) -> int:
    """Render the numbered element vocabulary from a dumped tree."""
    from .structure.elements import ActionError, Snapshot, parse_action, summarise, tree_from_json

    if args.dump:
        from .structure.reader import dump_now
        from .structure.reader_process import ReaderDied
        from .structure.uia_win import UiaUnavailable

        try:
            summary = dump_now(args.dump, args.title or "")
        except UiaUnavailable as exc:
            print(f"UI Automation is not available here: {exc}")
            return 1
        except ReaderDied as died:
            # The walk runs in its own process, so a fault in it is an exit code here
            # rather than the end of this command. Said plainly, and said with the code.
            print(f"the element reader died: {died}")
            return 1
        print(
            f"wrote {summary['elements']} elements to {summary['path']} "
            f"(skipped {summary['skipped']}, errors {summary['errors']})"
        )
        return 0
    if not args.from_json:
        print(platform_hints.live_tree_hint())
        return 2
    try:
        payload = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        elements = tree_from_json(payload)
    except (OSError, json.JSONDecodeError, ActionError) as exc:
        print(f"could not read {args.from_json}: {exc}")
        return 1
    snapshot = Snapshot(elements, source=Path(args.from_json).name)
    print(snapshot.render(max_lines=args.max_lines))
    counts = summarise(elements)
    print(f"# {counts['elements']} elements, {counts['actionable']} actionable, token {snapshot.token}")
    if args.action:
        try:
            element = snapshot.resolve(parse_action(args.action), token=None if args.any_token else snapshot.token)
        except ActionError as exc:
            print(f"refused: {exc}")
            return 1
        print(f"would act on {element.eid or element.role}: {element.label()}")
    return 0


def _cmd_talk(args: argparse.Namespace) -> int:
    """The loop a person uses: hold the chord, speak, let go."""
    from .talk import run_talk

    return run_talk(language=args.language)


def _cmd_live(args: argparse.Namespace) -> int:
    """The whole loop. Without --listen it is a dry run: it plans, it never acts."""
    from .live import LiveSession
    from .voice.stream import ScriptedBackend, StreamingTranscriber

    painted: list[str] = []

    def show(model: object) -> None:
        phase = str(getattr(model, "phase", ""))
        if painted and painted[-1] == phase:
            return
        painted.append(phase)
        headline = str(getattr(model, "headline", lambda: "")())
        detail = str(getattr(model, "detail", lambda: "")())
        print(f"[pill] {phase}: {headline}" + (f" ({detail})" if detail else ""))

    def dry_runner(goal: str, language: str = "") -> dict[str, Any]:
        # A dry run must not touch the machine: it says what it would do.
        kind = route(goal)
        return {"ok": True, "summary": f"would {kind}: {goal}", "steps": 0, "dry_run": True}

    transcriber = StreamingTranscriber(ScriptedBackend(answers=[args.script] if args.script else []))
    live = LiveSession(transcriber=transcriber, run_goal=dry_runner, on_paint=show)

    if args.check:
        from .readiness import pieces

        for piece in pieces():
            print(piece.line())
        return 0
    if args.listen:
        from .readiness import missing

        gaps = missing()
        if gaps:
            print("the real loop cannot run here yet; missing:")
            for piece in gaps:
                print("  " + piece.line())
            print('a dry run needs none of these: drishti live --script "..."')
            return 1
        print("every piece is present; the real loop is wired in the next commit")
        return 0
    if not args.script:
        print('give --script "open chrome and search for the weather" for a dry run, --check, or --listen')
        return 2
    results = live.run_utterance(args.script)
    for result in results:
        print(f"  - {result.get('summary')}")
    for entry in live.intent_log:
        print(f"[gate] {entry['kind']} ({entry['confidence']}, {entry['language']}): {entry['reason']}")
    if args.log:
        import json as _json

        Path(args.log).write_text("\n".join(_json.dumps(entry) for entry in live.intent_log) + "\n", encoding="utf-8")
        print(f"intent log: {args.log}")
    print(f"dry run: {len(results)} task(s) planned, nothing was executed")
    return 0


def _cmd_browser(args: argparse.Namespace) -> int:
    """Read a page as elements, and act on one through the browser's own protocol."""
    from .browser.act import execute
    from .browser.cdp import BrowserUnavailable, CdpError, open_page
    from .structure.elements import ActionError, Snapshot, parse_action

    if not args.url:
        print("give --url (a page to open, or about:blank)")
        return 2
    try:
        chrome, page = open_page("about:blank", headless=not args.headed)
    except BrowserUnavailable as exc:
        print(f"no browser to drive: {exc}")
        return 1
    try:
        page.navigate(args.url)
        snapshot = Snapshot(page.elements(), source=args.url)
        print(snapshot.render(max_lines=args.max_lines))
        if args.action:
            result = execute(page, snapshot, parse_action(args.action), token=snapshot.token)
            print(f"did {result['did']} on {result['selector']} ({result['name']}) via {result.get('mode', '')}")
        if args.keep_open:
            print("the window stays open; press Ctrl-C to close it")
            try:
                while True:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass
        return 0
    except (CdpError, ActionError) as exc:
        print(f"could not carry that out: {exc}")
        return 1
    finally:
        page.close()
        chrome.close()


def _cmd_engine(args: argparse.Namespace) -> int:
    """Run our own engine loop against a scripted scenario.

    This is how the new loop is tried before it is wired into the product: a JSON
    file names the task, the frames, and what the decider says for each frame. The
    trace it prints is the same trace a live run produces.
    """
    import json as _json

    from .engine.decide import parse
    from .engine.gate import Frame
    from .engine.loop import EngineLoop, Outcome

    if not args.scenario:
        print("give --scenario, a JSON file with task, frames and turns")
        return 2
    try:
        scenario = _json.loads(Path(args.scenario).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"could not read the scenario: {exc}")
        return 2

    frames = [
        Frame(
            width=int(raw.get("width", 1920)),
            height=int(raw.get("height", 1080)),
            meta={
                "windows": raw.get("windows", 1),
                **({"changed_rect": raw["changed_rect"]} if "changed_rect" in raw else {}),
            },
        )
        for raw in scenario.get("frames", [])
    ] or [Frame(width=1920, height=1080, meta={"windows": 1, "changed_rect": [0, 0, 1920, 1080]})]

    class Scripted:
        def __init__(self) -> None:
            self.index = 0

        def newest(self) -> Frame:
            frame = frames[min(self.index, len(frames) - 1)]
            self.index += 1
            return frame

    turns = [list(turn) for turn in scenario.get("turns", [])]
    executed: list[str] = []

    def decide(frame: Frame, task: str, said: Any, turn: Any = None) -> list[Any]:
        lines = turns.pop(0) if turns else ['done "script finished"']
        return [parsed for parsed in (parse(line) for line in lines) if parsed is not None]

    def execute(decision: Any) -> Outcome:
        executed.append(decision.summary())
        return Outcome(True, verified=True, detail="scripted")

    engine = EngineLoop(
        capture=Scripted(),
        decide=decide,
        execute=execute,
        max_steps=int(scenario.get("max_steps", 10)),
    )
    run = engine.run(str(scenario.get("task", "")))
    print(run.render())
    print(f"executed: {len(executed)}")
    return 0 if run.finished else 1


def _cmd_script(args: argparse.Namespace) -> int:
    """Write run.py beside a skill, so the second run is a program."""
    from .scripts import load_replay, write_script
    from .skills import SkillError, load_skill

    if not args.skill:
        print("give --skill, the folder of a skill with a replay.json")
        return 2
    try:
        skill = load_skill(Path(args.skill))
    except SkillError as exc:
        print(f"could not load that skill: {exc}")
        return 1
    replay = load_replay(skill)
    if replay is None:
        print(f"{skill.name} has no replay.json, so there is nothing to script")
        return 1
    try:
        path = write_script(skill, replay)
    except ValueError as exc:
        print(f"not scripted: {exc}")
        return 1
    print(f"wrote {path}")
    print(f"run it with: python {path} --url <page> --set <gap>=<value>")
    return 0


def _cmd_draft(args: argparse.Namespace) -> int:
    """Draft a skill from a page's own structure, and leave it as a draft."""
    from .browser.cdp import BrowserUnavailable, CdpError, open_page
    from .drafting import draft_skill, inspect
    from .skills import SkillError

    if not args.url or not args.name:
        print("give --url and --name")
        return 2
    try:
        chrome, page = open_page("about:blank", headless=not args.headed)
    except BrowserUnavailable as exc:
        print(f"no browser to read: {exc}")
        return 1
    try:
        page.navigate(args.url)
        found = inspect(page.elements(), app=args.app or args.url, source=args.url)
        print(found.render())
        skill = draft_skill(
            found,
            Path(args.root) / args.name,
            name=args.name,
            when=[part.strip() for part in (args.when or "").split(",") if part.strip()],
        )
        print(f"\ndrafted {skill.name} at {skill.path} (a draft: it runs in review)")
        return 0
    except (CdpError, SkillError) as exc:
        print(f"could not draft: {exc}")
        return 1
    finally:
        page.close()
        chrome.close()


def _media_selftest(send: bool) -> int:
    """Run the fixed set of media instructions, one line each, in words.

    Without --keys nothing is pressed: each line says what the sentence was understood
    to mean and which path would serve it. With --keys the same lines run for real and
    each says what actually happened - the sentence the pill would show, and how long
    it took - because the only way to know whether "play kesariya on youtube" plays it
    is to run it and read the session afterwards.

    The output is written for a person reading it once, not for a table to decode:
    every line is "what he said -> what it did", and the ones that did not work are
    named at the end.
    """
    from .media import SPOKEN_SET, parse, route_for

    router = None
    if send:
        from .media import router_for

        print("This will change what is playing on this machine: it presses the media")
        print("keys and opens pages. Say stop, or close this window, to end it.")
        print()
        router = router_for()

    understood = 0
    worked = 0
    missed: list[str] = []
    for number, (text, action, app, query) in enumerate(SPOKEN_SET, start=1):
        command = parse(text)
        right = command is not None and command.action == action and command.app == app and command.query == query
        understood += bool(right)
        label = f"{number:>2}. {text!r}"
        if command is None:
            print(f"{label:46} -> not a media command at all")
            missed.append(text)
            continue
        route = route_for(command)
        meant = command.line()
        if router is None:
            print(f"{label:46} -> {meant}. {route.detail}. About {route.cost_ms} ms.")
            continue
        try:
            result = router.run(command)
        except (OSError, RuntimeError) as exc:
            print(f"{label:46} -> could not run: {exc}")
            missed.append(text)
            continue
        worked += bool(result.ok)
        if not result.ok:
            missed.append(text)
        print(f"{label:46} -> {result.said} ({result.ms} ms, {result.path})")

    print()
    print(f"{understood} of {len(SPOKEN_SET)} sentences were understood as the right command.")
    if router is None:
        print("Nothing was pressed. Run it again with --keys to try them for real.")
        return 0 if understood == len(SPOKEN_SET) else 1
    print(f"{worked} of {len(SPOKEN_SET)} played and were confirmed by the system media session.")
    if missed:
        print("These did not work: " + ", ".join(repr(text) for text in missed))
    return 0 if worked == len(SPOKEN_SET) else 1


def _open_selftest(go: bool) -> int:
    """Resolve the fixed set of real phrasings against this machine's own apps.

    The point is not the percentage: it is which rows did not resolve, named. A
    machine that has no Spotify installed will fail the Spotify row, and that is
    information rather than a regression.
    """
    from . import opening

    apps = opening.app_index(refresh=go)
    passed = 0
    rows: list[str] = []
    for phrase, _kind, name in opening.SPOKEN_OPEN_SET:
        opened = opening.resolve(phrase, apps=apps)
        found = opened.target
        good = found is not None and found.name.lower() == name.lower()
        passed += good
        where = f"{found.kind}: {found.name} -> {found.target}" if found is not None else opened.said
        rows.append(f"{'ok  ' if good else 'FAIL'}  {phrase!r:44} {opened.score:4.2f}  {where}")
    print("\n".join(rows))
    from . import closing

    for phrase, name, force in closing.SPOKEN_CLOSE_SET:
        command = closing.parse(phrase)
        resolved = opening.resolve(command.target, apps=apps) if command is not None else None
        found = resolved.target if resolved is not None else None
        closed_force = bool(command.force) if command is not None else False
        good = found is not None and found.name.lower() == name.lower() and closed_force == force
        passed += good
        where = f"{found.kind}: {found.name}" if found is not None else (resolved.said if resolved else "not a close")
        verb = "force close" if force else "close"
        rows.append(f"{'ok  ' if good else 'FAIL'}  {phrase!r:44} {verb:11} {where}")
    print("\n".join(rows[-len(closing.SPOKEN_CLOSE_SET) :]))
    total = len(opening.SPOKEN_OPEN_SET) + len(closing.SPOKEN_CLOSE_SET)
    print(f"\n{passed}/{total} resolved to the thing he meant, against {len(apps)} installed apps")
    if sys.platform != "win32":
        # The built-in table names Windows programs, so on another machine some rows
        # are answered by it rather than by anything installed. Say so: a number that
        # reads like a Windows result and is not one is worse than no number.
        print(
            "this machine is not Windows: the built-in Windows entries answer some rows, "
            "so this checks the tables rather than an installed-app scan"
        )
    return 0 if passed == total else 1


def _cmd_open(args: argparse.Namespace) -> int:
    """What "open <name>" resolves to on this machine, and optionally open it.

    Resolution is the whole point: "crome", "yutub" and "bluetooth settings" have to
    land on Chrome, YouTube and the Bluetooth page, and a name nothing resembles has
    to be a sentence rather than a guess. Nothing is opened unless --go.
    """
    from . import opening

    if args.selftest:
        return _open_selftest(go=args.refresh)

    if not args.name:
        print("say what to open: drishti open chrome")
        return 2
    opened = opening.resolve(args.name, apps=opening.app_index(refresh=args.refresh))
    print(opened.said)
    if opened.target is not None:
        print(f"  {opened.target.kind}: {opened.target.name} -> {opened.target.target} (score {opened.score:.2f})")
    if not opened.ok:
        return 1
    if not args.go:
        print("  nothing opened: pass --go to open it")
        return 0
    opening.open_uri(opened.target.target) if opened.target else None
    return 0


def _cmd_media(args: argparse.Namespace) -> int:
    """What is playing, and the media keys that change it.

    `--dry` is the honest default for a machine without a player: it parses the
    instruction and prints the key it would press, and presses nothing. `--keys`
    sends the real media keys, which only works on Windows.
    """
    from .media import WindowsSession, parse, presses_for

    if getattr(args, "selftest", False):
        return _media_selftest(send=bool(args.keys))

    session = WindowsSession()
    state = session.now_playing()
    if not args.text:
        print(state.line())
        return 0

    command = parse(args.text)
    if command is None:
        print(f"not a media instruction: {args.text!r}")
        return 2

    if not args.keys:
        if command.action == "now":
            print(state.line())
            return 0
        if command.action in ("play_track", "play_mood"):
            where = f" in {command.app}" if command.app else ""
            print(f"would search{where} for {command.query!r}, then confirm from the session reader")
            return 0
        count = presses_for(command, state)
        print(f"would press {command.action} {count} time(s) (nothing pressed: pass --keys to send it)")
        return 0

    from .media import router_for

    # The same parts the session uses. A CLI that took the old callback route would
    # press keys while the product opens a watch URL, and the check would prove a
    # path nobody runs.
    router = router_for()
    result = router.run(command)
    print(result.said)
    return 0 if result.ok else 1


def _cmd_client(args: argparse.Namespace) -> int:
    """Run our client against a brain: the executable a person launches."""
    from .client.app import Client, ClientReport
    from .client.desktop import desktop
    from .client.dispatch import Dispatcher, desktop_actor
    from .client.trouble import BrainTrouble

    # The main thread keeps the desktop, as in the packaged entry point: claimed before
    # the actor is built, so the actor is made and driven on this thread, while the
    # asyncio loop below runs on one of its own. `client/desktop.py` has the reasoning.
    desktop().served_here()
    # --desktop used to be the only way to get an actor, so `drishti client --mode
    # drive` offered dry-run and then refused to open. Asking to drive implies the
    # desktop, and both this and the packaged entry point ask the same function.
    actor = desktop_actor() if (args.desktop or args.mode != "dry-run") else None
    dispatcher = Dispatcher(actor=actor, mode=args.mode)
    client = Client(
        args.url,
        mode=args.mode,
        dispatcher=dispatcher,
        seconds=args.seconds,
        utterance=args.utterance,
        exit_when_done=args.exit_when_done,
        frames=args.frames,
        target_app=args.target_app,
    )
    outcome: dict[str, Any] = {}

    def run_the_loop() -> None:
        try:
            outcome["report"] = asyncio.run(client.run())
        except BaseException as exc:  # carried to the main thread and answered there
            outcome["error"] = exc
        finally:
            desktop().stop()

    loop_thread = threading.Thread(target=run_the_loop, name="drishti-loop", daemon=True)
    try:
        loop_thread.start()
        desktop().serve_here()
        loop_thread.join(20.0)
        if "error" in outcome:
            raise outcome["error"]
        report = cast("ClientReport", outcome["report"])
    except BrainTrouble as exc:
        # The same three failures, the same sentences and the same statuses as the
        # packaged entry point: `drishti client` is the scriptable path to the same
        # session, and a script that reads its status must get the same numbers.
        print(exc.sentence)
        return exc.status
    except Exception as exc:
        print(f"the session ended early: {type(exc).__name__}: {exc}")
        return 1
    if args.json:
        print(
            json.dumps(
                {
                    "url": report.url,
                    "session": report.session,
                    "modes": client.modes(),
                    "capabilities": client.capabilities(),
                    "commands": report.commands,
                    "said": report.said,
                    "tasks": report.tasks,
                    "errors": report.errors,
                    "closed": report.closed,
                },
                ensure_ascii=False,
            )
        )
        # A session that ended with an error is not a success just because it
        # printed JSON: the model-unreachable and 401 paths both reported their
        # error in this array and still exited 0, which a script cannot tell from
        # a clean run. The report owns the rule, so this path and the packaged
        # client cannot drift apart.
        return report.exit_code
    _print_client_report(report, client)
    return report.exit_code


def _print_client_report(report: Any, client: Any) -> None:
    offered = ", ".join(client.modes())
    print(f"connected to {report.url}")
    print(f"offering modes: {offered or 'none'}")
    if report.commands:
        print(f"lines carried out: {len(report.commands)}")
        for command in report.commands:
            mark = "ok" if command["ok"] else "refused"
            print(f"  {mark}: {command['line']} -> {command['did'] or command['error']}")
    if report.tasks:
        print("tasks:")
        for task in report.tasks:
            print(f"  {task.get('state')}: {task.get('title')}")
    for error in report.errors:
        print(f"the brain reported: {error}")
    print(f"session closed: {report.closed or 'still open'}")


def _cmd_record(args: argparse.Namespace) -> int:
    """Turn a captured event log into replay.json for a skill folder."""
    from .recorder import record_events, resolver_from_elements
    from .record import RecordError
    from .structure.elements import ActionError, tree_from_json

    if not args.events:
        print("give --events (a captured log) and --folder (the skill folder to write)")
        return 2
    if not args.folder:
        print("give --folder: replay.json is written into a skill folder")
        return 2
    resolve = None
    if args.tree:
        try:
            elements = tree_from_json(json.loads(Path(args.tree).read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError, ActionError) as exc:
            print(f"could not read {args.tree}: {exc}")
            return 1
        resolve = resolver_from_elements(elements)
    try:
        events = json.loads(Path(args.events).read_text(encoding="utf-8"))
        recorder = record_events(
            events if isinstance(events, list) else list(events.get("events", [])),
            name=args.name or Path(args.folder).name,
            resolve=resolve,
            when=tuple(w.strip() for w in args.when.split(",") if w.strip()),
            app=args.app,
        )
        path = recorder.save(args.folder)
    except (OSError, json.JSONDecodeError, RecordError) as exc:
        print(f"could not record: {exc}")
        return 1
    print(f"wrote {path} with {len(recorder.recording.steps)} step(s)")
    for note in recorder.notes:
        print(f"  note: {note}")
    return 0


def _cmd_first_run(args: argparse.Namespace) -> int:
    """Check every piece the client needs, and install what can be installed."""
    from .firstrun import report, run

    result = run(fix=args.fix)
    print(report(result))
    return 0 if result["ready"] or not args.fix else 1


def _cmd_tunnel(args: argparse.Namespace) -> int:
    from drishti.phone.tunnel import run

    cfg = load_config(
        args.config,
        overrides={
            "tunnel_brain_port": args.brain_port,
            "tunnel_consent_port": args.consent_port,
            "tunnel_origin_port": args.origin_port,
        },
    )
    return run(cfg, args.origin_only)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=APP_NAME.lower(),
        description=f"{APP_NAME} {__version__}: a local screen-and-voice agent",
    )
    p.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--config", help="TOML config path")
        sp.add_argument(
            "--key-env",
            action="append",
            metavar="VENDOR=ENV",
            help="read VENDOR's key from env var ENV (e.g. anthropic=MY_CLAUDE_KEY)",
        )
        sp.add_argument("--display", type=int, help="0 = display under cursor (default), N = Nth display")
        sp.add_argument(
            "--exclude-app", action="append", metavar="BUNDLE_ID", help="hide an app from capture (macOS only)"
        )
        sp.add_argument("--capture-backend", default="auto", choices=["auto", "sck", "mss", "ladder"])

    r = sub.add_parser("run", help="run the agent loop")
    common(r)
    r.add_argument("--provider", help="vendor:model, e.g. openrouter:google/gemini-3.1-flash-lite")
    r.add_argument("--decider", help="local | openai:gpt-6-luna | structured:<provider> | jev | nemotron")
    r.add_argument("--text", help="task text")
    r.add_argument("--voice", action="store_true", help="listen on the microphone")
    r.add_argument("--voice-file", help="use a 16-bit WAV file as the microphone")
    r.add_argument(
        "--stt",
        help="speech-to-text spec, e.g. openai:gpt-4o-mini-transcribe, deepseek:asr, or parakeet:v3 or "
        "whisper-local to keep the audio on this machine (setup: the README section Voice that stays on this machine)",
    )
    r.add_argument("--stt-language", metavar="CODE", help=STT_LANGUAGE_HELP)
    mode = r.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True, help="print commands, inject nothing (default)")
    mode.add_argument("--live", action="store_true", help="inject real input")
    r.add_argument("--yes-live", action="store_true", help="skip the interactive live-mode confirmation")
    r.add_argument("--max-turns", type=int, help="turn limit (default: 10 with --live, 6 in dry-run)")
    r.add_argument("--fps", type=float)
    r.add_argument("--runs-dir")
    r.add_argument("--no-tap", action="store_true", help="disable the input monitor (dry-run only on Windows)")
    r.add_argument(
        "--no-confirm", action="store_true", help="skip eligible low-risk prompts; required confirmations still ask"
    )
    r.add_argument("--quiet", action="store_true", help="hide mapped OS events")
    r.set_defaults(func=cmd_run)

    u = sub.add_parser("undo", help="take back the last action the agent took, or the last few")
    common(u)
    u.add_argument("--last", type=int, default=1, help="how many actions to take back, newest first (default: 1)")
    u.add_argument("--dry-run", action="store_true", help="say what would be taken back, and send nothing")
    u.add_argument("--runs-dir", help="where the journal is (default: the configured runs folder)")
    u.set_defaults(func=cmd_undo)

    w = sub.add_parser("watch", help="say when something appears: a phrase, a window title, or a file")
    common(w)
    w.add_argument("words", nargs="*", help="what to watch for: a phrase, a window title, or a file name")
    w.add_argument("--window", help="read this window's text (default: the window in front)")
    w.add_argument("--title", action="store_true", help="the words are a window title that should open")
    w.add_argument("--file", metavar="FOLDER", help="watch a folder for a new file instead of the screen")
    w.add_argument("--timeout", type=float, default=0.0, help="give up after this many seconds (0: no limit)")
    w.add_argument("--interval", type=float, help="how often to look, in seconds (default: 2)")
    w.add_argument("--confirm", type=float, help="how long a sighting must last to count (default: 2)")
    w.add_argument("--repeat", action="store_true", help="speak for every appearance, not only the first")
    w.set_defaults(func=cmd_watch)

    h = sub.add_parser("handoff", help="show the task that was stopped part-way, and what changed since")
    common(h)
    h.add_argument("--clear", action="store_true", help="forget it instead of showing it")
    h.add_argument("--runs-dir")
    h.set_defaults(func=cmd_handoff)

    d = sub.add_parser("doctor", help="check permissions, keys and providers")
    common(d)
    d.add_argument("--ping", action="store_true", help="send a tiny request to each provider with a key")
    d.add_argument("--ping-spec", action="append", help="provider spec to ping (repeatable)")
    d.add_argument("--stt", help="check this speech-to-text spec instead of the configured one (e.g. whisper-local)")
    d.add_argument("--stt-language", metavar="CODE", help=STT_LANGUAGE_HELP)
    d.set_defaults(func=cmd_doctor)

    m = sub.add_parser("models", help="list a provider's public models (OpenRouter, Vercel AI Gateway); no key is sent")
    m.add_argument("--config", help="TOML config path")
    m.add_argument("--provider", dest="catalog_vendor", choices=["openrouter", "vercel"])
    m.add_argument("--vision", action="store_true", help="only models that take images")
    m.add_argument("--tools", action="store_true", help="only models that call tools")
    m.add_argument("--json", action="store_true", help="machine-readable output (for the app's model picker)")
    m.add_argument("--refresh", action="store_true", help="fetch now instead of using the cache (24 h)")
    m.set_defaults(func=cmd_models)

    rp = sub.add_parser("replay", help="print a recorded run (JSONL) with its timing table")
    rp.add_argument("run", nargs="?", default="runs", help="run file or runs/ directory (latest)")
    rp.set_defaults(func=cmd_replay)

    jr = sub.add_parser("journal", help="read the action journal back in order; sends nothing, runs nothing")
    jr.add_argument(
        "journal_path", nargs="?", default="", metavar="JOURNAL", help="journal.jsonl (default: the runs dir's)"
    )
    jr.add_argument("--html", metavar="OUT", default="", help="write a self-contained page instead of printing")
    jr.add_argument("--last", type=int, default=None, metavar="N", help="only the most recent N actions")
    jr.add_argument(
        "--since", default="", metavar="TIME", help="only actions at or after this local time (2026-12-18T07:12)"
    )
    jr.add_argument("--until", default="", metavar="TIME", help="only actions at or before this local time")
    jr.add_argument("--json", action="store_true", help="one JSON object, for a caller that wants the fields")
    jr.add_argument("--config", help="TOML config path")
    jr.add_argument("--runs-dir", help="where the journal is, when no path is given")
    jr.set_defaults(func=cmd_journal)

    rc = sub.add_parser("recall", help="ask the action journal a question: where a file went, what happened on a day")
    rc.add_argument(
        "question",
        help='the question, in English, Telugu, Hindi or Tenglish: drishti recall "where did I put the invoice"',
    )
    rc.add_argument("--journal", default="", metavar="JOURNAL", help="journal.jsonl (default: the runs dir's)")
    rc.add_argument("--json", action="store_true", help="one JSON object, for a caller that wants the fields")
    rc.add_argument("--config", help="TOML config path")
    rc.add_argument("--runs-dir", help="where the journal is, when no path is given")
    rc.set_defaults(func=cmd_recall)

    lk = sub.add_parser("look", help="answer a question about what is on the screen, with a model on this machine")
    lk.add_argument(
        "question",
        nargs="?",
        default="what is on my screen?",
        help='what to ask about the screen: drishti look "what is this error"',
    )
    lk.add_argument("--json", action="store_true", help="one JSON object, for a caller that wants the fields")
    lk.add_argument("--config", help="TOML config path")
    lk.set_defaults(func=cmd_look)

    en = sub.add_parser(
        "enrol",
        help="learn your voice, so a television is not answered as if it were you",
        description=(
            "Record a few seconds of your own voice and save it as this machine's enrolled "
            "speaker. After that a turn starts on your voice and not on another one. "
            "`drishti enrol --status` says whether a voice is enrolled and whether the gate "
            "is switched off. It separates voices by their spectrum, so it cannot tell you "
            "from a recording of you, and it is not a security control."
        ),
    )
    en.add_argument("--seconds", type=float, default=6.0, help="how long to record, in seconds")
    en.add_argument("--status", action="store_true", help="say what is enrolled, and change nothing")
    en.add_argument("--forget", action="store_true", help="delete the enrolled voice")
    en.add_argument("--json", action="store_true", help="one JSON object")
    en.set_defaults(func=cmd_enrol)

    b = sub.add_parser("bench", help="measure capture and provider latency, or Live mode vs the planner (bench live)")
    common(b)
    b.add_argument("target", nargs="?", default="capture", choices=["capture", "live"])
    b.add_argument("-n", type=int, default=10)
    b.add_argument("--provider", help="also ping this provider")
    b.add_argument("--provider-n", type=int, default=3)
    lb = b.add_argument_group("bench live (FixtureApp, background mode, scripted WAV request)")
    lb.add_argument("--runs", type=int, default=10)
    lb.add_argument("--modes", default="live,planner", help="comma list: live, planner")
    lb.add_argument(
        "--clients",
        default="headless",
        help="comma list: headless, overlay (the client with the companion overlay the app shows)",
    )
    lb.add_argument("--live-provider", default="gemini-live:gemini-4-live")
    lb.add_argument(
        "--planner", default="gemini-computer-use:gemini-3.5-flash-lite", help="provider for the planner loop"
    )
    lb.add_argument("--decider", help="decider for the safety gate and check (default from config)")
    lb.add_argument("--stt", help="speech-to-text for the planner path")
    lb.add_argument("--drishti", help="path to the native client (default app/build/drishti-client)")
    lb.add_argument("--fixture", help="path to FixtureApp.app (default app/build/FixtureApp.app)")
    lb.add_argument("--wav", help="request WAV (16-bit mono); default: generated with `say`")
    lb.add_argument("--timeout", type=float, default=40.0, help="seconds per run")
    lb.add_argument("--pause", type=float, default=2.0, help="seconds between runs")
    lb.add_argument("--out-dir", help="logs and results.json (default: a temp dir)")
    lb.add_argument("--json", help="also copy results.json here")
    b.set_defaults(func=cmd_bench)
    serve = sub.add_parser("serve", help="run the brain the clients talk to")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument(
        "--no-confirm",
        action="store_true",
        help="skip prompts for an explicitly fixed fake: script in a declared background app on loopback",
    )
    for key in ("provider", "decider", "stt", "config", "pointer"):
        serve.add_argument("--" + key)
    serve.add_argument("--stt-language", metavar="CODE", help=STT_LANGUAGE_HELP)
    serve.add_argument("--runs-dir", help="write a JSONL timing log per app session here (local only)")
    serve.add_argument(
        "--adaptive-brains",
        action="store_true",
        help="probe this machine and use separate router, vision and planner roles",
    )
    serve.add_argument(
        "--confirm-groq-free",
        action="store_true",
        help=(
            "allow Groq only after confirming this key belongs to a Free org and approving cloud "
            "input. Groq is the fast path and never the serving path: Free is 100 requests a day and "
            "8,000 tokens a minute, about two vision turns a minute, so a limit hit at lunchtime is "
            "the quota and not a broken app"
        ),
    )
    serve.add_argument(
        "--enable-openrouter-free",
        action="store_true",
        help="allow zero-price :free OpenRouter endpoints to receive cloud input",
    )
    serve.add_argument(
        "--status-tts-command",
        metavar="JSON_ARGV",
        help="existing TTS command that accepts one status sentence on stdin and plays it",
    )
    serve.set_defaults(func=_cmd_serve)
    tunnel = sub.add_parser("tunnel", help="open a temporary, authenticated phone tunnel")
    tunnel.add_argument("--config", help="trusted TOML config path")
    tunnel.add_argument("--brain-port", type=int, help="loopback port of the local brain")
    tunnel.add_argument("--consent-port", type=int, help="desktop-only pairing port (0 picks a free port)")
    tunnel.add_argument("--origin-port", type=int, help="loopback port of the authenticated phone origin")
    tunnel.add_argument(
        "--origin-only", metavar="HTTPS_URL", help="serve the phone origin for an existing named tunnel"
    )
    tunnel.set_defaults(func=_cmd_tunnel)
    speech = sub.add_parser("speech-model", help="on-device speech-to-text: download, check or remove the model")
    speech.add_argument("action", choices=["install", "status", "remove"])
    speech.add_argument(
        "model",
        nargs="?",
        default="parakeet:v3",
        choices=[
            "parakeet:v3",
            "canary:180m-flash",
            "whisper:small",
            "whisper:turbo",
            "swanada:te",
            "swanada:hi",
        ],
    )
    speech.set_defaults(func=cmd_speech_model)
    mcp = sub.add_parser("mcp", help="expose local brain tools over stdio or HTTP")
    mcp.add_argument("--http", metavar="127.0.0.1:8766")
    mcp.set_defaults(func=cmd_mcp)
    from .update import add_parser as add_update_parser

    add_update_parser(sub)  # drishti update check|download (design: src/drishti/update.py)

    notes = sub.add_parser("notes", help="per-app notes: instructions the model follows in one app only")
    notes.add_argument("--config", help="TOML config path")
    notes.add_argument("--json", action="store_true", help="one JSON object (Drishti.app reads it)")
    nsub = notes.add_subparsers(dest="notes_cmd")
    nsub.add_parser("list", help="show every app's notes (the default)")
    na = nsub.add_parser("add", help='add a note for an app: drishti notes add Mail "Sign emails with Best, Sam"')
    na.add_argument("app")
    na.add_argument("text")
    nr = nsub.add_parser("remove", help="forget every note for an app")
    nr.add_argument("app")
    nsub.add_parser("clear", help="forget all notes for all apps")
    notes.set_defaults(func=cmd_notes)

    perms = sub.add_parser("permissions", help="what Drishti may do in one app: read only, confirm, or free")
    perms.add_argument("--config", help="TOML config path")
    perms.add_argument("--json", action="store_true", help="one JSON object (Drishti.app reads it)")
    psub = perms.add_subparsers(dest="permissions_cmd")
    psub.add_parser("list", help="show every app's level (the default)")
    pa = psub.add_parser("set", help="set one app's level: drishti permissions set Chrome read_only")
    pa.add_argument("app")
    pa.add_argument("level", choices=["read_only", "confirm", "free"])
    pr = psub.add_parser("clear", help="forget one app's level, so it goes back to the default")
    pr.add_argument("app")
    psub.add_parser("clear-all", help="forget every app's level")
    perms.set_defaults(func=cmd_permissions)

    make = sub.add_parser("make", help="build a document, deck, image or video file")
    make.add_argument("instruction")
    make.add_argument("--out", default=".")
    make.add_argument(
        "--format", default=None, choices=["pptx", "docx", "png", "image", "gif", "mp4", "md", "txt", "csv"]
    )
    make.set_defaults(func=_cmd_make)

    do = sub.add_parser("do", help="carry out one or several instructions in order")
    do.add_argument("instruction")
    do.add_argument("--out", default=".")
    do.add_argument("--no-split", action="store_true")
    do.add_argument(
        "--skills", default="", help="folder of skills to match first (default: every folder this machine reads)"
    )
    do.set_defaults(func=_cmd_do)

    free = sub.add_parser("free-models", help="the OpenRouter free models that can see a screen")
    free.set_defaults(func=_cmd_free_models)

    local = sub.add_parser("local", help="the local model this machine could run, and what it has")
    local.set_defaults(func=_cmd_local)

    status = sub.add_parser("status", help="which layer serves each piece: ours or the vendored one")
    status.add_argument("--engine", default="")
    status.set_defaults(func=_cmd_status)
    disclosure = sub.add_parser("disclosure", help="every service that receives a screen, a word or a voice")
    disclosure.set_defaults(func=_cmd_disclosure)

    languages = sub.add_parser(
        "languages", help="the languages the instant lane answers, and how many phrases each ships"
    )
    languages.add_argument("--json", action="store_true")
    languages.set_defaults(func=_cmd_languages)

    lessons = sub.add_parser("lessons", help="what this machine has learned from its own failed lines")
    lessons.add_argument("--forget", default="", help="forget one app's lessons, or 'all'")
    lessons.add_argument("--json", action="store_true")
    lessons.add_argument("--config", default=None)
    lessons.set_defaults(func=_cmd_lessons)

    memory = sub.add_parser(
        "memory", help="what this machine has done: the runs it can repeat, and where a control was"
    )
    memory.add_argument("action", nargs="?", default="", help="show, find, forget or correct")
    memory.add_argument("what", nargs="?", default="", help="a run id, a word to find, or an app to forget")
    memory.add_argument("said", nargs="?", default="", help="what to do instead, for `correct`")
    memory.add_argument("--limit", type=int, default=20)
    memory.add_argument("--json", action="store_true")
    memory.add_argument("--config", default=None)
    memory.set_defaults(func=_cmd_memory)

    again = sub.add_parser("again", help='what "do that again" would repeat, and why it will not')
    again.add_argument("--app", default="", help="the app whose last run to repeat (default: the newest run)")
    again.add_argument("--json", action="store_true")
    again.add_argument("--config", default=None)
    again.set_defaults(func=_cmd_again)

    skills = sub.add_parser("skills", help="list skills, match one to a request, or import one")
    skills.add_argument("--keep", action="store_true", help="keep the skill the last run offered")
    skills.add_argument("--drop", action="store_true", help="never offer that skill again")
    skills.add_argument("--import-from", dest="import_from", default="", help="a skill folder to import")
    skills.add_argument("--overwrite", action="store_true", help="replace an existing skill of the same name")
    skills.add_argument("request", nargs="?", default="")
    skills.add_argument("--root", default="", help="one folder instead of every folder this machine reads")
    skills.set_defaults(func=_cmd_skills)

    indicator = sub.add_parser("indicator", help="show the floating listening indicator")
    indicator.add_argument("--seconds", type=float, default=1.2)
    indicator.add_argument("--state", default="", help="hold one state instead of walking through them")
    indicator.add_argument("--headless", action="store_true")
    indicator.add_argument("--preview", default="", help="write the design preview image to this path and exit")
    indicator.add_argument("--scale", type=float, default=1.5, help="preview scale")
    indicator.set_defaults(func=_cmd_indicator)

    elements = sub.add_parser("elements", help="render the numbered element vocabulary from a dumped tree")
    elements.add_argument("--from-json", default="")
    elements.add_argument("--dump", default="", help="read the live Windows UI tree into this JSON file")
    elements.add_argument(
        "--title", default="", help="window whose title contains this text (default: the foreground window)"
    )
    elements.add_argument("--max-lines", type=int, default=80)
    elements.add_argument("--action", default="", help='check one action against the tree, e.g. "click(2)"')
    elements.add_argument("--any-token", action="store_true", help="skip the snapshot-token check")
    elements.set_defaults(func=_cmd_elements)

    first = sub.add_parser("first-run", help="check every piece, and install what can be installed")
    first.add_argument("--fix", action="store_true", help="run the install commands for what is missing")
    first.set_defaults(func=_cmd_first_run)

    client = sub.add_parser("client", help="run our client against a brain")
    client.add_argument("--url", default="ws://127.0.0.1:8765/v1/session")
    client.add_argument("--mode", default="dry-run", choices=["dry-run", "drive"])
    client.add_argument("--utterance", default="", help="say this once the session opens")
    client.add_argument("--seconds", type=float, default=30.0, help="how long to stay connected")
    client.add_argument("--exit-when-done", action="store_true", help="leave when the last task finishes")
    client.add_argument("--desktop", action="store_true", help="carry lines out on this machine's desktop")
    client.add_argument("--target-app", default="", help="limit capture and input to this app (background mode)")
    client.add_argument(
        "--frames",
        default="",
        help="send this image as the screen, for a machine with no capture backend (a debugging aid)",
    )
    client.add_argument("--json", action="store_true")
    client.set_defaults(func=_cmd_client)

    record = sub.add_parser("record", help="turn a captured event log into a skill's replay.json")
    record.add_argument("--events", default="")
    record.add_argument("--folder", default="")
    record.add_argument("--tree", default="", help="a captured element tree, so clicks are named not pointed")
    record.add_argument("--name", default="")
    record.add_argument("--when", default="")
    record.add_argument("--app", default="")
    record.set_defaults(func=_cmd_record)

    browser = sub.add_parser("browser", help="read a page as elements and act on one through CDP")
    browser.add_argument("--url", default="")
    browser.add_argument("--action", default="", help='an action to carry out, e.g. "click(3)"')
    browser.add_argument("--max-lines", type=int, default=40)
    browser.add_argument("--headed", action="store_true", help="show the browser window instead of running headless")
    browser.add_argument("--keep-open", action="store_true", help="leave the window open until Ctrl-C")
    browser.set_defaults(func=_cmd_browser)

    engine = sub.add_parser("engine", help="run our own engine loop against a scripted scenario")
    engine.add_argument("--scenario", default="", help="a JSON file with task, frames and turns")
    engine.set_defaults(func=_cmd_engine)

    script = sub.add_parser("script", help="write run.py beside a skill, from its replay")
    script.add_argument("--skill", default="", help="the skill folder")
    script.set_defaults(func=_cmd_script)

    draft = sub.add_parser("draft", help="draft a skill by reading a page's structure")
    draft.add_argument("--url", default="", help="the page to read")
    draft.add_argument("--name", default="", help="the skill name, lower case with dashes")
    draft.add_argument("--when", default="", help="comma separated trigger phrases")
    draft.add_argument("--app", default="", help="what to call this app in the draft")
    draft.add_argument("--root", default="skills")
    draft.add_argument("--headed", action="store_true")
    draft.set_defaults(func=_cmd_draft)

    op = sub.add_parser("open", help='resolve "open <name>" on this machine, and open it with --go')
    op.add_argument("name", nargs="?", default="", help='what to open, e.g. "crome" or "bluetooth settings"')
    op.add_argument("--go", action="store_true", help="actually open it")
    op.add_argument("--selftest", action="store_true", help="resolve the fixed set of real phrasings")
    op.add_argument(
        "--refresh", action="store_true", help="rescan the installed apps instead of using the day-old list"
    )
    op.set_defaults(func=_cmd_open)

    media = sub.add_parser("media", help="what is playing, and the keys that change it")
    media.add_argument("text", nargs="?", default="", help='an instruction, e.g. "pause chey"')
    media.add_argument("--keys", action="store_true", help="send the real media keys (Windows only)")
    media.add_argument("--selftest", action="store_true", help="run the fixed set of spoken media commands")
    media.set_defaults(func=_cmd_media)

    live = sub.add_parser("live", help="run the whole loop; a dry run unless --listen")
    live.add_argument("--script", default="", help="a transcript to plan from, for a dry run")
    live.add_argument("--listen", action="store_true", help="use the real microphone and the real runner")
    live.add_argument("--check", action="store_true", help="report which pieces this machine has")
    live.add_argument("--log", default="", help="write the intent log (one JSON object per utterance) here")
    live.set_defaults(func=_cmd_live)

    talk = sub.add_parser("talk", help="hold Ctrl+Alt+Space to talk, let go to act")
    talk.add_argument("--language", default="", help="the language to transcribe, when the backend needs telling")
    talk.set_defaults(func=_cmd_talk)

    probe = sub.add_parser("capture-probe", help="report the screen capture ladder, optionally grabbing one frame")
    probe.add_argument("--grab", action="store_true")
    probe.add_argument("--max-edge", type=int, default=1280)
    probe.add_argument("--out", default="", metavar="PATH", help="write the grabbed frame here as a PNG")
    probe.set_defaults(func=_cmd_capture_probe)

    app = sub.add_parser("app", help="open Drishti Studio desktop window (unified UI + runner)")
    app.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: pick a free port)")
    app.add_argument("--browser", action="store_true", help="open in the default browser instead of native window")
    app.add_argument("--no-open", action="store_true", help="start the local server without opening a window")
    app.add_argument("--live", action="store_true", help="start with LIVE desktop control enabled")
    app.set_defaults(func=_cmd_app)

    return p


def safe_console() -> None:
    """Make the console able to print any character the product reads.

    Windows consoles default to cp1252, and a window whose accessibility name
    carries U+200E (a left-to-right mark, which real apps put in their names) kills
    `drishti elements` with UnicodeEncodeError while it is printing the tree it has
    already read. That crash happens in his own terminal, not only in CI, so the
    fix is here: UTF-8 where the stream allows it, replacement characters where it
    does not. A name is data; losing one character of it beats losing the command.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError, UnicodeError):
            try:
                reconfigure(errors="replace")
            except (ValueError, OSError, UnicodeError):
                pass


def _arm_fault_dump() -> None:
    """Print every thread's stack if the process is still alive after 30s.

    For the failures where the brain has accepted frames and produced no task:
    the process is alive, the event loop is not answering, and nothing in the
    log says what it is doing. A blocked loop cannot log, so the answer has to
    come from outside it - `faulthandler` writes to stderr from a thread of its
    own, which the runner already collects.

    Off unless `DRISHTI_FAULT_DUMP` is set, so a normal run is untouched.
    """
    if not os.environ.get("DRISHTI_FAULT_DUMP"):
        return
    import faulthandler

    # Repeats, because the interesting moment is whenever the loop stops
    # answering, not a fixed instant after start.
    seconds = float(os.environ.get("DRISHTI_FAULT_DUMP_SECONDS", "30"))
    # A hook that cannot arm must not fail the run it is there to diagnose. faulthandler
    # writes to a file descriptor, and a captured stderr has none - which is how this
    # raised io.UnsupportedOperation on Windows and failed thirty-six tests that only
    # called main(). The real stderr is tried next, and if neither can take it the dump
    # is skipped.
    for stream in (sys.stderr, sys.__stderr__):
        try:
            fd = stream.fileno() if stream is not None else None
        except (AttributeError, OSError, ValueError, io.UnsupportedOperation):
            continue
        if fd is None:
            continue
        faulthandler.dump_traceback_later(seconds, repeat=True, file=fd)
        return


def _brain_log_path() -> Path:
    override = os.environ.get("DRISHTI_BRAIN_LOG", "").strip()
    if override:
        return Path(override)
    from .config import ensure_config_dir

    return ensure_config_dir() / "brain.log"


def _write_brain_log(line: str) -> None:
    try:
        path = _brain_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {line}\n")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    # The element helper, before anything else: a frozen build has no `python -m` to run
    # it with, so the child is this same executable with a private flag - the shape
    # `packaging/bundle_entry.py` already uses for the brain it carries.
    from .structure.win_helper import FLAG as _ELEMENT_HELPER_FLAG
    from .structure.win_helper import main as _element_helper

    given = list(sys.argv[1:] if argv is None else argv)
    if _ELEMENT_HELPER_FLAG in given:
        return _element_helper()
    safe_console()
    _arm_fault_dump()
    _write_brain_log(f"starting: drishti {__version__} argv={given!r}")
    try:
        args = build_parser().parse_args(given)
    except SystemExit as exc:
        if exc.code not in (None, 0):
            _write_brain_log(f"early exit (SystemExit): code={exc.code!r} argv={given!r}")
        raise
    try:
        return int(args.func(args) or 0)
    except ConfigError as exc:
        _write_brain_log(f"error (ConfigError): {exc}")
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        _write_brain_log(f"fatal ({type(exc).__name__}): {exc}")
        raise


if __name__ == "__main__":
    raise SystemExit(main())
