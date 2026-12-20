"""Every service that receives a screen, a word or a voice from this machine.

A consent screen that lists the planner and forgets the safety check is not a
consent screen: it is a lookup table that drifted from the list it was meant to
mirror, and it lies by omission while looking correct.

So this module does not keep its own list of services. It walks the config fields
that a cloned repository is not allowed to set (`config.CWD_CONFIG_UNTRUSTED`) and
requires a role for every one of them: a service that receives data, or an explicit
"not a destination". A new field added there without a disclosure line fails a
test, which is the only way a disclosure stays true.

`services()` answers what actually leaves this machine, given this config: the
planner, the safety check, the duplex model, the pointer, speech to text, and the
voice that reads a sentence out. A loopback or on-device endpoint is named as this
machine, not as a company.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import urlsplit

# Every field in `config.CWD_CONFIG_UNTRUSTED`, with what it is for. `receives` is
# empty for a field that is not a destination: those are listed too, so that the
# set of roles and the set of protected fields are the same set.
ROLES: dict[str, tuple[str, str]] = {
    "provider": ("planner", "the screen it is shown, and the words you said"),
    "decider": ("safety check", "the screen and the line it is about to run"),
    "risk_check": ("safety check", "the screen and the line it is about to run"),
    "risk_threshold": ("safety check", ""),
    "risk_timeout_s": ("safety check", ""),
    "risk_fast_path": ("safety check", ""),
    "live_provider": ("duplex model", "the screen and your microphone while Live mode is on"),
    "grounder": ("pointer", "the part of the screen it is looking for a target in"),
    "stt": ("speech to text", "your microphone audio, until you stop talking"),
    "status_tts": ("voice", "the sentence it says out loud"),
    "base_urls": ("the services above", "the same data, at the address you chose"),
    "keys": ("the services above", "the key that identifies your account to them"),
    "key_envs": ("the services above", ""),
    "confirmations": ("you", ""),
    "dry_run": ("you", ""),
    "pointer": ("pointer", "where to look for a target on the screen"),
    # A picture's words go to a service that draws, and that service is a destination
    # like any other: it receives what the person typed, and the sentence that comes
    # back with the picture says which address drew it.
    "image_route": ("image generator", "the words you asked to be turned into a picture"),
    "dexter_url": ("pointer", "the same data, at the address you chose"),
    "dexter_allow_cleartext": ("pointer", ""),
    "codex_bin": ("this machine", ""),
    "data_dir": ("this machine", ""),
    "runs_dir": ("this machine", ""),
    "log_sessions": ("this machine", ""),
    "display": ("this machine", ""),
    "app_notes": ("planner", "the notes you wrote for that app, in the prompt"),
    # Kept on this machine and sent only to the planner, as part of the prompt: the
    # app's name and the error code of a line that failed there, and the steps of a
    # skill that matches the task. Neither carries what was typed - a lesson keeps the
    # code, not the client's sentence - and neither leaves for a hosted service except
    # inside the prompt the planner already receives.
    "lessons": ("planner", "what this machine learned from a failed line in that app, in the prompt"),
    "skills": ("planner", "the steps of the skill that matches the task, in the prompt"),
    "reasoning_effort": ("planner", ""),
    "pointer_guard_box": ("this machine", ""),
    # These select loopback ports for the phone tunnel, not an external recipient.
    "tunnel_brain_port": ("local brain port for the phone tunnel", ""),
    "tunnel_consent_port": ("local pairing page port for the phone tunnel", ""),
    "tunnel_origin_port": ("local authenticated origin port for the phone tunnel", ""),
    # A local model is a provider too: when it answers, the screen and the words go
    # to it instead of the planner. It runs on this machine, and the hosted planner
    # stays behind it, which is why it is not a second address line of its own.
    "local_llm": ("this machine", "the screen and the words you said, when it answers instead of the planner"),
    # Two switches that decide *where* the screen may go rather than where it goes:
    # offline refuses every hosted service, and local_when_no_key lets a model on
    # this machine answer when the named provider has no key. Neither is an address,
    # so neither is a line of its own; both are named here because a cloned repo may
    # not flip them and a person reading the disclosure should know they exist.
    "offline": ("this machine", ""),
    "local_when_no_key": ("this machine", ""),
}

# The fields whose value is an address, so the only ones that can be a destination.
# The rest of `ROLES` are settings about those services, listed so that every
# protected field has a role, and they never become a line of their own.
ADDRESS_FIELDS = ("provider", "decider", "live_provider", "grounder", "stt", "status_tts", "dexter_url", "image_route")

# Which surface is responsible for each protected field. A role says what a field is
# for; this says which test file owns it, so a field that loses its role fails in the
# file about that surface rather than in one file that reads as a wall of assertions.
# Every protected field is in exactly one group - `tests/test_disclosure.py` holds that
# - and the two groups that are not a receiving surface say so in their own names: the
# settings that stay on this machine, and the address and key shared by every hosted
# service above.
SURFACES: dict[str, tuple[str, ...]] = {
    "capture": ("display",),
    "planner": (
        "provider",
        "local_llm",
        "app_notes",
        "lessons",
        "skills",
        "reasoning_effort",
        # The two switches that decide whether the hosted planner is used at all.
        "offline",
        "local_when_no_key",
    ),
    "safety check": (
        "decider",
        "risk_check",
        "risk_threshold",
        "risk_timeout_s",
        "risk_fast_path",
        "confirmations",
        "dry_run",
    ),
    "duplex model": ("live_provider",),
    "speech": ("stt", "status_tts"),
    "pointer": ("grounder", "pointer", "dexter_url", "dexter_allow_cleartext", "pointer_guard_box"),
    "image service": ("image_route",),
    "phone tunnel": ("tunnel_brain_port", "tunnel_consent_port", "tunnel_origin_port"),
    "this machine": ("codex_bin", "data_dir", "runs_dir", "log_sessions"),
    "every hosted service": ("base_urls", "keys", "key_envs"),
}


def surface_of(field: str) -> str:
    """The surface a protected field belongs to, or "" for one nobody has claimed."""
    for name, fields in SURFACES.items():
        if field in fields:
            return name
    return ""


def unassigned() -> list[str]:
    """Protected fields no surface claims, or fields claimed more than once.

    A field nobody owns is the same drift as a field with no role, one step earlier:
    the per-surface files can only check the fields they know about, so this is what
    catches the next protected field before anyone has decided whose it is.
    """
    from drishti.config import CWD_CONFIG_UNTRUSTED

    claimed = [field for fields in SURFACES.values() for field in fields]
    twice = sorted({field for field in claimed if claimed.count(field) > 1})
    return sorted(set(CWD_CONFIG_UNTRUSTED) - set(claimed)) + [f"{field}: claimed twice" for field in twice]


LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1", "0.0.0.0")

# The vendor names that answer from this machine. A vendor name is not an address, so
# a spec like `ollama:qwen3-vl:2b` cannot be read as a destination from the spec alone,
# and `demo:scripted` never leaves the process at all. `engine.local_llm.LOCAL_VENDORS`
# is where the engine keeps the same list; a test in
# `tests/test_the_clipboard_says_where_it_goes.py` fails if the two drift apart, so a
# backend added there is not silently treated as a company.
LOCAL_VENDORS = frozenset({"ollama", "llamacpp", "demo"})


@dataclass(frozen=True)
class Service:
    """One role, where it sends to, and what it receives."""

    role: str
    destination: str
    receives: str
    on_this_machine: bool

    def line(self) -> str:
        where = "this machine" if self.on_this_machine else (self.destination or "no address configured")
        what = self.receives or "nothing"
        return f"{self.role} -> {where}: {what}"


def _host(spec: str) -> str:
    """The address a spec names, for the ones that name one."""
    for part in str(spec or "").split(","):
        text = part.strip()
        if not text:
            continue
        if "://" in text:
            return urlsplit(text).hostname or text
        if text.count(":") == 1 and "/" not in text:
            host = text.split(":", 1)[0]
            if "." in host or host in LOCAL_HOSTS:
                return host
    return ""


def on_this_machine(spec: str) -> bool:
    """Whether a spec stays on this machine: an on-device model, or a loopback URL."""
    text = str(spec or "").strip().lower()
    if not text:
        return True
    if text.startswith("whisper-local") or text.startswith("local"):
        return True
    if text.split(":", 1)[0].strip() in LOCAL_VENDORS:
        return True
    host = _host(text)
    if host:
        return host in LOCAL_HOSTS
    # A bare vendor name ("openai:...") is a company's endpoint, not this machine.
    return ":" not in text and "://" not in text


def destination(spec: str) -> str:
    """Where a spec sends to, as a person reads it: a host, or "this machine".

    A vendor's own endpoint is named by its host, so the person can see the company
    that receives it. A spec that is only a vendor name is named by the vendor, which
    is all anyone can honestly say about where that vendor sends.
    """
    if on_this_machine(spec):
        return "this machine"
    return _host(spec) or str(spec or "").split(":", 1)[0].strip() or "no address configured"


def address_of(config: Any, spec: str) -> str:
    """The address a spec sends to, read through the config that sets its base URL.

    One function for both surfaces: the question a person answers before reading the
    clipboard and the screen they consented on must name the same host, or the pair is two
    readings of one config and the day they disagree is the day the consent was for
    something else. A vendor name is not an address, so the configured base URL is
    resolved first: a company's host is named as the host, and a name pointed at a
    loopback port is this machine.
    """
    vendor = str(spec or "").split(":", 1)[0].strip().lower()
    reader = getattr(config, "base_url_unchecked", None)
    if vendor and callable(reader):
        try:
            base = str(reader(vendor) or "")
        except Exception:
            base = ""
        if base:
            return destination(base)
    return destination(spec)


def planner_destination(config: Any, spec: str = "") -> str:
    """Where the words go when a model answers: a host, or "this machine".

    A model on this machine answers first when one is named, and it does not remove the
    hosted planner behind it: a local rung that fails hands the same prompt on, so the
    clipboard's contents can still reach the host. So this answers with the host whenever
    one is configured, and says "this machine" only when nothing hosted is left to receive
    it - offline, or no planner at all. A question that said "this machine" while a
    hosted fallback stood behind it would be the reassurance nobody should give.
    """
    hosted = str(spec or "") or str(getattr(config, "provider", "") or "")
    if getattr(config, "offline", False) or not hosted:
        return "this machine"
    return address_of(config, hosted)


def clipboard_read_ask(where: str) -> str:
    """The question for reading the clipboard, naming where its contents go.

    "Read the clipboard?" is a dialog that teaches a person to click yes: the thing
    being decided is not the read, it is that whatever they last copied - a password, a
    one-time code, a private message - goes into the prompt, and a prompt sent to a
    service is gone. So the sentence names the address and says the words go in the
    prompt, because that is how they leave. When nothing here can say where they go, it
    claims no destination rather than guessing one.
    """
    if where == "this machine":
        return (
            "reading the clipboard takes whatever you last copied, which may be private, "
            "and it goes into the prompt on this machine, so I am asking first"
        )
    if where:
        return (
            "reading the clipboard takes whatever you last copied - a password, a one-time code, "
            f"a private message - and sends it to {where} as part of the prompt, which is not this "
            "machine, so I am asking first"
        )
    return "reading the clipboard takes whatever you last copied, which may be private, so I am asking first"


def services(config: Any) -> list[Service]:
    """What leaves this machine, in the order a person should read it."""
    out: list[Service] = []
    for field in ADDRESS_FIELDS:
        role, receives = ROLES[field]
        spec = str(getattr(config, field, "") or "")
        if not spec:
            continue
        where = address_of(config, spec)
        # Two fields can name the same service (a decider that is the planner). The
        # list is of services, so the same role and address is said once.
        entry = Service(role=role, destination=where, receives=receives, on_this_machine=where == "this machine")
        if all((other.role, other.destination) != (entry.role, entry.destination) for other in out):
            out.append(entry)
    return out


def text(config: Any) -> str:
    """The disclosure, as a person reads it."""
    found = services(config)
    lines = ["What leaves this machine while Drishti works:"]
    for service in found:
        lines.append("  " + service.line())
    if not found:
        lines.append("  nothing: no model, no speech service and no pointer is configured")
    lines.append("")
    lines.append("Your microphone is recorded only while you hold the key or while Live mode is on.")
    lines.append("The screen is sent as pictures; a frame is masked to the app you are sharing, and")
    lines.append("no frame is sent while a password field in that app may have focus.")
    return "\n".join(lines)


def unclaimed(surface: str) -> list[str]:
    """Fields one surface owns that have no role: what that surface's own file catches."""
    return [field for field in SURFACES.get(surface, ()) if field not in ROLES]


def uncovered(config: Any = None) -> Iterable[str]:
    """Fields the protected list names but this disclosure has no role for."""
    from drishti.config import CWD_CONFIG_UNTRUSTED

    return sorted(set(CWD_CONFIG_UNTRUSTED) - set(ROLES))
