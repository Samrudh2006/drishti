"""The first run: from an installed app to one finished task.

A person who installs Drishti has three questions and no page that answers them:
which keys to hold, whether it has a model to think with, and how to get it onto
their phone. This is the page that answers all three, once, on the machine it
runs on, and then never opens again.

Three rules it keeps, because each one is a way a first run usually lies:

* **It shows readings, not intentions.** A model is ready because a key is in the
  environment or a local server answered with its model list, not because a
  folder exists. The first task is done when the session says a task is done.
* **It does not spend and it does not store a key.** Both ways it offers are
  free. A key is only ever named by the environment variable that holds it; the
  one thing this module writes is `local_llm`, which is a model name, not a
  secret.
* **It is not reachable from anywhere else.** The server binds loopback, the
  path carries a token made for this run, and a request whose Host is not this
  PC is refused. A page on another site cannot drive it.

The server is started by `drishti.client.__main__` on the first launch and
stopped when the client exits, so the page and the session it reports on share
one lifetime.
"""

from __future__ import annotations

import time

import hmac
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import tomllib
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from .. import config as config_module
from .. import readiness
from ..engine import model_defaults
from . import firstrun
from .practice_page import PAGE as PRACTICE_PAGE
from .setup_page import PAGE

HOTKEY_KEYS = ("Ctrl", "Alt", "Space")
# What each key code is called on the page. The hotkey itself is a set of virtual-key
# codes, because that is what the hook sees.
KEY_LABELS = {0x11: "Ctrl", 0x12: "Alt", 0x20: "Space", 0x10: "Shift"}


def keys_of(name: str) -> list[str]:
    """The keys a preset draws, by its name. A name this build does not know is the default."""
    from .hotkey import DEFAULT_HOTKEY, PRESETS

    preset = PRESETS.get(name) or PRESETS[DEFAULT_HOTKEY]
    return [KEY_LABELS.get(key, "?") for key in preset.keys]


def chosen_hotkey(cfg: Any) -> tuple[str, list[str]]:
    """The hotkey this person chose: its name, and the keys the page draws.

    A name this build does not know reads as the default rather than as nothing, because
    the page and the hook have to agree about what will actually happen.
    """
    from .hotkey import DEFAULT_HOTKEY, PRESETS

    name = str(getattr(cfg, "hotkey", "") or DEFAULT_HOTKEY)
    if name not in PRESETS:
        name = DEFAULT_HOTKEY
    return name, keys_of(name)


def hook_cause(why: str) -> str:
    """The Windows error from the hook's own sentence, in the form a card can carry.

    The number is the difference between a policy on this machine and a bug of ours, so it
    goes in the sentence a person reads rather than only in the state behind it.
    """
    found = re.search(r"Windows error (\d+)", why or "")
    if found:
        return f" (Windows error {found.group(1)})"
    return f" ({why})" if why else ""

# The vendors a person can have a key for, in the order the page offers them. The
# middle name is the environment variable, which is the only place this product
# keeps a key: nothing here reads, prints or writes its value.
KEY_VENDORS: tuple[tuple[str, str, str], ...] = (
    ("openrouter", "OPENROUTER_API_KEY", "OpenRouter"),
    ("groq", "GROQ_API_KEY", "Groq"),
    ("openai", "OPENAI_API_KEY", "OpenAI"),
    ("anthropic", "ANTHROPIC_API_KEY", "Anthropic"),
    ("gemini", "GEMINI_API_KEY", "Gemini"),
)

# Fresh installs offer the same 2B default as the engine. Explicit model or tier
# settings still win; the larger model is an optional upgrade, not the first pull.
LOCAL_MODEL = model_defaults.DEFAULT_SPEC
LOCAL_PULL = f"ollama pull {model_defaults.DEFAULT_MODEL}"

_THINKING_PREFIXES = ("qwen3-vl", "qwen3:", "deepseek-r1")


def is_thinking_model(spec: str) -> bool:
    """True for known reasoning/thinking model tags that can burn output tokens in thinking."""
    name = spec.split(":", 1)[-1] if spec.startswith("ollama:") else spec
    lowered = name.strip().lower()
    return any(lowered.startswith(prefix) for prefix in _THINKING_PREFIXES)


def pick_local_model_for_hardware(*, ram_gb: float, vram_gb: float = 0.0) -> tuple[str, str]:
    """Choose a local model for the measured RAM/VRAM without picking a thinking model on CPU."""
    if vram_gb < 2.0 or ram_gb <= 8.5:
        return (
            LOCAL_MODEL,
            f"non-thinking model for {ram_gb:.1f} GB RAM, no dedicated GPU",
        )
    if vram_gb >= 6.0 and ram_gb >= 16.0:
        return (
            model_defaults.UPGRADE_SPEC,
            f"GPU-capable ({vram_gb:.1f} GB VRAM, {ram_gb:.1f} GB RAM)",
        )
    return (
        LOCAL_MODEL,
        f"non-thinking default for {ram_gb:.1f} GB RAM, {vram_gb:.1f} GB VRAM",
    )


def local_model(cfg: config_module.Config) -> tuple[str, str]:
    """Offer the first-run default unless the person picked a model or tier."""
    if not (cfg.local_llm or cfg.local_tier):
        return LOCAL_MODEL, "the default for a fresh install, provisional until the ten-model benchmark picks the winner"
    try:
        from ..engine import local_llm

        found = local_llm.suggest(cfg)
        return found.spec, f"{found.tier.label}: {found.tier.because}"
    except Exception:
        return LOCAL_MODEL, "the smallest model this build knows about"


def ollama_executable(name: str = "ollama") -> str | None:
    """Ollama's usual Windows location also works with Drishti's old PATH."""
    if name != "ollama" or sys.platform != "win32":
        return shutil.which(name)
    base = os.environ.get("LOCALAPPDATA")
    if base:
        installed = Path(base) / "Programs" / "Ollama" / "ollama.exe"
        if installed.is_file():
            return str(installed)
    return shutil.which(name)


def local_state(cfg: config_module.Config, probe: Probe | None = None) -> dict[str, Any]:
    """Whether Ollama is on this machine, whether it is running, and what it has.

    Three answers a person needs told apart, because they lead to three different
    buttons: not installed (go and install it), installed but not running (start it),
    running without the model (download it).
    """
    from .. import offline

    spec, why = local_model(cfg)
    ask = probe or _probe_local
    try:
        found = ask("ollama:local", cfg)
    except Exception as exc:
        return {
            "installed": False,
            "running": False,
            "models": [],
            "spec": spec,
            "why": why,
            "error": f"{type(exc).__name__}: {exc}",
        }
    server = str(getattr(found, "server", "") or "")
    models = [str(name) for name in (getattr(found, "models", ()) or ())]
    return {
        "installed": server in ("ready", "not running"),
        "running": server == "ready",
        "offline": offline.on(cfg),
        "error": server if server.startswith("misconfigured") else "",
        "models": models,
        "spec": spec,
        "why": why,
        "has": any(name == spec.split(":", 1)[-1] or name.startswith(spec.split(":", 1)[-1] + ":") for name in models),
        # What the download costs, before the press. The page said "about a minute"
        # for a 1.9 GB model and named the 8B's size only: a number a person can weigh
        # belongs on the page before the download, not after it.
        "bytes": _model_bytes(spec),
        "gb": round(_model_bytes(spec) / 1e9, 1) if _model_bytes(spec) else 0.0,
        "upgrade": upgrade(),
    }


def _model_bytes(spec: str) -> int:
    """The download size for a model this build knows, or 0 when it does not.

    Both numbers are summed from each tag's own manifest layers in
    `engine/model_defaults`; a model the page was not told the size of reports 0 and
    the page says nothing rather than inventing a number.
    """
    sizes = {
        model_defaults.DEFAULT_SPEC: model_defaults.DEFAULT_BYTES,
        model_defaults.UPGRADE_SPEC: model_defaults.UPGRADE_BYTES,
    }
    return int(sizes.get(spec, 0))


def speech_status_lines(exe: Path | None) -> list[str]:
    """Read model availability from the bundled brain, not the thin client.

    The Windows client intentionally excludes the speech runtime and its package
    metadata. Only the brain's own `speech-model status` can read that install.
    A checkout runs the same command through its Python interpreter instead.
    """
    if exe is not None:
        argv = [str(exe), "speech-model", "status"]
    else:
        if getattr(sys, "frozen", False):
            raise OSError("no packaged brain was found")
        argv = [sys.executable, "-m", "drishti", "speech-model", "status"]
    result = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        timeout=12,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return result.stdout.splitlines()


def speech_fetch(cfg: config_module.Config) -> tuple[str, int]:
    """The model the page offers to download, and how many bytes it is.

    The Indic tier, because that is the recogniser this product ships for Telugu and
    Hindi and the one the brain prefetches at start (`session_build._prefetch`). A
    config that names one of local_speech's own models keeps that one: the person said
    which model they want. The size is summed from the same catalog the download hashes
    against, so the number on the button cannot drift from what arrives.
    """
    from ..audio import local_speech
    from ..voice import swanada

    spec = str(getattr(cfg, "stt", "") or "").strip()
    if local_speech.is_local(spec):
        return spec, sum(size for _, size, _ in local_speech.MODELS[spec].files.values())
    language = str(getattr(cfg, "stt_language", "") or "").strip().lower()[:2]
    if language not in swanada.WEIGHTS:
        language = "te"  # the language the brain prefetches when nobody named one
    return f"swanada:{language}", swanada.WEIGHTS[language].total


SPEECH_NAMES = {"te": "the Telugu model", "hi": "the Hindi model"}


def speech_size_text(spec: str) -> str:
    """The size, in the words the brain's own sentence uses. One source for both."""
    from ..audio import local_speech
    from ..voice import swanada

    if spec.startswith("swanada:"):
        return swanada.size_text(spec.split(":", 1)[1])
    return f"{sum(size for _, size, _ in local_speech.MODELS[spec].files.values()) // 1_000_000} MB"


def speech_label(spec: str) -> str:
    language = spec.split(":", 1)[1] if spec.startswith("swanada:") else ""
    return SPEECH_NAMES.get(language, spec)


def speech_state(
    cfg: config_module.Config,
    *,
    read: Callable[[Path | None], list[str]] | None = None,
    exe: Path | None = None,
) -> dict[str, str]:
    """Which speech route is set up, not an audio device or connectivity test."""
    from .. import offline
    from ..audio import local_speech, stt

    vendor, _ = config_module.split_spec(cfg.stt)
    labels = {"openai": "OpenAI", "groq": "Groq", "gemini": "Gemini", "deepseek": "DeepSeek"}
    if vendor in labels and cfg.api_key(vendor):
        if offline.on(cfg):
            return {
                "kind": "configured",
                "detail": "Voice is configured for a hosted service. Offline mode is on. You can still type.",
            }
        # No chord and no model name in this line. The chord is the hotkey card's to promise,
        # and it reads whether the chord is live before it says anything; a voice line that
        # told a person to hold three keys on a machine where Windows refused the hook was
        # the same lie in a second place. The model name is an internal name.
        return {"kind": "hosted", "detail": f"{labels[vendor]} is set up for voice. You can still type."}
    if vendor == stt.LOCAL_VENDOR:
        return {"kind": "configured", "detail": "Voice is configured to use your local Whisper server."}
    if vendor == "fake":
        return {"kind": "scripted", "detail": "Voice is set to use a script, not the microphone."}
    try:
        lines = (read or speech_status_lines)(exe)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"kind": "unread", "detail": "Could not check voice setup. You can still type."}
    ready = tuple(line.removesuffix(" ready") for line in lines if line.endswith(" ready"))
    selected, _ = stt.choose_spec(cfg, installed_models=ready)
    if selected in ready:
        return {"kind": "local", "detail": "Voice runs on this PC, so it needs no key. You can still type."}
    if not lines:
        return {"kind": "unread", "detail": "Could not check voice setup. You can still type."}
    if "needs-runtime" in lines or "unavailable" in lines:
        return {"kind": "unavailable", "detail": "This build can't run on-device speech. You can still type."}
    if vendor not in labels and not local_speech.is_local(cfg.stt) and vendor != "swanada":
        return {"kind": "configured", "detail": "Voice uses a custom setup. You can still type."}
    if offline.on(cfg):
        return {
            "kind": "needs-model",
            "detail": "Voice needs a speech model. Offline mode is on, so downloads are off. You can still type.",
        }
    model, size = speech_fetch(cfg)
    command = "drishti" if exe is None else "& '" + str(exe).replace("'", "''") + "'"
    answer: dict[str, Any] = {
        # The size is on the page before the press, not after it: a 186 MB download
        # with no number is how a first run reads as a hang.
        "kind": "needs-model",
        # The number is the brain's own: `swanada.size_text` sums the same WEIGHTS the
        # install hashes against, so the button and the brain's first line cannot drift.
        "detail": (
            f"Voice needs a speech model: {speech_label(model)}, {speech_size_text(model)}, "
            "downloaded once. You can type now, or download it here:"
        ),
        "command": f"{command} speech-model install {model}",
        "fetch": model,
        "fetch_label": speech_label(model),
        "mb": size // 1_000_000,
        "bytes": size,
    }
    return answer


def upgrade() -> dict[str, Any]:
    """The larger model, offered with its price rather than downloaded by itself.

    A person on a machine with a graphics card can have a better model than the default,
    and a person on one without would pay 6.2 GB and a minute a step for it. So it is
    named, its size is given in bytes, and nothing starts it but a press.
    """
    return {
        "spec": model_defaults.UPGRADE_SPEC,
        "model": model_defaults.UPGRADE_MODEL,
        "bytes": model_defaults.UPGRADE_BYTES,
        "gb": round(model_defaults.UPGRADE_BYTES / 1e9, 1),
        "pull": f"ollama pull {model_defaults.UPGRADE_MODEL}",
        "why": "better where a graphics card can run it, and much slower than the default where one cannot",
    }


class Puller:
    """The model download, started from the page and watched from the page.

    The page told people to open a terminal and run `ollama pull`. This runs the same
    command for them, keeps the last lines it printed, and reports the percentage the
    tool itself prints, so the page can show progress instead of a sentence telling
    someone to go and watch a terminal they were never told how to open.

    It never invents progress: `percent` is 0 until Ollama prints a percentage, and a
    pull that ends without one is reported as finished, not as 100 percent of anything.
    """

    def __init__(self, spawn: Callable[[list[str]], Any] | None = None, *, offline: bool = False) -> None:
        self._spawn = spawn or self._popen
        # Offline: the pull is a download, so it is refused before a process starts.
        # The sentence names the download and the reason, and the person can turn
        # offline off on the same page.
        self._offline = offline
        self._process: Any = None
        self._thread: threading.Thread | None = None
        self.model = ""
        self.state = "idle"  # idle | running | done | failed
        self.percent = 0
        self.error = ""
        self.lines: list[str] = []

    @staticmethod
    def _popen(argv: list[str]) -> Any:
        return subprocess.Popen(  # noqa: S603 - the argv is built here, not by a caller
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def begin(self, model: str) -> bool:
        """Start the pull. False when one is already running or nothing can start it."""
        if self.state == "running":
            return False
        if self._offline:
            from .. import offline

            self.state = "failed"
            self.error = offline.feature_refused("the model download", "the network")
            return False
        name = model.split(":", 1)[-1] if ":" in model else model
        self.model = name
        self.state = "running"
        self.percent = 0
        self.error = ""
        self.lines = []
        executable = None
        try:
            executable = ollama_executable()
            self._process = self._spawn([executable or "ollama", "pull", name])
        except (OSError, ValueError, subprocess.SubprocessError):  # missing or could not run
            self.state = "failed"
            # Name what was tried and what was found. "WinError 2" on its own is the same wall
            # as a truncated log: it says a file is missing without saying which one, and the
            # two answers - ollama is not on this PATH, or it is somewhere the installer does
            # not create - look identical from outside. resolved is the absolute path this
            # process would have run, or None when PATH has no ollama at all.
            if executable:
                where = f"Ollama could not start from {executable}. Open or repair Ollama, then try again."
            else:
                # The v0.1.9 release run failed here with nothing but a Windows error code:
                # the server was running, the app looked the command up by name, and the
                # message said "WinError 2" to a person who needed to be told to restart.
                where = (
                    "ollama is not on this program's PATH - if you have just installed it, "
                    "start Drishti again, because a program only sees the PATH it started with"
                )
            self.error = f"the download could not start: {where}"
            return False
        self._thread = threading.Thread(target=self._watch, name="drishti-pull", daemon=True)
        self._thread.start()
        return True

    def _watch(self) -> None:
        process = self._process
        out = getattr(process, "stdout", None)
        try:
            for line in out or ():
                text = str(line).strip()
                if not text:
                    continue
                self.lines = (self.lines + [text])[-40:]
                found = re.search(r"(\d{1,3})%", text)
                if found:
                    self.percent = max(self.percent, min(100, int(found.group(1))))
            code = process.wait()
        except Exception as exc:
            self.state = "failed"
            self.error = f"the download stopped ({type(exc).__name__}: {exc})"
            return
        if code == 0:
            self.state = "done"
            self.percent = 100
        else:
            self.state = "failed"
            self.error = "The download stopped. Check that Ollama is open and you’re online, then try again."
            self.lines = (self.lines + [f"ollama pull exited {code}"])[-40:]

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is not None and getattr(process, "poll", lambda: 0)() is None:
            try:
                process.kill()
            except Exception:
                pass

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "model": self.model,
            "percent": self.percent,
            "error": self.error,
            "last": self.lines[-3:],
        }


class SpeechPuller:
    """The speech model download, started from the page and watched from the page.

    The page used to hand a person a command to copy into a terminal they were never
    told how to open - a quoted path to the packaged brain, then `speech-model install
    swanada:te` - and nothing said how big it was or whether it had started. The brain
    already prints `progress 0.42`, then `ready` or `error <sentence>`; this runs it and
    keeps those lines, and it never invents a percentage the brain did not print.

    Offline is refused before a process starts, in the same sentence the terminal gets.
    """

    def __init__(
        self,
        exe: Path | None = None,
        spawn: Callable[[list[str]], Any] | None = None,
        on_ready: Callable[[], Any] | None = None,
    ) -> None:
        self._exe = exe
        # Called once when the download lands: the reading that says "needs-model" is
        # cached, and without this the row keeps saying it after the model is on disk -
        # a page that is honest about a state it has stopped checking.
        self._on_ready = on_ready
        self._spawn = spawn or self._popen
        self._process: Any = None
        self._thread: threading.Thread | None = None
        self.spec = ""
        self.state = "idle"  # idle | running | done | failed
        self.percent = 0
        self.error = ""
        self.lines: list[str] = []

    @staticmethod
    def _popen(argv: list[str]) -> Any:
        return subprocess.Popen(  # noqa: S603 - the argv is built here, not by a caller
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def argv(self, spec: str) -> list[str]:
        """What to run: the packaged brain beside this client, or this interpreter."""
        if self._exe is not None:
            return [str(self._exe), "speech-model", "install", spec]
        if getattr(sys, "frozen", False):
            raise OSError("no packaged brain was found")
        return [sys.executable, "-m", "drishti", "speech-model", "install", spec]

    def begin(self, spec: str, *, offline: bool = False) -> bool:
        """Start the download. False when one is running, or nothing can start it."""
        if self.state == "running":
            return False
        if offline:
            from .. import offline as offline_module

            self.state = "failed"
            self.error = offline_module.feature_refused("the on-device speech download", "the network")
            return False
        try:
            argv = self.argv(spec)
            self._process = self._spawn(argv)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.state = "failed"
            self.error = f"the download could not start ({type(exc).__name__}: {exc})"
            return False
        self.spec, self.state, self.percent, self.error, self.lines = spec, "running", 0, "", []
        self._thread = threading.Thread(target=self._watch, name="drishti-speech", daemon=True)
        self._thread.start()
        return True

    def _watch(self) -> None:
        process = self._process
        out = getattr(process, "stdout", None)
        try:
            for line in out or ():
                text = str(line).strip()
                if not text:
                    continue
                self.lines = (self.lines + [text])[-40:]
                if text.startswith("progress "):
                    try:
                        self.percent = max(self.percent, min(100, int(float(text.split()[1]) * 100)))
                    except (IndexError, ValueError):
                        pass
                elif text.startswith("error "):
                    # The brain's own sentence: it names what failed and what still works.
                    self.error = text[len("error ") :]
                elif text == "ready":
                    self.state, self.percent = "done", 100
            code = process.wait()
        except Exception as exc:
            self.state = "failed"
            self.error = f"the download stopped ({type(exc).__name__}: {exc})"
            return
        if self.state == "done" and self._on_ready is not None:
            try:
                self._on_ready()
            except Exception as exc:  # a stale reading must not become a crashed watcher
                print(f"speech: the model landed but the reading was not refreshed ({type(exc).__name__}: {exc})")
        if self.error:
            self.state = "failed"
        elif self.state != "done":
            self.state = "failed" if code else "done"
            if code:
                self.error = f"the download stopped (the brain exited {code}). Try again."
            else:
                self.percent = 100

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is not None and getattr(process, "poll", lambda: 0)() is None:
            try:
                process.kill()
            except Exception:
                pass

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "spec": self.spec,
            "percent": self.percent,
            "error": self.error,
            "last": self.lines[-3:],
        }


def reconnect() -> dict[str, Any]:
    """What to do when the page cannot reach Drishti, in this build's own terms.

    A packaged install has a Start entry because the installer makes one. A checkout
    does not, and telling a person who installed from source to open Drishti from Start
    sends them to a menu item that does not exist on their machine - the same frozen-only
    assumption as an `.exe` path or a `winget` line. The instruction is chosen by the
    same test the client uses to decide whether it is installed
    (`client.__main__._is_installed`: `sys.frozen`), and a source install is given the
    command that starts it, which is what `run.bat` does.

    This is the one place the sentence is written. The page renders it in the first
    card and in the first-task area, so the two cannot disagree about the same fact.
    """
    if bool(getattr(sys, "frozen", False)):
        return {
            "installed": True,
            "sentence": "Drishti is not answering on this PC. Open Drishti from Start, then press Retry.",
            "command": "",
            "restart": "Choose Quit Drishti at the top, then open Drishti from Start.",
        }
    return {
        "installed": False,
        "sentence": "Drishti is not answering on this PC. Start it where you installed it, then press Retry:",
        "command": "run.bat",
        "restart": "Choose Quit Drishti at the top, then start it again with run.bat.",
    }


KEY_ENV = "OPENROUTER_API_KEY"


def save_key(value: str, *, setter: Callable[[str, str], None] | None = None, env: str = KEY_ENV) -> str:
    """Put a key where the product already reads it: this user's environment.

    The page told people to run `setx OPENROUTER_API_KEY ...` in a terminal. This writes
    the same value to the same place - HKCU\\Environment, which is the key `setx` writes -
    and broadcasts the change, so no terminal is needed and nothing new has to be trusted
    with a secret: the client reads the key from the environment either way.

    A value that does not look like a key is refused with a sentence rather than saved:
    a pasted sentence with spaces in it would become an environment variable no vendor
    ever answers.
    """
    text = value.strip()
    if not text:
        raise ValueError("there is no key in that box")
    if len(text) > 400 or any(ch.isspace() for ch in text):
        raise ValueError("that does not look like a key: it has spaces in it")
    if setter is not None:
        setter(env, text)
        return env
    import winreg

    # Typed as Any: winreg exists only on Windows, and the stub a Linux type check sees
    # has none of these names.
    registry: Any = winreg
    with registry.OpenKey(registry.HKEY_CURRENT_USER, "Environment", 0, registry.KEY_SET_VALUE) as key:
        registry.SetValueEx(key, env, 0, registry.REG_SZ, text)
    _broadcast_environment()
    return env


def _broadcast_environment() -> None:
    """Tell running programs the environment changed. Best effort, never fatal."""
    try:
        import ctypes

        ctypes.windll.user32.SendMessageTimeoutW(  # type: ignore[attr-defined]
            0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, None
        )
    except Exception:
        pass


Probe = Callable[[str, Any], Any]
StartBridge = Callable[..., Any]
OpenBrowser = Callable[[str], bool]

MAX_BODY = 8 << 10

# The characters a pill asset's name may be made of: lowercase letters, digits and the
# hyphen. A set rather than a pattern, because the pattern was a regular expression on a
# value that comes out of a URL and CodeQL's py/polynomial-redos flagged it (#203); the
# set has no quantifier to backtrack over at all.
_ASSET_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")


def asset_name_ok(name: str) -> bool:
    """Whether a pill asset's name is one this server will serve.

    A plain name and one of two kinds, decided by reading the name rather than by
    matching it: the pattern this replaces was a regular expression over a value that
    comes out of a URL, which is what CodeQL's py/polynomial-redos flagged (#203).
    """
    stem, dot, kind = name.rpartition(".")
    return bool(dot) and kind in ("png", "jpg") and bool(stem) and set(stem) <= _ASSET_CHARS


def _drain_body(rfile: Any, headers: Any) -> None:
    """Read a body that this reply will not use, so the close is not a reset.

    A request refused at the gate - a wrong token, another host - never reaches `_body`,
    so its bytes stay in the socket, and closing a socket with unread input makes Windows
    send a reset that discards the reply the client was waiting for. Measured on main at
    `062e3c6b`, windows-shard 3: `test_a_wrong_token_gets_nothing` saw
    `ConnectionAbortedError: [WinError 10053]` where the endpoint had answered 404.
    """
    try:
        length = int(headers.get("Content-Length") or 0)
    except (TypeError, ValueError):
        return
    if 0 < length <= MAX_BODY:
        try:
            rfile.read(length)
        except OSError:
            return


def _read_body(rfile: Any, length: int, ctype: str) -> dict[str, Any]:
    """The request's JSON body, after reading the body whatever its type is.

    The read comes first and always. A body left in the socket is read as the next
    request line by this handler, and closing a socket with unread input makes Windows
    send a reset that can discard the reply the client is waiting for. Measured on main
    at `31da98f8`, windows-shard 3: `test_a_body_that_is_not_json_is_ignored_rather_than_guessed`
    saw `ConnectionAbortedError: [WinError 10053]` where the endpoint had answered 400.
    """
    raw = rfile.read(length)
    if ctype != "application/json":
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


# --------------------------------------------------------------- what is here


DEMO_LABEL = "no key, no network, nothing is clicked: it follows a fixed script so you can see it work"


@dataclass(frozen=True)
class Model:
    """The answer to "can this thing think", with the sentence that says why."""

    kind: str  # "key" | "local" | "none"
    label: str
    detail: str
    source: str = ""
    # A local spec the page can save for the person, when one is running and this
    # build is not set to use it yet.
    offer: str = ""

    @property
    def ready(self) -> bool:
        # The demo is ready on purpose: it is what makes the first minute show the
        # pipeline instead of a page saying nothing can run yet.
        return self.kind in ("key", "local", "demo")

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "ready": self.ready,
            "label": self.label,
            "detail": self.detail,
            "source": self.source,
            "offer": self.offer,
        }


# The page before its readings are in. Each one is the shape the measured answer has,
# with the word that says it is still being taken: the page draws from these keys, and a
# key that is missing is a page that throws instead of a page that fills in on its next
# poll. `SetupServer.snapshot` is the only reader of them.
MODEL_MEASURING = Model(
    "measuring",
    "checking this machine",
    "Looking for a model on this PC. Practice needs none.",
)
MACHINE_MEASURING: dict[str, Any] = {"ready": False, "missing": [], "count": 0, "measuring": True}
LOCAL_MEASURING: dict[str, Any] = {
    "installed": False,
    "running": False,
    "offline": False,
    "error": "",
    "models": [],
    "spec": "",
    "why": "",
    "has": False,
    "bytes": 0,
    "gb": 0.0,
    "upgrade": None,
    "measuring": True,
}
SPEECH_MEASURING: dict[str, Any] = {
    "kind": "measuring",
    "detail": "Checking how voice is set up. You can type now.",
    "measuring": True,
}
READY_MEASURING: dict[str, Any] = {
    "memory_gb": 0,
    "memory_free_gb": 0,
    "disk_free_gb": 0,
    "model_gb": 0,
    "fits": False,
    "why": "Reading this machine's numbers. The model still downloads; the size is on the model screen.",
    "errors": [],
    "measuring": True,
}


def _probe_local(spec: str, cfg: Any) -> Any:
    from ..engine import local_llm

    return local_llm.probe(spec, cfg, which=ollama_executable)


def local_server(
    cfg: config_module.Config, probe: Probe | None = None
) -> tuple[tuple[str, tuple[str, ...]] | None, str, bool]:
    """A selectable model, any failed checks, and whether Ollama answered.

    Existing Ollama tags are read without starting a server or downloading weights.
    An automatically offered model must be one the engine knows can see the screen.
    """
    from ..engine.provider.base import model_sees

    ask = probe or _probe_local
    failures: list[str] = []
    ollama_answered = False
    for vendor in ("ollama", "llamacpp"):
        try:
            found = ask(f"{vendor}:local", cfg)
        except Exception as exc:  # a misconfigured base url is a no, not a crash on a first run
            failures.append(f"{vendor}: {type(exc).__name__}: {exc}")
            continue
        models = tuple(str(model) for model in (getattr(found, "models", ()) or ()))
        if vendor == "ollama":
            ollama_answered = getattr(found, "server", "") == "ready"
            models = tuple(
                sorted(
                    (model for model in models if model_sees(model)),
                    key=lambda model: model != model_defaults.DEFAULT_MODEL,
                )
            )
        if models:
            return (vendor, models), "", ollama_answered
    return None, "; ".join(failures), ollama_answered


def detect(cfg: config_module.Config | None = None, *, probe: Probe | None = None) -> Model:
    """Read planner readiness without changing config, starting a server, or pulling a model."""
    from ..engine import local_llm

    cfg = cfg or config_module.load_config()
    if getattr(cfg, "demo", False):
        # The demo a person chose on this page: a scripted model, no key, no network.
        # Ready, and labelled so nobody mistakes it for the product thinking.
        return Model("demo", "demo: a scripted model", DEMO_LABEL, "demo = true")

    # The setup page must follow the same choice as the planner, including a ready
    # vision model it can use without a key. Reuse each server's model list if we
    # later need to show the manual setup offer; one readiness check, one read per backend.
    looked: dict[str, local_llm.LocalState | Exception] = {}

    def read(spec: str, config: config_module.Config) -> local_llm.LocalState:
        vendor, _ = config_module.split_spec(spec)
        if vendor not in looked:
            try:
                seen = (probe or _probe_local)(spec, config)
                looked[vendor] = local_llm.LocalState(seen.server, tuple(seen.models))
            except Exception as exc:
                looked[vendor] = exc
        state = looked[vendor]
        if isinstance(state, Exception):
            raise state
        return state

    try:
        choice = local_llm.choose(cfg, probe_local=read)
    except Exception:
        choice = None  # local_server below supplies the failed read's detail
    if choice and choice.local:
        vendor, model = config_module.split_spec(choice.spec)
        detail = (
            f"{vendor} on this machine answered with it; Drishti will use it without a key or restart"
            if choice.reason == "no_key"
            else f"{vendor} on this machine answered with it"
        )
        return Model("local", f"your local model: {model}", detail, choice.spec)
    for vendor, env, label in KEY_VENDORS:
        if cfg.api_key(vendor):
            source = cfg.api_key_source(vendor) or env
            return Model("key", f"{label} key set", f"a key is set in {source}", source)
    # Still offer a deliberate config change when the shared chooser did not
    # select a local model, for example when automatic fallback was disabled.
    running, failure, ollama_answered = local_server(cfg, read)
    if running is not None:
        vendor, models = running
        return Model(
            "none",
            f"{vendor} is running: {models[0]}",
            "it is on this machine, but Drishti is not set to use it yet. Use this model, then reopen Drishti.",
            "",
            f"{vendor}:{models[0]}",
        )
    if ollama_answered:
        from .. import offline

        detail = (
            "Ollama is open, but has no vision model Drishti can use. Practice works without one."
            if offline.on(cfg)
            else "Ollama is open, but has no vision model Drishti can use. Choose Download below to add one. Practice works without it."
        )
    else:
        detail = "no key in the environment, and no local server answered"
    if failure:
        detail += f" (the local check could not run: {failure})"
    return Model("none", "no model yet", detail)


# ------------------------------------------------------- saving a local choice


def _save_line(line: str, key: str, expected: Any, path: Path | None = None) -> Path:
    """One top-level `key = value` line, written and read back."""
    target = Path(path) if path is not None else config_module.config_dir() / "config.toml"
    try:
        current = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        current = ""
    except OSError as exc:
        raise ValueError(f"{target} cannot be read ({exc})") from exc
    if current.strip():
        try:
            tomllib.loads(current)
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"{target} is not valid TOML, so it was left alone ({exc})") from exc
    lines = current.splitlines()
    replaced = False
    for index, existing in enumerate(lines):
        stripped = existing.strip()
        if stripped.startswith("[") or stripped.startswith("#"):
            continue
        if stripped.split("=", 1)[0].strip() == key:
            lines[index] = line
            replaced = True
            break
    if not replaced:
        lines.insert(0, line)
    body = "\n".join(lines).rstrip("\n") + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".new")
    temporary.write_text(body, encoding="utf-8")
    os.replace(temporary, target)
    saved = tomllib.loads(target.read_text(encoding="utf-8"))
    if saved.get(key) != expected:
        raise ValueError(f"{target} did not keep the {key} line")
    return target


def save_local_model(spec: str, path: Path | None = None) -> Path:
    """Put `local_llm = "<spec>"` in the person's config file, and nothing else.

    The line goes above the first table header, because a bare key after a `[...]`
    header belongs to that table and would silently set the wrong thing. An
    existing top-level `local_llm` is replaced instead of duplicated, and the file
    is read back after the write: a config that does not parse, or that does not
    carry the value, is an error rather than a saved line nobody will notice.
    """
    target = Path(path) if path is not None else config_module.config_dir() / "config.toml"
    try:
        current = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        current = ""
    except OSError as exc:
        raise ValueError(f"{target} cannot be read ({exc})") from exc
    if current.strip():
        try:
            tomllib.loads(current)
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"{target} is not valid TOML, so it was left alone ({exc})") from exc

    line = f'local_llm = "{spec}"'
    lines = current.splitlines()
    replaced = False
    for index, existing in enumerate(lines):
        stripped = existing.strip()
        if stripped.startswith("[") or stripped.startswith("#"):
            continue
        if stripped.split("=", 1)[0].strip() == "local_llm":
            lines[index] = line
            replaced = True
            break
    if not replaced:
        lines.insert(0, line)
    body = "\n".join(lines).rstrip("\n") + "\n"

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".new")
    temporary.write_text(body, encoding="utf-8")
    os.replace(temporary, target)
    saved = tomllib.loads(target.read_text(encoding="utf-8"))
    if saved.get("local_llm") != spec:
        raise ValueError(f"{target} did not keep the model line")
    return target


def save_hotkey(name: str, path: Path | None = None) -> Path:
    """Put `hotkey = "<name>"` in the person's config, and nothing else.

    A name this build does not have is refused here rather than written. The hotkey falls
    back to the default for a name it does not know, so a typo would save cleanly and then
    silently do nothing - which is the one outcome a settings screen must not produce.
    """
    from .hotkey import PRESETS

    if name not in PRESETS:
        known = ", ".join(sorted(PRESETS))
        raise ValueError(f"{name!r} is not a hotkey this build has; it has {known}")
    return _save_line(f'hotkey = "{name}"', "hotkey", name, path)


def save_demo(path: Path | None = None, *, enabled: bool = True) -> Path:
    """Put `demo = true` in the person's config, and nothing else.

    The same rules as `save_local_model`: the line goes above the first table header, an
    existing one is replaced rather than duplicated, and the file is read back so a saved
    line nobody can parse is an error instead of a silent no.
    """
    return _save_line(f"demo = {str(enabled).lower()}", "demo", enabled, path)


# ----------------------------------------------------------------- the phone


class Phones:
    """The pairing the page offers, started by a press and never at launch.

    The bridge is the phone feature the product already has: a page on the local
    network, six digits on the phone, and a consent page on this PC that is the
    only thing able to answer them. Nothing new is invented here; this only holds
    the server it returns so the page can say whether it is up and who is in.
    """

    def __init__(self, brain_port: int, start_bridge: StartBridge | None = None) -> None:
        self.brain_port = brain_port
        self._start = start_bridge
        self._server: Any = None
        self._pairing: Any = None
        self.error = ""
        self._lock = threading.Lock()

    def begin(self) -> None:
        with self._lock:
            if self._server is not None:
                return
            try:
                if self._start is None:
                    from ..phone import bridge

                    server, pairing = bridge.start(brain_port=self.brain_port, host="0.0.0.0", port=8787)
                    lan = bridge.lan_address()
                else:
                    server, pairing = self._start(brain_port=self.brain_port)
                    lan = "127.0.0.1"
            except Exception as exc:  # a busy port is a sentence, not a first run that dies
                self.error = f"the phone server did not start ({type(exc).__name__}: {exc})"
                return
            self._server = server
            self._pairing = pairing
            self._lan = lan

    @property
    def started(self) -> bool:
        return self._server is not None

    def state(self) -> dict[str, Any]:
        paired = bool(getattr(self._pairing, "paired", False))
        return {
            "started": self.started,
            "url": f"http://{getattr(self, '_lan', '127.0.0.1')}:8787" if self.started else "",
            "consent": "http://127.0.0.1:8787/consent" if self.started else "",
            "paired": paired,
            "label": str(getattr(self._pairing, "admitted", "") or ""),
            "error": self.error,
        }

    def stop(self) -> None:
        server = self._server
        self._server = None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:  # stopping is best effort; the process is going anyway
                pass


# ----------------------------------------------------------------- the page


# ----------------------------------------------------------------- the steps

# The two things a first run has to get to. Not a checklist a person ticks: each one
# is answered by a reading of this machine or of the run itself, and the page has no
# way to mark either one done by a press.
MODEL_STEP = "model"
TASK_STEP = "first-task"


@dataclass(frozen=True)
class Step:
    """One thing the first run has to get to, and the reading that says it did."""

    key: str
    title: str
    done: bool
    evidence: str

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "title": self.title, "done": self.done, "evidence": self.evidence}


def worked(task: dict[str, Any], mode: str) -> tuple[bool, str]:
    """Whether the session's own record holds a request that worked, and what it says.

    `done` is a request the run finished. `planned` is what a dry run ends as: it read
    the screen and formed a plan and was never allowed to act, so it proves the pipeline
    and not the click, and the page says which of the two it got. A dry run that could
    never finish this step would leave the page coming back for a reason the person
    cannot fix from the page, so in dry-run mode a finished plan counts - with the word
    "planned" in the evidence rather than the word "did".
    """
    states = ("done", "planned") if mode == "dry-run" else ("done",)
    for entry in reversed(list(task.get("tasks") or [])):
        state = str(entry.get("state") or "")
        if state not in states:
            continue
        title = str(entry.get("title") or "").strip()
        verb = "planned" if state == "planned" else "did"
        return True, f'{verb} "{title}"' if title else verb
    return False, ""


LINK_DROPPED = (
    "Drishti lost its connection to the brain, so nothing you type here can run. "
    "Close this page and start Drishti again. It does not reconnect by itself."
)

# A chord Windows refused is not a smaller failure than a lost brain: the person can see the
# eye and has no way in. The client knows it failed and knows why, so the page says it.
#
# It does not offer another chord, and that is the correction. Both presets - the chord and
# the double tap - are read by the one low-level keyboard hook in `hotkey.py`; a hook Windows
# refused is a hook for both, so "pick another chord below" was an offer that could not work.
# The way in that does work is the eye, and the sentence names it and nothing else.
HOTKEY_DEAD = (
    "No key calls Drishti on this machine. The {keys} chord and the double-tap are both read "
    "by one keyboard hook, Windows refused it{cause}, and Windows' own hotkey could not be "
    "registered either. Click the eye to open Drishti. If a security tool on this PC blocks "
    "keyboard hooks, that is why, and restarting Drishti will not change it."
)

# The hook was refused and the chord was registered with Windows itself, so the chord works
# and the double tap cannot. The card has to draw the keys that work rather than the ones the
# person chose, or it is telling them to press something that does nothing.
HOTKEY_TAP_NEEDS_HOOK = (
    "The double-tap needs a keyboard hook that Windows refused{cause}, so on this machine "
    "{keys} is what calls Drishti: hold those keys to talk. Click the eye to open Drishti "
    "instead if you would rather not use the keys."
)


def link_state(task: dict[str, Any]) -> dict[str, Any]:
    """Whether the client still has the brain, as the page reads it.

    The brain already has a sentence for the case it knows about ("I have not looked at
    the screen: there is no window to ask you in"), and it sends it over the socket the
    person has just lost - so it never arrives. What the page can see is the client's own
    record of how the session ended, which is what this reads.

    Measured on 20 December 2026: with the connection gone the page kept saying "The task
    session is still starting." and `consent: {"needed": false}` while nothing was
    waiting on anything, so the one sentence a person saw named a cause that had expired.

    The client does not reconnect. A new socket is a new session to the brain, and
    nothing here tries to be one; what the page owes the person is that fact, plainly,
    rather than a spinner that never resolves.
    """
    closed = str(task.get("closed") or "")
    if closed.startswith("closed:") or closed.startswith("the brain closed"):
        return {"connected": False, "why": LINK_DROPPED}
    return {"connected": True, "why": ""}


def steps(model: Model, task: dict[str, Any], mode: str) -> list[Step]:
    """The first run's steps, each answered by a reading rather than a press.

    The second one is the signal that matters, and opensky uses the same one: its main
    process calls `setup.ended(kind)` from `end()`, the one place a request says how it
    went ("the practice in setup moves on when a request has worked"), so its setup
    advances on a request that worked and never on a button. Ours advanced on the
    checklist: a person could click through without knowing whether anything worked, and
    a person whose first request had worked was still told to keep setting up.
    """
    found, evidence = worked(task, mode)
    return [
        Step(
            MODEL_STEP,
            "A model to think with",
            model.ready,
            model.label if model.ready else model.detail,
        ),
        Step(
            TASK_STEP,
            "One request that worked",
            found,
            evidence
            or ("" if link_state(task)["connected"] else LINK_DROPPED)
            or {
                "unread": "Drishti couldn't read the task result. Check the app you asked it to use.",
                "starting": "The task session is still starting.",
                "not_connected": (
                    "Drishti lost the connection to this session, so no request finished. "
                    + reconnect()["restart"]
                ),
            }.get(str(task.get("status", "")), "No request has finished yet."),
        ),
    ]


def task_state(report: Any) -> dict[str, Any]:
    """What the session has actually done, for the page's last card."""
    if report is None:
        return {"status": "starting", "tasks": [], "said": [], "errors": [], "closed": ""}
    if not all(isinstance(getattr(report, field, None), list) for field in ("tasks", "said", "errors")):
        return {"status": "unread", "tasks": [], "said": [], "errors": [],
                "closed": str(getattr(report, "closed", "") or "")}
    tasks = []
    for task in report.tasks:
        if not isinstance(task, dict):
            continue
        tasks.append(
            {
                "task_id": task.get("task_id"),
                "title": str(task.get("title", "")),
                "state": str(task.get("state", "")),
            }
        )
    said = [str(line) for line in (getattr(report, "said", []) or [])]
    errors = [str(error.get("message") or "") for error in report.errors if isinstance(error, dict)]
    # Why the live session stopped, when it stopped for a reason other than finishing.
    # A session whose connection is gone cannot start a request and cannot carry one out,
    # and the page told the person "The task session is still starting" - a spinner for a
    # process that had already ended. "done" is the one close that is not a loss: the run
    # ended after its last request finished, which is what finishing looks like.
    closed = str(getattr(report, "closed", "") or "")
    lost = closed if closed and not closed.startswith("done") else ""
    return {
        "status": "available" if tasks or not lost else "not_connected",
        "tasks": tasks[-8:],
        "said": said[-4:],
        "errors": [e for e in errors if e][-2:],
        "closed": lost,
    }


def marker() -> Path:
    return firstrun.state_dir() / "setup-seen"


def seen() -> bool:
    return marker().exists()


def mark_seen() -> None:
    try:
        path = marker()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("seen\n", encoding="utf-8")
    except OSError:
        pass


class _ThreadedServer(ThreadingHTTPServer):
    """A server that answers from a fixed pool, so a stop can wait for the work.

    Two shapes were wrong before this one. With the standard library's handler threads
    (`daemon_threads = True`) nothing tracked or joined the thread answering a request,
    so a server could be closed and dropped while a handler was still reading from its
    socket: on the Windows runner that surfaced as the interpreter aborting inside a
    garbage collection on the server's own thread, `Windows fatal exception: code
    0x80000003`, with a test's request still waiting for its answer. Tracking those
    threads and joining them fixed that, but it left a thread being created for every
    request - `ThreadingMixIn.process_request` builds a `threading.Thread`, and
    `Thread.__init__` registers itself in `threading._dangling` - and the next abort on
    the Windows runner came from exactly there: a collection faulting under
    `_weakrefset.add` in `Thread.__init__`, on the request path.

    So the threads are made once, when the server starts, and a request is handed to
    whichever one is free. A request that arrives while they are all busy waits in the
    queue rather than being refused: it has already been accepted, and refusing it would
    be a page that breaks under its own second click. `drain` waits for the queued and
    running requests and then lets the pool go, so no thread outlives a stop and nothing
    is dropped under a live request.
    """

    # Four. The page fetches its assets and polls `api/state` while a POST may be
    # running `detect()` or a save, which take seconds, and a browser opens several
    # connections to one host at once. One thread would put the poll behind a check, so
    # the page would look dead exactly while it is working. Four covers the page's own
    # parallel fetches and a check together, and because a request waits rather than
    # being refused this is not a capacity limit - it is how many can be answered at the
    # same moment.
    POOL_SIZE = 4

    block_on_close = False  # the join happens in `drain`, with a deadline

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._work: queue.Queue[tuple[Any, Any] | None] = queue.Queue()
        self._handlers: list[threading.Thread] = []
        self._busy = 0
        self._lock = threading.Lock()
        for index in range(self.POOL_SIZE):
            thread = threading.Thread(
                target=self._answer_requests,
                name=f"drishti-setup-handler-{index}",
                daemon=True,
            )
            self._handlers.append(thread)
            thread.start()

    def process_request(self, request: Any, client_address: Any) -> None:
        """Hand the request to a free handler. A full pool makes it wait, never refuse."""
        self._work.put((request, client_address))

    def _answer_requests(self) -> None:
        while True:
            item = self._work.get()
            if item is None:
                return
            request, client_address = item
            with self._lock:
                self._busy += 1
            try:
                self.process_request_thread(request, client_address)
            finally:
                with self._lock:
                    self._busy -= 1

    def drain(self, timeout_s: float) -> None:
        """Wait for the queued and running requests, then let the handler threads go.

        Called after `shutdown()` has stopped the accept loop and `server_close()` has
        closed the listening socket, so nothing can be queued behind this. A request
        that never finishes is reported rather than waited on for ever.
        """
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            with self._lock:
                busy = self._busy
            if busy == 0 and self._work.empty():
                break
            time.sleep(0.01)
        with self._lock:
            busy = self._busy
        left = busy + self._work.qsize()
        if left:
            print(f"[setup] {left} request(s) still running after {timeout_s:.1f}s", flush=True)
        for _ in self._handlers:
            self._work.put(None)
        for thread in self._handlers:
            thread.join(max(0.0, deadline - time.monotonic()))


def _controls(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The page's control table, as much of it as is shaped like one.

    A malformed table is dropped rather than repaired: a control with no box is not a
    control, and inventing one would give the resolver a name to press that the page
    never drew.
    """
    raw = body.get("controls")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _rect(body: dict[str, Any]) -> dict[str, Any] | None:
    raw = body.get("canvas")
    return raw if isinstance(raw, dict) else None


# How long `stop` waits for the readings thread: the longest reading runs a subprocess with a
# twelve-second bound, and a stop that gave up before it would leave the thread behind.
MEASURE_JOIN_S = 15.0


class SetupServer:
    """The page, its JSON, and the loopback door it is served behind."""

    def __init__(
        self,
        *,
        cfg: config_module.Config | None = None,
        probe: Probe | None = None,
        phones: Phones | None = None,
        say: Callable[[str], tuple[bool, str]] | None = None,
        task: Callable[[], dict[str, Any]] | None = None,
        token: str | None = None,
        port: int = 0,
        host: str = "127.0.0.1",
        mode: str = "background",
        practice: Any = None,
        pieces: Callable[[], list[Any]] | None = None,
        consent: Callable[[], dict[str, Any]] | None = None,
        answer_consent: Callable[[bool, str], Any] | None = None,
        quit_client: Callable[[], bool] | None = None,
        task_action: Callable[[str, int], tuple[bool, str]] | None = None,
        speech_exe: Path | None = None,
        hotkey_live: Callable[[], dict[str, Any]] | None = None,
        brain: Callable[[], dict[str, Any]] | None = None,
        retry_brain: Callable[[], bool] | None = None,
    ) -> None:
        self.cfg = cfg
        # The practice canvas, when this launch offers one. It is a reading like the
        # model line: the page shows what the canvas recorded, and the canvas is what
        # decides a lesson is learned. None means this server has no practice page, and
        # the route says so rather than serving a page with nothing behind it.
        self.practice = practice
        # What this launch runs as. The page says it out loud, because "drive" is
        # the difference between a first run that can act on the screen in front of
        # the person and one that waits for an app name they cannot give it.
        self.mode = mode
        self.probe = probe
        self.phones = phones
        self._say = say
        self._quit_client = quit_client
        # What the task list's own buttons do. None means this launch has no session to
        # act on, and the route says so instead of a press that changes nothing.
        self._task_action = task_action
        self._speech_exe = speech_exe
        # Whether the chord this page tells the person to press is actually installed. None
        # means this launch has no hook to ask (an unattended run), and the page says nothing
        # rather than claiming a chord that was never tried.
        self._hotkey_live = hotkey_live
        # Whether the brain this client ships is running, and the press that asks for
        # another attempt. None means this launch has no brain of its own to report on (a
        # client pointed at somebody else's), and the page says nothing rather than
        # claiming a brain it never tried to start.
        self._brain = brain
        self._retry_brain = retry_brain
        self._speech: dict[str, str] | None = None
        self._speech_lock = threading.Lock()
        # The readings are taken once, in the background, when the server starts: a
        # request from the page must not wait for them (see `snapshot`). The lock keeps
        # two callers from starting the same child process twice, and the event is what
        # `snapshot` reads to know whether there is anything to serve yet.
        self._measure_lock = threading.Lock()
        self._measured = threading.Event()
        self._measuring = False
        # The measurement is a thread this server owns, so `stop` has to end it: a thread
        # that outlives the stop is a thread reading through objects the caller is about to
        # let go, which is the fault the handler pool was joined for in the first place.
        self._measure_stop = threading.Event()
        self._measure_thread: threading.Thread | None = None
        self._left_behind: list[str] = []
        self.native_panel_loaded = threading.Event()
        self._task = task or (lambda: {"tasks": [], "said": [], "errors": []})
        # The readiness report, injected so a test does not read the machine it runs on.
        self._pieces = pieces
        # The brain's question about looking at the screen, read for the page and
        # answered from it. Both are the client's, so the page never talks to a brain
        # and the answer travels the one path a client already uses.
        self._consent = consent or (lambda: {"needed": False, "lines": [], "consent_id": ""})
        self._answer_consent = answer_consent
        self._found: list[Any] | None = None
        self.token = token or secrets.token_urlsafe(16)
        self.host = host
        self.port = port
        self._httpd: _ThreadedServer | None = None
        self._thread: threading.Thread | None = None
        self._model: Model | None = None
        self.done = False
        # The page was closed. Not the same as the first run being finished: a page that
        # was closed without a request that worked comes back next launch.
        self.closed = False
        # The model download, when the page starts one. Its own object so a test can
        # watch it without a process anywhere. Offline is read from the config this
        # launch was given, so the download refuses before a process starts.
        from .. import offline as offline_module

        self.puller = Puller(offline=offline_module.on(cfg or config_module.load_config()))
        # The speech model, on the same terms: a process this panel starts, watched from
        # the page, and refused before it starts when the machine is offline.
        self.speech_puller = SpeechPuller(
            exe=speech_exe,
            # Read again, once, when the model lands: the row must say the model is
            # present without anyone pressing Check again.
            on_ready=lambda: self.speech(again=True),
        )
        self._local: dict[str, Any] | None = None
        # The two numbers the Ready screen shows. They are readings of the machine like
        # the four above, so they are taken off the request path and answered from here.
        self._memory: dict[str, Any] | None = None
        self._disk: dict[str, Any] | None = None

    # -- the reading the page shows
    def model(self, *, again: bool = False) -> Model:
        if self._model is None or again:
            try:
                self._model = detect(self.cfg, probe=self.probe)
            except Exception as exc:  # a broken config is a sentence on the page
                self._model = Model("none", "the model check failed", f"{type(exc).__name__}: {exc}")
        return self._model

    def machine(self, *, again: bool = False) -> dict[str, Any]:
        """What this machine can do, from the readiness report.

        The page shows this next to the steps rather than as one of them: a missing
        microphone library is why a request would fail, not a hoop to click through, and
        a person who does not want voice should still be able to finish the first run.
        """
        if self._found is None or again:
            try:
                self._found = list(self._pieces() if self._pieces is not None else readiness.pieces())
            except Exception as exc:  # a check that cannot run is not a machine that is ready
                return {"ready": False, "missing": [f"the readiness check could not run ({exc})"], "count": 0}
        return self._machine_dict()

    def _machine_dict(self) -> dict[str, Any]:
        """The readiness report as the page reads it, from the list already taken."""
        found = self._found or []
        missing = [piece.line() for piece in found if not piece.ok]
        return {"ready": not missing, "missing": missing[:4], "count": len(found)}

    def _machine_reading(self) -> dict[str, Any] | None:
        """The machine reading if it has been taken, without taking it."""
        return None if self._found is None else self._machine_dict()

    def local(self, *, again: bool = False) -> dict[str, Any]:
        """Whether Ollama is here, running, and holding the model this machine can run."""
        if self._local is None or again:
            self._local = local_state(self.cfg or config_module.load_config(), probe=self.probe)
        return self._local

    def speech(self, *, again: bool = False) -> dict[str, str]:
        # Cache through the ordinary state poll; only an explicit Check again refreshes it.
        with self._speech_lock:
            if self._speech is None or again:
                self._speech = speech_state(self.cfg or config_module.load_config(), exe=self._speech_exe)
            return self._speech

    # ------------------------------------------------------------- what it needs
    def memory(self) -> dict[str, Any]:
        """How much memory this machine has, total and free, in bytes.

        The Ready screen compares it with the model it is about to download. A row that
        says "ready" without a number is decoration: the person is deciding whether to
        spend 1.9 GB of their disk and their afternoon, and the numbers are the decision.
        """
        self._memory = self._memory_reading()
        return self._memory

    def _memory_reading(self) -> dict[str, Any]:
        try:
            if sys.platform == "win32":
                import ctypes

                class _Status(ctypes.Structure):
                    _fields_ = [
                        ("length", ctypes.c_ulong),
                        ("load", ctypes.c_ulong),
                        ("total", ctypes.c_ulonglong),
                        ("free", ctypes.c_ulonglong),
                        ("total_page", ctypes.c_ulonglong),
                        ("free_page", ctypes.c_ulonglong),
                        ("total_virtual", ctypes.c_ulonglong),
                        ("free_virtual", ctypes.c_ulonglong),
                        ("extended", ctypes.c_ulonglong),
                    ]

                status = _Status()
                status.length = ctypes.sizeof(_Status)
                if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                    raise OSError("GlobalMemoryStatusEx said no")
                return {"total": int(status.total), "free": int(status.free), "why": ""}
            page = int(os.sysconf("SC_PAGE_SIZE"))
            return {
                "total": page * int(os.sysconf("SC_PHYS_PAGES")),
                "free": page * int(os.sysconf("SC_AVPHYS_PAGES")),
                "why": "",
            }
        except Exception as exc:  # noqa: BLE001 - a reading that fails is not a machine with no memory
            return {"total": 0, "free": 0, "why": f"the memory reading failed ({exc})"}

    def free_disk(self) -> dict[str, Any]:
        """How much space is left where the models are kept, in bytes."""
        self._disk = self._disk_reading()
        return self._disk

    def _disk_reading(self) -> dict[str, Any]:
        try:
            target = Path.home()
            usage = shutil.disk_usage(str(target))
            return {"total": int(usage.total), "free": int(usage.free), "where": str(target), "why": ""}
        except Exception as exc:  # noqa: BLE001
            return {"total": 0, "free": 0, "where": "", "why": f"the disk reading failed ({exc})"}

    def ready_numbers(self, *, measured: bool = True) -> dict[str, Any]:
        """The three numbers the Ready screen puts next to each other, and the verdict.

        Memory, free disk and the size of the model this machine would run. The verdict
        is about the download, not about the machine being good: a person with a small
        disk can still use a key, and the sentence says which.

        `measured` is the page's own flag, for the reason `snapshot` and `for_press` give:
        a request from the page may not take a reading, and memory and disk are readings
        like the other four. False answers from what has already been taken and says so
        with `READY_MEASURING` until the background measurement fills it in. It reads the
        caches, never the methods: calling `local()` here is what put a real reading on
        the poll's `local` row and took the "measuring" key off it.
        """
        if measured:
            memory: dict[str, Any] | None = self.memory()
            disk: dict[str, Any] | None = self.free_disk()
            local: dict[str, Any] | None = self.local()
        else:
            memory, disk, local = self._memory, self._disk, self._local
        if memory is None or disk is None or local is None:
            return dict(READY_MEASURING)
        gb = 1024 ** 3
        want = int(local.get("bytes") or 0)
        if not want:
            spec = str(local.get("spec") or LOCAL_MODEL)
            want = int(model_defaults.bytes_for(spec) or 0) if hasattr(model_defaults, "bytes_for") else 0
        fits = bool(want) and disk["free"] >= want + gb  # the model, and a gigabyte to run it in
        if not want:
            why = "This machine has no local model chosen yet, so there is nothing to download."
        elif fits:
            why = f"The model is {want / gb:.1f} GB and there is {disk['free'] / gb:.1f} GB free. It fits."
        else:
            why = (
                f"The model is {want / gb:.1f} GB and there is {disk['free'] / gb:.1f} GB free, "
                "so it will not fit. A key needs no download and no space."
            )
        return {
            "memory_gb": round(memory["total"] / gb, 1) if memory["total"] else 0,
            "memory_free_gb": round(memory["free"] / gb, 1) if memory["free"] else 0,
            "disk_free_gb": round(disk["free"] / gb, 1) if disk["free"] else 0,
            "model_gb": round(want / gb, 1) if want else 0,
            "fits": fits,
            "why": why,
            "errors": [line for line in (memory["why"], disk["why"]) if line],
        }

    # --------------------------------------------------------------- the microphone
    def mic_devices(self) -> dict[str, Any]:
        """The inputs this machine has, and the sentence when it has none.

        A microphone screen on a machine with no microphone library is a screen that
        fails in front of the person on their first run. So the answer is a list when
        there is one and the reason when there is not, and typing stays open either way.
        """
        try:
            import sounddevice
        except Exception as exc:  # noqa: BLE001 - a missing extra is an answer, not a crash
            return {
                "available": False,
                "devices": [],
                "chosen": None,
                "why": "This build has no microphone library, so Drishti cannot hear you "
                       f"({type(exc).__name__}). Every request can be typed instead.",
            }
        try:
            rows = list(sounddevice.query_devices())
        except Exception as exc:  # noqa: BLE001
            return {
                "available": False,
                "devices": [],
                "chosen": None,
                "why": f"The list of microphones could not be read ({exc}). Every request can be typed instead.",
            }
        devices = [
            {"index": index, "name": str(row.get("name") or f"input {index}")}
            for index, row in enumerate(rows)
            if int(row.get("max_input_channels") or 0) > 0
        ]
        return {
            "available": bool(devices),
            "devices": devices,
            "chosen": devices[0]["index"] if devices else None,
            "why": "" if devices else "No microphone is plugged in. Every request can be typed instead.",
        }

    def hear(self, *, seconds: float = 2.0, device: int | None = None) -> dict[str, Any]:
        """Listen for a moment and say what it heard, in a sentence and a peak.

        The microphone screen's only proof is not that a device exists - it is that
        this device carried this person's voice. A peak is a number; the sentence is
        what the screen shows, because a number is not something a person can act on.
        """
        from ..voice.mic import MicPump, SoundDeviceSource

        try:
            source = SoundDeviceSource(device=device)
        except Exception as exc:  # noqa: BLE001 - a device that will not open says so
            return {
                "heard": False,
                "peak": 0.0,
                "device": device,
                "why": f"The microphone did not open ({exc}). Pick another one above, or type instead.",
            }
        peak = 0.0
        blocks = 0
        try:
            pump = MicPump(source, lambda block, level: None)
            until = time.monotonic() + max(0.5, min(5.0, float(seconds)))
            while time.monotonic() < until:
                level = pump.run_once()
                blocks += 1
                if level:
                    peak = max(peak, float(level))
        finally:
            try:
                source.close()
            except Exception:  # noqa: BLE001 - a close that fails is not a failed check
                pass
        heard = peak >= 0.01
        return {
            "heard": heard,
            "peak": round(peak, 3),
            "device": device,
            "blocks": blocks,
            "why": (
                "We heard you. This microphone works."
                if heard
                else "We heard nothing. Check that this is the microphone you speak into, then try again."
            ),
        }

    def state(self) -> dict[str, Any]:
        """Everything the page shows, measured now.

        A caller that holds this object waits for the readings, and that is right for a
        test or a check the person asked for. A request from the page does not: see
        `snapshot`.
        """
        return self._state(measured=True)

    def snapshot(self) -> dict[str, Any]:
        """The same page, answered from what has already been read.

        A request from the page must not take a reading itself. The four readings behind
        the model, machine, local-server and voice rows are measurements of the machine,
        and two of them start a child process: `python -m drishti speech-model status`
        (twelve seconds of a bound) and, on Windows, powershell asking WMI for the
        graphics card. Inline, that is a first-run page that looks dead on a machine
        that has just booted - and on 20 December it was a request that took longer than
        the five seconds its own test allows, twice, on the one page a person with no key
        and no model has. `start` takes the readings in the background; anything not in
        yet says so here, and the page's next poll has it.
        """
        return self._state(measured=False)

    def _speech_reading(self) -> dict[str, str] | None:
        """The voice reading if it has been taken, without taking it.

        Read without `_speech_lock` on purpose: `speech()` holds that lock while it runs
        the status command, so taking it here would put the request back behind the very
        measurement `snapshot` exists to keep off the request path. A reference read is
        atomic, and the worst case is the placeholder for one poll.
        """
        return self._speech

    def for_press(self) -> dict[str, Any]:
        """The page's answer to a press: the one reading that decides, and the rest as read.

        A press is not a request for a measurement. The close button used to answer from
        `state()`, which takes all four readings - and one of them starts a subprocess with a
        twelve-second bound - so a person closing the page waited on a machine check they had
        already been shown on the page they were closing. That is the same disease `snapshot`
        exists to cure for the poll, on a button.

        What it does read is the model, because that reading DECIDES something here: the
        first run is complete only when the model step is done, and a press that answered
        "complete" from a reading taken before the person set a key up would write the
        seen-marker for a run that is not finished. So the model is fresh, and the machine,
        local-server and voice rows come from what has been read, saying so where they have
        not been.
        """
        return self._state(measured=False, press=True)

    def _state(self, *, measured: bool, press: bool = False) -> dict[str, Any]:
        try:
            task = self._task()
        except Exception:
            task = {"status": "unread", "tasks": [], "said": [], "errors": []}
        model = self.model() if (measured or press) else (self._model or MODEL_MEASURING)
        found = steps(model, task, self.mode)
        hotkey_name, hotkey_keys = chosen_hotkey(self.cfg)
        return {
            "hotkey": hotkey_keys,
            "hotkey_name": hotkey_name,
            # The chord in words, for the sentence that says it is not working.
            "hotkey_live": self.hotkey_live(),
            "brain": self.brain_state(),
            "mode": self.mode,
            "model": model.as_dict(),
            "phone": self.phones.state() if self.phones is not None else {"started": False},
            "task": task,
            "link": link_state(task),
            "ready": self.ready_numbers(measured=measured),
            "steps": [step.as_dict() for step in found],
            "complete": all(step.done for step in found),
            "machine": self.machine() if measured else (self._machine_reading() or MACHINE_MEASURING),
            "local": self.local() if measured else (self._local or LOCAL_MEASURING),
            "speech": self.speech() if measured else (self._speech_reading() or SPEECH_MEASURING),
            "pull": self.puller.as_dict(),
            "speechpull": self.speech_puller.as_dict(),
            "key_env": KEY_ENV,
            "done": self.done,
            "closed": self.closed,
            # The puller's own state, not the command it runs: the page shows a bar from
            # `pull.percent`, and a command string would be a step backwards to a terminal.
            "practice": self.practice_summary(),
            # Read on every poll, so the card appears when the brain asks and goes
            # when the answer is given, without the page reloading itself.
            "consent": self.consent_state(),
            # The one sentence for "cannot reach Drishti", so the first card and the
            # first-task area cannot say two different things about the same condition.
            "reconnect": reconnect(),
        }

    def hotkey_live(self) -> dict[str, Any]:
        """Whether the chord the page tells the person to press is installed, and why not.

        A hook Windows refused is silent in every other place: the keys do nothing, the page
        keeps saying "Hold these three keys", and the person concludes the product is broken
        without being told the one thing that would let them in. The client knows, so the
        page says it, in the same words the panel would use.
        """
        reading = self._hotkey_live() if self._hotkey_live is not None else None
        if not reading:
            return {"installed": None, "why": "", "sentence": "", "choosable": True}
        installed = bool(reading.get("installed"))
        chosen_name, chosen_keys = chosen_hotkey(self.cfg)
        keys = " + ".join(chosen_keys) or "hotkey"
        why = str(reading.get("why") or "")
        route = str(reading.get("route") or "")
        live = str(reading.get("live") or "")
        cause = hook_cause(why)
        if installed:
            if route == "registerhotkey" and live and live != chosen_name:
                # The hook is the only thing the double tap needs, and it is the thing Windows
                # refused. The chord is registered with Windows itself, so it is the way in -
                # and the card draws its keys, not the ones the person chose.
                live_keys = " + ".join(keys_of(live)) or keys
                return {
                    "installed": True,
                    "why": why,
                    "sentence": HOTKEY_TAP_NEEDS_HOOK.format(keys=live_keys, cause=cause),
                    "choosable": False,
                }
            return {"installed": True, "why": why, "sentence": "", "choosable": True}
        # `choosable` is false for the same reason the sentence names one way in: another
        # preset would be read by the hook that is not there.
        return {
            "installed": False,
            "why": why,
            "sentence": HOTKEY_DEAD.format(keys=keys, cause=cause),
            "choosable": False,
        }

    def brain_state(self) -> dict[str, Any]:
        """Whether the brain is running, and what to say when it is not.

        A brain that would not start is the one failure where the person has nothing to
        press: the client used to paint the sentence on the pill, hold it eight seconds and
        exit, which leaves an eye that says something and then disappears. The page stays up
        instead, says it here, and offers the two things they can do - try again, or quit.
        """
        if self._brain is None:
            return {"known": False, "running": True, "sentence": "", "details": ""}
        reading = dict(self._brain() or {})
        reading.setdefault("known", True)
        return reading

    def retry_brain(self) -> dict[str, Any]:
        """The page asked for another attempt at the brain. Never a promise it worked."""
        if self._retry_brain is None:
            return {"asked": False, "error": "this launch has no brain of its own to start"}
        return {"asked": bool(self._retry_brain())}

    def consent_state(self) -> dict[str, Any]:
        """The brain's question about looking at the screen, as the page reads it."""
        return self._consent()

    def answer_consent(self, approved: bool, consent_id: str) -> dict[str, Any]:
        """Carry the page's answer to the session. Nothing open answers nothing."""
        if self._answer_consent is None or not consent_id:
            return {"answered": False}
        answered = self._answer_consent(approved, consent_id)
        return dict(answered or {"answered": False})

    def practice_summary(self) -> dict[str, Any]:
        """Whether the practice is on offer, and what it measured when it finished.

        The first-run page shows this as one line. It is read from the record, so a
        number that came from a practice that was abandoned is not shown as a time.
        """
        if self.practice is None:
            return {"available": False}
        record = self.practice.record()
        return {
            "available": True,
            "done": bool(record.get("done")),
            "seconds_install_to_first_task": record.get("seconds_install_to_first_task"),
            "seconds_in_practice": record.get("seconds_in_practice"),
            "install_source": record.get("install_source"),
        }

    # -- lifetime
    def start(self) -> str:
        handler = self._handler()
        self._httpd = _ThreadedServer((self.host, self.port), handler)
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="drishti-setup", daemon=True)
        self._thread.start()
        self._measure_in_background()
        return self.url()

    def _measure_in_background(self) -> None:
        """Take the readings once, off the request path.

        Called when the server starts, so the page's first poll usually finds them ready.
        It is not a race the page can lose: `snapshot` answers without them and the page
        polls again in a second and a half, so a slow measurement costs a row that fills
        in late instead of a page that does not answer at all.
        """
        if self._measuring or self._measured.is_set():
            return
        self._measuring = True
        self._measure_thread = threading.Thread(
            target=self._measure, name="drishti-setup-measure", daemon=True
        )
        self._measure_thread.start()

    def _measure(self) -> None:
        with self._measure_lock:
            try:
                for read in (self.model, self.machine, self.local, self.speech,
                             self.memory, self.free_disk):
                    if self._measure_stop.is_set():
                        # The server is stopping. A reading is worth a row on a page nobody
                        # is looking at any more, and it is not worth a thread that outlives
                        # the stop.
                        break
                    try:
                        read()
                    except Exception:  # a reading that fails is one the page shows as unread
                        pass
            finally:
                self._measured.set()

    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/s/{self.token}/"

    def stop(self, *, drain_s: float = 3.0) -> None:
        """Stop accepting, let the requests in flight finish, then let the threads go.

        The order is the whole point. This used to shut the server down and close it
        while a request was still being answered, with the handler threads marked daemons
        so nothing joined them: the objects those threads were reading through could be
        collected underneath them, and on the Windows runner that surfaced as the
        interpreter aborting inside a garbage collection on the server's own thread -
        `Windows fatal exception: code 0x80000003`, with the test's request still waiting
        for its answer. Nothing to read, no failing test, the whole job red.

        So: `shutdown()` stops the accept loop and waits for it to leave its select,
        `server_close()` closes the socket, and the handler threads are joined with a
        deadline - a client that never finishes is reported rather than waited on for
        ever. The requests already accepted get their answer first. The threads being
        joined are the fixed pool `_ThreadedServer` makes when it starts, not one made
        per request.
        """
        httpd = self._httpd
        self._httpd = None
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
                httpd.drain(drain_s)
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(drain_s)
            self._thread = None
        # The readings, after the door is shut: the longest of them runs a subprocess with a
        # twelve-second bound, so the join is given longer than the pool's drain. The flag
        # makes it return after the reading in flight instead of starting the next one.
        self._measure_stop.set()
        measure = self._measure_thread
        if measure is not None and measure.is_alive():
            measure.join(MEASURE_JOIN_S)
            if measure.is_alive():
                # Reported rather than waited on forever, like a handler that will not finish.
                self._left_behind.append(measure.name)
        if self.phones is not None:
            self.phones.stop()
        self.puller.stop()
        self.speech_puller.stop()

    # -- the door
    def _base(self) -> str:
        return f"/s/{self.token}"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        setup = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "drishti-setup/1"
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt: str, *args: Any) -> None:
                return

            # ------------------------------------------------------- plumbing
            def _drain(self) -> None:
                """Read a body this reply will not use, so the close is not a reset."""
                if getattr(self, "_body_read", False):
                    return
                self._body_read = True
                _drain_body(self.rfile, self.headers)

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                # One request per connection, deliberately. With keep-alive the handler
                # thread sits in `handle_one_request` waiting for the browser's next
                # request on a socket nothing closes, so `drain` finds a busy pool and
                # every stop leaves its four threads behind - which is what the suite's
                # thread audit was reporting after every test that opens the page. On
                # loopback a fresh connection costs nothing, and the pool is there to
                # answer the page's parallel fetches either way.
                self._drain()
                self.close_connection = True
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
                self.end_headers()
                self.wfile.write(body)

            def _pill_idle(self) -> None:
                """The pill's resting eye, drawn by the pill's own renderer.

                The Welcome screen shows the thing the person is about to install. A
                picture of a pill would be a claim; `eye.render` is the same call the
                design preview makes, at the resting pose, so what is on the page is the
                widget's own drawing in his palette. The pill's window cannot be started
                here without opening a surface, so the body around the eye is the page's
                and the eye is the pill's - and the page says so.
                """
                cached = getattr(self, "_pill_png", None)
                if cached is None:
                    try:
                        from io import BytesIO

                        from PIL import Image

                        from drishti.pill import eye, model as pill_model
                        from drishti.pill.theme import PillTheme

                        theme = PillTheme()
                        resting = eye.pose(pill_model.PillModel(), 0.0, theme)
                        # `eye.draw` looks for the canvas it is handed in the shape the
                        # pill's window uses (`_image`), and a bare PIL image exposes
                        # `.im` instead, which is the raw core and cannot composite. One
                        # wrapper is enough to give it the canvas it expects, and it is
                        # the same drawing code the pill runs.
                        class _Canvas:
                            def __init__(self, picture: Any) -> None:
                                self._image = picture

                        image = Image.new("RGBA", (192, 96), (0, 0, 0, 0))
                        eye.draw(_Canvas(image), (0, 0, 192, 96), resting, theme)
                        buffer = BytesIO()
                        image.save(buffer, format="PNG")
                        cached = buffer.getvalue()
                    except Exception:  # noqa: BLE001 - a missing pillow is a 404, not a crash
                        self._json(HTTPStatus.NOT_FOUND, {"error": "no pill preview on this machine"})
                        return
                    self._pill_png = cached
                self._send(HTTPStatus.OK, cached, "image/png")

            def _asset(self, name: str) -> None:
                """His marks, served from the package that already ships them.

                The page shows the eye and the seven states. A page that draws its own
                dot instead is the second theme starting, so the images come from the
                same files the pill draws, downscaled by the browser and not redrawn
                here. Only a plain name of a known kind is served: this handler answers
                on a loopback port and a path is not something it should follow.
                """
                if not asset_name_ok(name):
                    self._json(HTTPStatus.NOT_FOUND, {"error": "no such asset"})
                    return
                from importlib.resources import files

                try:
                    data = (files("drishti.pill") / "assets" / name).read_bytes()
                except Exception:  # noqa: BLE001 - a missing asset is a 404, not a crash
                    self._json(HTTPStatus.NOT_FOUND, {"error": "no such asset"})
                    return
                self._send(HTTPStatus.OK, data, "image/jpeg" if name.endswith(".jpg") else "image/png")

            def _json(self, code: int, payload: dict[str, Any]) -> None:
                self._send(code, json.dumps(payload).encode(), "application/json")

            def _text(self, code: int, words: str) -> None:
                self._send(code, words.encode(), "text/plain; charset=utf-8")

            def _port(self) -> int:
                address = self.server.server_address
                if not isinstance(address, tuple):
                    raise RuntimeError(f"the server's address is not a socket address: {address!r}")
                return int(address[1])

            def _is_this_pc(self) -> bool:
                host = (self.headers.get("Host") or "").strip()
                port = self._port()
                return host in (f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}")

            def _token_ok(self, path: str) -> bool:
                wanted = setup.token
                if not path.startswith("/s/"):
                    return False
                found = path[len("/s/") :].split("/", 1)[0]
                return hmac.compare_digest(found, wanted)

            def _rest(self, path: str) -> str:
                rest = path[len("/s/") :]
                return rest.split("/", 1)[1] if "/" in rest else ""

            def _body(self) -> dict[str, Any]:
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    return {}
                if length <= 0:
                    return {}
                if length > MAX_BODY:
                    # The body is not read, so the socket would be closed with it still
                    # queued, and Windows answers that close with a reset that can discard
                    # the reply already written. Nothing here can drain a body this size,
                    # so the connection is marked for closing rather than left to chance.
                    self.close_connection = True
                    return {}
                ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                self._body_read = True
                return _read_body(self.rfile, length, ctype)

            def _gate(self) -> bool:
                """Every request: this PC, and this run's token. Nothing else gets in."""
                if not self._is_this_pc():
                    self._text(HTTPStatus.FORBIDDEN, "this page is served to the PC it runs on, not to another machine")
                    return False
                if not self._token_ok(urlsplit(self.path).path):
                    self._text(HTTPStatus.NOT_FOUND, "no such page")
                    return False
                return True

            # --------------------------------------------------------- routes
            def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
                if not self._gate():
                    return
                rest = self._rest(urlsplit(self.path).path)
                if rest in ("", "/"):
                    self._send(HTTPStatus.OK, PAGE.encode(), "text/html; charset=utf-8")
                    return
                if rest == "pill/idle":
                    self._pill_idle()
                    return
                if rest.startswith("assets/"):
                    self._asset(rest[len("assets/"):])
                    return
                if rest == "api/state":
                    self._json(HTTPStatus.OK, setup.snapshot())
                    return
                if rest == "api/mics":
                    self._json(HTTPStatus.OK, setup.mic_devices())
                    return
                if rest == "practice" and setup.practice is not None:
                    self._send(HTTPStatus.OK, PRACTICE_PAGE.encode(), "text/html; charset=utf-8")
                    return
                if rest == "api/practice" and setup.practice is not None:
                    self._json(HTTPStatus.OK, setup.practice.state())
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "no such page"})

            def _practice(self, action: str, body: dict[str, Any]) -> None:
                """The canvas's own four reports, and nothing else.

                Every one of them is the page telling the server what it measured or what
                it did, and the server judging it. Nothing here can make the page act
                outside itself: the only instruction that travels back is a line naming one
                of the three controls this canvas draws.
                """
                canvas = setup.practice
                if action == "canvas":
                    self._json(HTTPStatus.OK, {"state": canvas.draw(_controls(body), _rect(body))})
                    return
                if action == "hold":
                    keys = body.get("keys")
                    held = body.get("held_ms")
                    if not isinstance(keys, list) or not isinstance(held, (int, float)):
                        self._json(HTTPStatus.BAD_REQUEST, {"error": "a hold needs the keys and how long"})
                        return
                    self._json(HTTPStatus.OK, {"state": canvas.hold([str(key) for key in keys], float(held))})
                    return
                if action == "say":
                    canvas.draw(_controls(body), _rect(body))
                    text = str(body.get("text", ""))[:400]
                    self._json(HTTPStatus.OK, canvas.say(text))
                    return
                if action == "carried":
                    report = {"hit": str(body.get("hit", "")), "controls": _controls(body)}
                    self._json(HTTPStatus.OK, canvas.carried(report))
                    return
                if action == "reset":
                    self._json(HTTPStatus.OK, {"state": canvas.reset()})
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "no such page"})

            def do_POST(self) -> None:  # noqa: N802
                if not self._gate():
                    return
                rest = self._rest(urlsplit(self.path).path)
                body = self._body()
                if rest == "api/mic":
                    device = body.get("device")
                    seconds = body.get("seconds", 2.0)
                    self._json(
                        HTTPStatus.OK,
                        setup.hear(
                            seconds=float(seconds) if isinstance(seconds, (int, float)) else 2.0,
                            device=int(device) if isinstance(device, (int, float)) else None,
                        ),
                    )
                    return
                if rest == "api/check":
                    setup.model(again=True)
                    setup.machine(again=True)
                    setup.local(again=True)
                    setup.speech(again=True)
                    self._json(HTTPStatus.OK, {"state": setup.state()})
                    return
                if rest == "api/pull":
                    # The page's own button starts the download. The model is the one
                    # this machine can run, measured, not the one the build happened to
                    # name - a person with no GPU gets the 4B tier, not an 8B vision
                    # model that would take an afternoon to be slow at.
                    local = setup.local()
                    started = setup.puller.begin(str(local.get("spec") or LOCAL_MODEL))
                    self._json(
                        HTTPStatus.OK,
                        {
                            "started": started,
                            "error": "" if started else setup.puller.error or "a download is already running",
                            "state": setup.state(),
                        },
                    )
                    return
                if rest == "api/speech":
                    # The page's own button. The model is the one the panel named, and
                    # the size was on the page before this press.
                    from .. import offline as offline_module

                    spec = str(body.get("spec") or "").strip()
                    if not spec:
                        spec, _size = speech_fetch(setup.cfg or config_module.load_config())
                    started = setup.speech_puller.begin(spec, offline=offline_module.on(setup.cfg))
                    self._json(
                        HTTPStatus.OK,
                        {
                            "started": started,
                            "error": "" if started else setup.speech_puller.error or "a download is already running",
                            "state": setup.state(),
                        },
                    )
                    return
                if rest == "api/consent":
                    # The one answer to "may I look at your screen". A press that arrives
                    # with no question open answers nothing, and says so.
                    key = body.get("consent_id")
                    answered = setup.answer_consent(body.get("approved") is True, key if isinstance(key, str) else "")
                    self._json(HTTPStatus.OK, {**answered, "state": setup.state()})
                    return
                if rest == "api/use-demo":
                    try:
                        demo_path = save_demo(enabled=body.get("enabled", True) is True)
                    except ValueError as exc:
                        self._json(HTTPStatus.OK, {"saved": False, "error": str(exc), "state": setup.state()})
                        return
                    self._json(HTTPStatus.OK, {"saved": True, "path": str(demo_path), "state": setup.state()})
                    return
                if rest == "api/hotkey":
                    # The page's own choice. A name this build does not have is refused
                    # here, and the refusal is shown: the hotkey falls back to the default
                    # for a name it does not know, so a typo that saved cleanly would be a
                    # setting that silently does nothing.
                    from .hotkey import PRESETS, chord_is_free

                    wanted = str(body.get("name", ""))
                    if wanted in PRESETS:
                        # Asked before it is saved: a combination another program owns
                        # would be a setting that is saved and then does nothing.
                        taken = chord_is_free(PRESETS[wanted])
                        if taken:
                            self._json(HTTPStatus.OK, {"saved": False, "error": taken, "state": setup.state()})
                            return
                    try:
                        hotkey_path = save_hotkey(wanted)
                    except ValueError as exc:
                        self._json(HTTPStatus.OK, {"saved": False, "error": str(exc), "state": setup.state()})
                        return
                    running = getattr(setup, "cfg", None)
                    if running is not None:
                        # The running client reads this the next time it starts; the page
                        # shows it now, so a saved choice is not a page that disagrees.
                        running.hotkey = wanted
                    self._json(HTTPStatus.OK, {"saved": True, "path": str(hotkey_path), "state": setup.state()})
                    return
                if rest == "api/use-key":
                    try:
                        env_name = save_key(str(body.get("key", "")))
                    except ValueError as exc:
                        self._json(HTTPStatus.OK, {"saved": False, "error": str(exc), "state": setup.state()})
                        return
                    except Exception as exc:  # no registry, no permission: a sentence
                        self._json(
                            HTTPStatus.OK,
                            {
                                "saved": False,
                                "error": f"the key was not saved ({type(exc).__name__}: {exc})",
                                "state": setup.state(),
                            },
                        )
                        return
                    # The client that is running was started before this key existed, so
                    # it reads it on the next start. Said here, because "saved" next to a
                    # page that still says "no model" is the confusing pair.
                    self._json(
                        HTTPStatus.OK,
                        {"saved": True, "env": env_name, "state": setup.state()},
                    )
                    return
                if rest == "api/use-local":
                    spec = str(body.get("spec", "")).strip()
                    try:
                        saved = save_local_model(spec) if spec else None
                    except ValueError as exc:
                        self._json(HTTPStatus.OK, {"saved": False, "error": str(exc), "state": setup.state()})
                        return
                    self._json(
                        HTTPStatus.OK,
                        {"saved": saved is not None, "path": str(saved or ""), "state": setup.state()},
                    )
                    return
                if rest == "api/native-panel-loaded":
                    setup.native_panel_loaded.set()
                    self._json(HTTPStatus.OK, {"accepted": True})
                    return
                if rest == "api/brain/retry":
                    self._json(HTTPStatus.OK, setup.retry_brain())
                    return
                if rest == "api/quit":
                    accepted = setup._quit_client is not None and setup._quit_client()
                    self._json(HTTPStatus.OK, {"accepted": accepted})
                    return
                if rest == "api/task":
                    action = str(body.get("action", ""))
                    task_id = body.get("task_id")
                    if action not in ("activate", "dismiss", "finish") or type(task_id) is not int:
                        self._json(HTTPStatus.BAD_REQUEST, {"accepted": False, "error": "unknown task action"})
                        return
                    if setup._task_action is None:
                        self._json(
                            HTTPStatus.OK,
                            {"accepted": False, "error": "the session is not open yet", "state": setup.state()},
                        )
                        return
                    accepted, why = setup._task_action(action, task_id)
                    self._json(HTTPStatus.OK, {"accepted": accepted, "error": why, "state": setup.state()})
                    return
                if rest == "api/phone":
                    if setup.phones is not None:
                        setup.phones.begin()
                    self._json(HTTPStatus.OK, {"state": setup.state()})
                    return
                if rest == "api/say":
                    text = str(body.get("text", "")).strip()
                    if not text:
                        self._json(HTTPStatus.BAD_REQUEST, {"accepted": False, "error": "say what it should do first"})
                        return
                    if setup._say is None:
                        self._json(HTTPStatus.OK, {"accepted": False, "error": "the session is not open yet"})
                        return
                    accepted, why = setup._say(text[:1000])
                    self._json(HTTPStatus.OK, {"accepted": accepted, "error": why, "state": setup.state()})
                    return
                if rest.startswith("api/practice/") and setup.practice is not None:
                    self._practice(rest[len("api/practice/") :], body)
                    return
                if rest == "api/done":
                    # The page closes either way. What the press cannot do is mark the
                    # first run finished: that comes from the run's own record of a
                    # request that worked, so the marker is written only when the steps
                    # are all done. A first run that is not finished comes back next
                    # launch, at the step it is on, which is what a setup page is for.
                    now = setup.for_press()
                    complete = bool(now["complete"])
                    if complete:
                        mark_seen()
                    setup.closed = True
                    setup.done = complete
                    blocked = (
                        "" if complete else next((str(step["title"]) for step in now["steps"] if not step["done"]), "")
                    )
                    self._json(
                        HTTPStatus.OK,
                        {"done": complete, "closed": True, "blocked_by": blocked, "state": now},
                    )
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "no such page"})

        return Handler


def open_page(url: str) -> bool:
    """Open the page in whatever browser this machine has. A no-op that says so if none."""
    try:
        import webbrowser

        return bool(webbrowser.open(url))
    except Exception:
        return False
