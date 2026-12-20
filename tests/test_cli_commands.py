"""What each command does once it has its arguments.

The argparse surface is checked elsewhere (test_cli_characterization); this file
takes the bodies: the doctor's report, the bench's guards, the model catalog, the
notes store, the ping, the local-server probe, the config the arguments turn
into, and the console fix that keeps a Unicode app name from killing the command.

Every test asserts what the command printed or what it returned. Fakes are the
ones the repo already has - a config in a temp directory, an httpx mock
transport, a provider that yields scripted chunks - rather than new machinery.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from drishti import cli
from drishti.config import Config
from drishti.client.app import ClientReport

# Another test module swaps cli._config_from_args for a stub and restores it from
# an import of its own module, which can leave the wrong function in place. The
# real one is captured here, at import, before any test has run.
REAL_CONFIG_FROM_ARGS = cli._config_from_args


# --------------------------------------------------------------------- helpers


def args_for(argv: list[str]) -> argparse.Namespace:
    """The real parser, so the namespaces are the ones the command will get."""
    return cli.build_parser().parse_args(argv)


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    """A config that reads and writes nothing outside tmp_path."""
    made = Config()
    made.data_dir = str(tmp_path / "data")
    (tmp_path / "data").mkdir(exist_ok=True)
    monkeypatch.setattr(cli, "_config_from_args", lambda args: made)
    return made


# --------------------------------------------------------------- the config


def test_key_env_pairs_become_the_configs_key_sources() -> None:
    cfg = Config()
    cli._apply_key_envs(cfg, ["OpenAI=MY_OPENAI_KEY", " gemini = OTHER "])
    assert cfg.key_envs["openai"][0] == "MY_OPENAI_KEY", "ours is read first, the default stays after it"
    assert "OPENAI_API_KEY" in cfg.key_envs["openai"]
    assert cfg.key_envs["gemini"][0] == "OTHER"


def test_a_key_env_pair_without_a_value_is_refused() -> None:
    with pytest.raises(SystemExit, match="VENDOR=ENV_NAME"):
        cli._apply_key_envs(Config(), ["openai"])
    with pytest.raises(SystemExit, match="VENDOR=ENV_NAME"):
        cli._apply_key_envs(Config(), ["openai="])


def test_arguments_override_the_config_and_empty_ones_do_not(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(cli, "_config_from_args", REAL_CONFIG_FROM_ARGS)

    def fake_load(path: Any, overrides: dict[str, Any]) -> Config:
        seen["path"] = path
        seen["overrides"] = overrides
        return Config()

    monkeypatch.setattr(cli, "load_config", fake_load)
    cli._config_from_args(args_for(["run", "--provider", "local:fake", "--config", "/tmp/x.toml"]))
    assert seen["path"] == "/tmp/x.toml"
    assert seen["overrides"]["provider"] == "local:fake"
    assert seen["overrides"]["decider"] is None, "an argument that was not given overrides nothing"


def test_a_bad_language_is_a_message_rather_than_a_traceback(monkeypatch: pytest.MonkeyPatch) -> None:
    def load(path: Any, overrides: dict[str, Any]) -> Config:
        made = Config()
        if overrides.get("stt_language"):
            made.stt_language = overrides["stt_language"]
        return made

    monkeypatch.setattr(cli, "_config_from_args", REAL_CONFIG_FROM_ARGS)
    monkeypatch.setattr(cli, "load_config", load)
    args = argparse.Namespace(config=None, stt_language="not a language")
    with pytest.raises(SystemExit) as err:
        cli._config_from_args(args)
    assert "unknown language" in str(err.value)


def test_excluded_apps_are_added_to_the_config_and_not_replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_config_from_args", REAL_CONFIG_FROM_ARGS)
    monkeypatch.setattr(cli, "load_config", lambda path, overrides: Config(exclude_bundle_ids=["com.keep"]))
    args = argparse.Namespace(config=None, exclude_app=["com.drop"])
    assert cli._config_from_args(args).exclude_bundle_ids == ["com.keep", "com.drop"]


# --------------------------------------------------------- the local servers


def test_a_loopback_url_is_recognised_in_every_shape() -> None:
    for url in ("http://127.0.0.1:11434", "http://localhost:1234", "http://[::1]:8000", "http://box.localhost"):
        assert cli._is_loopback(url), url
    for url in ("http://192.168.1.9:11434", "https://api.example.com", "http://[2001:db8::1]"):
        assert not cli._is_loopback(url), url


def response(status: int, payload: Any = None) -> httpx.Response:
    return httpx.Response(status, json=payload) if payload is not None else httpx.Response(status)


def test_a_server_status_says_how_many_models_or_what_went_wrong() -> None:
    assert cli._local_server_status(response(200, {"data": [1, 2, 3]}), "u") == "reachable at u (3 models)"
    assert cli._local_server_status(response(200, {"data": None}), "u") == "reachable at u (0 models)"
    assert cli._local_server_status(response(500, {}), "u") == "HTTP 500 (u)"
    assert cli._local_server_status(response(200, {"nope": 1}), "u") == "unexpected response (u)"
    assert cli._local_server_status(response(200, {"data": "x"}), "u") == "unexpected response (u)"


def test_the_local_probe_reports_each_server_without_needing_one() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.port == 11434:
            return response(200, {"data": [{"id": "llama"}]})
        raise httpx.ConnectError("nothing there", request=request)

    cfg = Config()
    got = asyncio.run(cli._local_servers(cfg, transport=httpx.MockTransport(handler)))
    names = [name for name, _ in got]
    assert names == ["ollama", "lmstudio", "vllm"]
    by_name = dict(got)
    assert "reachable" in by_name["ollama"]
    assert "not running" in by_name["lmstudio"]


def test_a_misconfigured_server_is_reported_as_such_rather_than_as_down(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = Config()

    def broken(vendor: str) -> str:
        raise ValueError("base_url is not a URL")

    monkeypatch.setattr(cfg, "base_url", broken)
    got = asyncio.run(cli._local_servers(cfg, transport=httpx.MockTransport(lambda r: response(200, {"data": []}))))
    assert all(status.startswith("misconfigured: ") for _, status in got)


# -------------------------------------------------------------------- the ping


class ChunkProvider:
    def __init__(self, chunks: list[str], *, fail: Exception | None = None) -> None:
        self.chunks = chunks
        self.fail = fail

    async def stream(self, messages: Any, max_tokens: int = 20) -> Any:
        if self.fail is not None:
            raise self.fail
        for c in self.chunks:
            yield c


def ping_with(monkeypatch: pytest.MonkeyPatch, provider: Any) -> tuple[bool, str]:
    import drishti.engine.provider as provider_pkg

    monkeypatch.setattr(provider_pkg, "get_provider", lambda spec, cfg: provider)
    return asyncio.run(cli._ping("local:fake", Config()))


def test_a_ping_reports_the_first_token_and_the_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    ok, message = ping_with(monkeypatch, ChunkProvider(["o", "k"]))
    assert ok is True
    assert "first token" in message and "'ok'" in message


def test_a_ping_that_returns_nothing_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    ok, message = ping_with(monkeypatch, ChunkProvider(["   "]))
    assert ok is False
    assert "no text" in message


def test_a_ping_that_raises_names_the_error_and_never_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    ok, message = ping_with(monkeypatch, ChunkProvider([], fail=RuntimeError("no key")))
    assert ok is False
    assert message.startswith("FAIL RuntimeError: no key")


# ------------------------------------------------------------------ the doctor


def doctor_pieces(monkeypatch: pytest.MonkeyPatch, *, fixes: list[str] | None = None, engine_ok: bool = True) -> None:
    """Everything the doctor reaches for, replaced with a known answer."""
    from drishti.engine.types import DisplayGeometry

    monkeypatch.setattr(cli, "_perm_checks", lambda: [("Screen Recording", "ok", "capture")])
    monkeypatch.setattr(
        "drishti.capture.displays.list_displays",
        lambda: [DisplayGeometry(display_id=1, x=0.0, y=0.0, width_pt=1920.0, height_pt=1080.0, scale=2.0, is_main=True)],
    )
    monkeypatch.setattr("drishti.capture.displays.cursor_position", lambda: (10.0, 20.0))
    monkeypatch.setattr(cli, "_local_servers", lambda cfg, transport=None: asyncio.sleep(0, result=[]))
    monkeypatch.setattr(cli, "_port_open", lambda host, port: False)
    monkeypatch.setattr(cli, "app_selection", lambda: (None, None))
    monkeypatch.setattr(cli, "selected_key_report", lambda cfg, a, b: [])
    monkeypatch.setattr(cli, "pointer_check", lambda cfg: ("on", None))
    monkeypatch.setattr(cli, "voice_check", lambda cfg: ("on", None))
    monkeypatch.setattr(cli, "chatgpt_plan_check", lambda cfg: ("not signed in", None))
    monkeypatch.setattr(cli, "agent_accounts_check", lambda: ["codex: signed out"])
    monkeypatch.setattr(cli, "_host_app", lambda: None)
    monkeypatch.setattr(cli, "doctor_fixes", lambda *a, **k: list(fixes or []))
    monkeypatch.setattr(cli, "doctor_notes", lambda cfg: [])
    monkeypatch.setattr(cli, "_machine_checks", lambda: [("engine", engine_ok, "vendored engine imports")])


def test_the_doctor_reports_permissions_displays_keys_and_says_all_good(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    doctor_pieces(monkeypatch)
    code = cli.cmd_doctor(args_for(["doctor"]))
    out = capsys.readouterr().out
    assert code == 0
    assert "Permissions (granted to the app that runs this terminal):" in out
    assert "Screen Recording" in out
    # The unit is the one the OS the brain runs on uses: pt where the screen is
    # measured in points, px where it is measured in physical pixels.
    from drishti.platforms import resolve_platform

    # Pixels on Windows and Linux, points on macOS: X11 has no backing scale, so a
    # Linux screen is measured in pixels like a Windows one.
    unit = "pt" if resolve_platform(None) == "macos" else "px"
    assert f"id 1 main: origin (0,0) 1920x1080 {unit} @2x" in out, "the unit follows the brain's own OS"
    assert "cursor at (10,20)" in out
    assert "Provider keys (env var names only, values never printed):" in out
    assert "Brain on 127.0.0.1:8765: not running" in out
    assert "All good. Try a safe dry run" in out
    assert "This machine:" in out and "OK  engine" in out


def test_the_doctor_numbers_the_fixes_and_fails_when_the_engine_does(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    doctor_pieces(monkeypatch, fixes=["install the voice extra", "set OPENAI_API_KEY"], engine_ok=False)
    code = cli.cmd_doctor(args_for(["doctor"]))
    out = capsys.readouterr().out
    assert code == 1, "the doctor's exit code is the engine check"
    assert "To fix (2):" in out
    assert "1. install the voice extra" in out and "2. set OPENAI_API_KEY" in out
    assert "FIX engine" in out


def test_a_display_that_cannot_be_read_is_a_line_not_a_crash(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    doctor_pieces(monkeypatch)

    def broken() -> Any:
        raise RuntimeError("no screen recording permission")

    monkeypatch.setattr("drishti.capture.displays.list_displays", broken)
    assert cli.cmd_doctor(args_for(["doctor"])) == 0
    assert "Displays: error no screen recording permission" in capsys.readouterr().out


def test_a_host_with_no_display_api_says_so_and_does_not_print_an_import_error(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """On Linux the doctor printed the interpreter's Quartz import error as a permission line."""
    doctor_pieces(monkeypatch)

    def missing() -> Any:
        raise ModuleNotFoundError("No module named 'Quartz'", name="Quartz")

    monkeypatch.setattr("drishti.capture.displays.list_displays", missing)
    assert cli.cmd_doctor(args_for(["doctor"])) == 0
    out = capsys.readouterr().out
    assert "not listed on this host" in out, out
    # The sentence names the module that is missing, not a platform claim: Linux has
    # a display backend now (XRandR), so "capture needs Windows or macOS" was false.
    assert "missing Quartz" in out, out
    assert "ModuleNotFoundError" not in out, out
    assert "Displays: error" not in out, out


def test_a_failed_ping_is_listed_as_something_to_fix(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    doctor_pieces(monkeypatch)
    monkeypatch.setattr(cli, "_ping_specs", lambda cfg: ["openai:gpt"])
    monkeypatch.setattr(cli, "_ping", lambda spec, cfg: asyncio.sleep(0, result=(False, "FAIL no key")))
    code = cli.cmd_doctor(args_for(["doctor", "--ping"]))
    out = capsys.readouterr().out
    assert code == 0
    assert "Ping (tiny text requests, provider charges may apply):" in out
    assert "openai:gpt" in out and "FAIL no key" in out
    assert "Check the ping results above for openai:gpt" in out


def test_the_windows_permission_report_says_what_applies_there(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    rows = dict((name, (status, why)) for name, status, why in cli._perm_checks_windows())
    assert rows["Screen capture"][0] == "ok"
    assert "Input injection" in rows
    assert "Microphone" in rows


def test_the_permission_report_picks_its_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert cli._perm_checks() == cli._perm_checks_windows()
    monkeypatch.setattr(sys, "platform", "darwin")
    assert cli._perm_checks() == cli._perm_checks_macos()


# ------------------------------------------------------------------- the bench


def test_bench_live_on_windows_refuses_instead_of_trying(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    code = cli.cmd_bench(args_for(["bench", "live"]))
    assert code == 2
    assert "bench live runs on macOS only" in capsys.readouterr().err


def test_bench_capture_says_why_when_there_is_no_screen(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.capture.backends as backends
    import drishti.capture.displays as displays

    monkeypatch.setattr(displays, "pick_display", lambda index: object())
    monkeypatch.setattr(backends, "make_backend", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no screen")))
    assert cli.cmd_bench(args_for(["bench", "capture"])) == 2
    assert "capture unavailable: no screen" in capsys.readouterr().err


def test_bench_capture_reports_the_medians_it_measured(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.capture.backends as backends
    import drishti.capture.displays as displays
    from PIL import Image

    class Backend:
        name = "fake"

        def grab(self, display: Any, max_edge: int) -> Image.Image:
            return Image.new("RGB", (64, 48), "white")

    monkeypatch.setattr(backends, "make_backend", lambda *a, **k: Backend())
    monkeypatch.setattr(displays, "pick_display", lambda index: object())
    code = cli.cmd_bench(args_for(["bench", "capture", "-n", "3"]))
    out = capsys.readouterr().out
    assert code == 0
    assert "capture fake: 64x48, grab median" in out
    assert "jpeg q70 median" in out and "KB" in out


# ------------------------------------------------------------------ the models


def test_models_without_a_vendor_is_the_free_list_it_always_was(
    cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_cmd_free_models", lambda args: 7)
    assert cli.cmd_models(args_for(["models"])) == 7


class FakeCatalog:
    def __init__(self, vendor: str = "openrouter", n: int = 2) -> None:
        self.vendor = vendor
        self.date = "2026-12-01"
        self.source = "cache"
        self.models = [
            type("M", (), {"id": f"m{i}", "vision": i == 0, "tools": True, "tested": i == 0})() for i in range(n)
        ]

    def filtered(self, vision: bool = False, tools: bool = False) -> list[Any]:
        out = self.models
        if vision:
            out = [m for m in out if m.vision]
        if tools:
            out = [m for m in out if m.tools]
        return out


def test_models_lists_a_vendors_catalog_with_its_capabilities(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.catalog as catalog

    monkeypatch.setattr(catalog, "load", lambda vendor, cfg, refresh=False: FakeCatalog())
    code = cli.cmd_models(args_for(["models", "--provider", "openrouter", "--vision", "--tools"]))
    out = capsys.readouterr().out
    assert code == 0
    assert "openrouter models that take images and call tools: 1 of 2" in out
    assert "openrouter:m0" in out and "images,tools" in out
    assert "tested with Drishti" in out
    assert "needs both" not in out, "both were asked for, so there is nothing to remind"


def test_models_says_what_is_missing_when_only_one_capability_is_asked_for(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.catalog as catalog

    monkeypatch.setattr(catalog, "load", lambda vendor, cfg, refresh=False: FakeCatalog())
    cli.cmd_models(args_for(["models", "--provider", "openrouter", "--vision"]))
    assert "Drishti needs both" in capsys.readouterr().out


def test_models_json_is_one_object_and_nothing_else(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.catalog as catalog

    monkeypatch.setattr(catalog, "load", lambda vendor, cfg, refresh=False: FakeCatalog())
    monkeypatch.setattr(catalog, "to_json", lambda cat, models: {"vendor": cat.vendor, "count": len(models)})
    assert cli.cmd_models(args_for(["models", "--provider", "openrouter", "--json"])) == 0
    assert json.loads(capsys.readouterr().out) == {"vendor": "openrouter", "count": 2}


def test_a_catalog_that_cannot_be_read_is_an_error_line(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.catalog as catalog

    monkeypatch.setattr(catalog, "load", lambda *a, **k: (_ for _ in ()).throw(catalog.CatalogError("no network")))
    assert cli.cmd_models(args_for(["models", "--provider", "openrouter"])) == 1
    assert "error: no network" in capsys.readouterr().err


# ------------------------------------------------------------------- the notes


def test_notes_add_list_remove_and_clear_round_trip(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.cmd_notes(args_for(["notes", "add", "Mail", "sign off as Sam"])) == 0
    assert "Mail: 1 of" in capsys.readouterr().out

    assert cli.cmd_notes(args_for(["notes", "list"])) == 0
    listing = capsys.readouterr().out
    assert "Mail:" in listing and "  - sign off as Sam" in listing
    assert "up to" in listing and "stored in" in listing

    assert cli.cmd_notes(args_for(["notes", "remove", "Mail"])) == 0
    assert "removed the notes for Mail" in capsys.readouterr().out

    assert cli.cmd_notes(args_for(["notes", "remove", "Mail"])) == 1, "there is nothing left to remove"
    assert "no notes for Mail" in capsys.readouterr().out

    assert cli.cmd_notes(args_for(["notes", "clear"])) == 0
    assert "removed all app notes" in capsys.readouterr().out


def test_notes_with_none_yet_says_how_to_add_one(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.cmd_notes(args_for(["notes"])) == 0
    assert "no app notes yet" in capsys.readouterr().out


def test_notes_says_when_the_config_switches_them_off(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    cfg.app_notes = False
    cli.cmd_notes(args_for(["notes", "add", "Mail", "hello"]))
    capsys.readouterr()
    cli.cmd_notes(args_for(["notes", "list"]))
    assert "app_notes is off in the config" in capsys.readouterr().out


def test_notes_that_the_store_refuses_are_an_error_line(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.cmd_notes(args_for(["notes", "add", "Mail", "x" * 5000]))
    assert code == 2
    assert "error:" in capsys.readouterr().err


# --------------------------------------------------------------- the machine


def test_the_machine_checks_answer_every_piece_with_a_detail() -> None:
    checks = cli._machine_checks()
    names = [name for name, _, _ in checks]
    assert names == ["python", "engine", "windows client", "ffmpeg (mp4)", "faster-whisper", "config dir"]
    for name, ok, detail in checks:
        assert isinstance(ok, bool) and detail, name
    assert dict((n, ok) for n, ok, _ in checks)["python"] is (sys.version_info >= (3, 11))


# --------------------------------------------------------------- the console


def test_the_console_is_made_able_to_print_any_name(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    class Stream:
        def reconfigure(self, **kw: Any) -> None:
            calls.append(kw)

    monkeypatch.setattr(sys, "stdout", Stream())
    monkeypatch.setattr(sys, "stderr", Stream())
    cli.safe_console()
    assert calls == [{"encoding": "utf-8", "errors": "replace"}] * 2


def test_a_console_that_refuses_utf8_still_gets_replacement_characters(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    class Picky:
        def reconfigure(self, **kw: Any) -> None:
            calls.append(kw)
            if "encoding" in kw:
                raise ValueError("this console cannot do utf-8")

    monkeypatch.setattr(sys, "stdout", Picky())
    monkeypatch.setattr(sys, "stderr", Picky())
    cli.safe_console()
    assert calls[-1] == {"errors": "replace"}


def test_a_stream_with_no_reconfigure_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    class Plain:
        pass

    monkeypatch.setattr(sys, "stdout", Plain())
    monkeypatch.setattr(sys, "stderr", Plain())
    cli.safe_console()  # no exception, nothing to configure


def test_a_console_that_refuses_both_times_does_not_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    class Never:
        def reconfigure(self, **kw: Any) -> None:
            raise OSError("closed")

    monkeypatch.setattr(sys, "stdout", Never())
    monkeypatch.setattr(sys, "stderr", Never())
    cli.safe_console()


# ----------------------------------------------------------------- the skills


class FakeSkill:
    def __init__(self, name: str, path: Path, steps: list[str], when: list[str]) -> None:
        self.name = name
        self.path = path
        self.steps = steps
        self.when = when


def test_skills_with_none_says_where_it_looked(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert cli._cmd_skills(args_for(["skills", "--root", str(tmp_path)])) == 0
    assert f"no skills under {tmp_path}" in capsys.readouterr().out


def test_skills_lists_each_one_with_its_steps_and_its_when(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import drishti.skills as skills

    skill = FakeSkill("draft", tmp_path / "draft", ["click 1 2", "type hi"], ["write", "draft"])
    monkeypatch.setattr(skills, "load_skills", lambda root: [skill])
    monkeypatch.setattr("drishti.record.Recording.load", classmethod(lambda cls, path: None))
    assert cli._cmd_skills(args_for(["skills", "--root", str(tmp_path)])) == 0
    out = capsys.readouterr().out
    assert "draft: 2 steps - when: write, draft" in out


def test_skills_asked_for_a_request_prints_the_match_or_says_there_is_none(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import drishti.skills as skills

    skill = FakeSkill("draft", tmp_path / "draft", ["click 1 2"], ["draft"])
    monkeypatch.setattr(skills, "load_skills", lambda root: [skill])
    monkeypatch.setattr("drishti.record.Recording.load", classmethod(lambda cls, path: None))
    monkeypatch.setattr(skills, "match", lambda request, loaded: skill)
    assert cli._cmd_skills(args_for(["skills", "--root", str(tmp_path), "draft a mail"])) == 0
    out = capsys.readouterr().out
    assert "draft  (" in out and "  - click 1 2" in out

    monkeypatch.setattr(skills, "match", lambda request, loaded: None)
    assert cli._cmd_skills(args_for(["skills", "--root", str(tmp_path), "nothing"])) == 1
    assert "no skill matches that request" in capsys.readouterr().out


def test_a_skill_that_cannot_be_imported_is_a_line_not_a_traceback(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import drishti.skills as skills

    def refuse(*a: Any, **k: Any) -> Any:
        raise skills.SkillError("no SKILL.md in that folder")

    monkeypatch.setattr(skills, "import_skill", refuse)
    code = cli._cmd_skills(args_for(["skills", "--root", str(tmp_path), "--import-from", str(tmp_path / "x")]))
    assert code == 1
    assert "could not import: no SKILL.md in that folder" in capsys.readouterr().out


def test_an_imported_skill_says_where_it_went_and_what_to_check(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import drishti.skills as skills

    imported = FakeSkill("draft", tmp_path / "draft", ["click 1 2"], ["draft"])
    monkeypatch.setattr(skills, "import_skill", lambda src, root, overwrite=False: imported)
    monkeypatch.setattr(skills, "warnings_for", lambda skill: ["uses points"])
    assert cli._cmd_skills(args_for(["skills", "--root", str(tmp_path), "--import-from", "src"])) == 0
    out = capsys.readouterr().out
    assert f"imported draft into {tmp_path / 'draft'}" in out
    assert "  note: uses points" in out


# -------------------------------------------------------------- the indicator


def test_the_indicator_preview_is_written_and_says_what_it_is(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import drishti.pill.preview as preview

    written: list[tuple[Any, float]] = []
    monkeypatch.setattr(preview, "write_preview", lambda path, scale=1.0: written.append((path, scale)) or path)
    assert cli._cmd_indicator(args_for(["indicator", "--preview", str(tmp_path / "p.png")])) == 0
    out = capsys.readouterr().out
    assert "design preview:" in out
    assert "not a screenshot" in out
    assert written == [(str(tmp_path / "p.png"), 1.5)], "the default scale is 1.5x"


def test_the_indicator_walks_every_state_when_none_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    import drishti.indicator as indicator

    fed: list[tuple[str, str]] = []

    class Fake:
        def feed(self, kind: str, **kw: Any) -> None:
            fed.append((kind, kw["state"]))

    monkeypatch.setattr(indicator, "build", lambda gui=True: Fake())
    assert cli._cmd_indicator(args_for(["indicator", "--headless", "--seconds", "0"])) == 0
    assert [state for _, state in fed] == ["idle", "listening", "thinking", "acting", "stopped", "idle"]
    assert all(kind == "client.state" for kind, _ in fed)


def test_the_indicator_holds_one_state_when_it_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    import drishti.indicator as indicator

    fed: list[str] = []

    class Fake:
        def feed(self, kind: str, **kw: Any) -> None:
            fed.append(kw["state"])

    monkeypatch.setattr(indicator, "build", lambda gui=True: Fake())
    cli._cmd_indicator(args_for(["indicator", "--headless", "--seconds", "0", "--state", "thinking"]))
    assert fed == ["thinking"] * 60


# --------------------------------------------------------------- running apps


def test_running_apps_is_empty_off_macos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert cli._running_apps() == []


def test_running_apps_are_the_bundle_name_and_the_shown_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    module = type(sys)("AppKit")

    class Url:
        def lastPathComponent(self) -> str:
            return "Mail.app"

    class App:
        def localizedName(self) -> str:
            return "Mail"

        def bundleURL(self) -> Url:
            return Url()

    class NoUrl(App):
        def bundleURL(self) -> None:
            return None

    class Workspace:
        @staticmethod
        def sharedWorkspace() -> Any:
            return type("W", (), {"runningApplications": staticmethod(lambda: [App(), NoUrl()])})()

    module.NSWorkspace = Workspace
    monkeypatch.setitem(sys.modules, "AppKit", module)
    assert cli._running_apps() == [("Mail.app", "Mail")], "an app with no bundle url is skipped"


def test_running_apps_without_appkit_is_empty_rather_than_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setitem(sys.modules, "AppKit", None)
    assert cli._running_apps() == []


# ------------------------------------------------------------ exit with the app


def test_exit_with_the_app_starts_a_watcher_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    import os
    import threading

    killed: list[tuple[int, int]] = []
    monkeypatch.setattr(cli.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    started: list[Any] = []
    real_thread = threading.Thread

    class Watcher(real_thread):
        def start(self) -> None:
            started.append(self)

    monkeypatch.setattr(threading, "Thread", Watcher)
    # A real pipe with its write end closed, because the watcher only arms on a descriptor:
    # an in-memory stream has no lifetime to watch and must not arm a process-wide exit.
    read_fd, write_fd = os.pipe()
    os.close(write_fd)
    with os.fdopen(read_fd, "rb") as stream:
        cli.exit_with_app(stdin=stream)
    assert started, "the watcher is started"
    assert started[0].daemon is True
    assert started[0].name == "exit-with-app"


def test_a_stream_with_no_descriptor_does_not_arm_a_process_wide_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """pytest's stdin raises on read; a watcher on it would kill the run it lives in."""
    import io
    import threading

    started: list[Any] = []
    real_thread = threading.Thread

    class Watcher(real_thread):
        def start(self) -> None:
            started.append(self)

    monkeypatch.setattr(threading, "Thread", Watcher)
    cli.exit_with_app(stdin=io.BytesIO(b""))
    assert started == [], "a watcher was armed on a stream that is not a pipe"


# ------------------------------------------------------------ what to ping


def test_the_ping_list_is_one_spec_per_vendor_that_has_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    import drishti.engine.provider as provider_pkg

    cfg = Config()
    monkeypatch.setattr(cfg, "api_key", lambda vendor: "k" if vendor in {"openai", "anthropic"} else None)
    monkeypatch.setitem(provider_pkg.VENDORS, "openai", "openai")
    specs = cli._ping_specs(cfg)
    assert specs, "a vendor with a key contributes a spec"
    assert all(":" in spec for spec in specs)
    assert len(specs) == 2, "one per vendor that has a key, not one per model"


# --------------------------------------------------------------- notes as JSON


def notes_args(**overrides: Any) -> argparse.Namespace:
    fields = {"config": None, "json": True, "notes_cmd": "list", "app": "", "text": ""}
    fields.update(overrides)
    return argparse.Namespace(**fields)


def test_notes_json_says_what_happened_and_what_is_stored(
    cfg: Config, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    from drishti.app_notes import AppNotes

    store = AppNotes.in_data_dir(tmp_path)
    assert cli._notes_json(notes_args(notes_cmd="add", app="Mail", text="hello"), cfg, store) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["error"] is None
    assert out["app"] == "Mail"
    assert out["apps"] == {"Mail": ["hello"]}
    assert out["enabled"] is True


def test_notes_json_that_removed_nothing_is_a_failure_with_a_reason(
    cfg: Config, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    from drishti.app_notes import AppNotes

    store = AppNotes.in_data_dir(tmp_path)
    assert cli._notes_json(notes_args(notes_cmd="remove", app="Mail"), cfg, store) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False
    assert "no notes for Mail" in out["error"]


def test_notes_json_clear_is_ok_and_still_reports_the_store(
    cfg: Config, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    from drishti.app_notes import AppNotes

    store = AppNotes.in_data_dir(tmp_path)
    store.add("Mail", "hello")
    assert cli._notes_json(notes_args(notes_cmd="clear"), cfg, store) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["apps"] == {}


def test_notes_json_is_ascii_whatever_the_note_says(
    cfg: Config, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    from drishti.app_notes import AppNotes

    store = AppNotes.in_data_dir(tmp_path)
    cli._notes_json(notes_args(notes_cmd="add", app="Mail", text="Grüße"), cfg, store)
    raw = capsys.readouterr().out
    assert "\\u" in raw and "Grüße" not in raw, "the Swift side decodes escapes; the bytes stay ASCII"


# ------------------------------------------------------------------ several do


class FakeScheduler:
    def __init__(self, results: list[dict[str, Any]], *, starts: bool = True) -> None:
        self.results = results
        self.starts = starts

    def __init_subclass__(cls) -> None:  # pragma: no cover - not used
        super().__init_subclass__()

    def run(self, instruction: str, run_one: Any, on_start: Any = None) -> list[dict[str, Any]]:
        if self.starts and on_start is not None:
            on_start(type("S", (), {"index": 1, "total": 1, "task": type("T", (), {"title": instruction})()})())
        if self.results:
            self.results[0]["task"] = instruction
        return self.results


def do_args(**overrides: Any) -> argparse.Namespace:
    fields = {"instruction": "open the downloads folder", "skills": "skills", "out": "", "no_split": True}
    fields.update(overrides)
    return argparse.Namespace(**fields)


def test_do_runs_one_instruction_and_says_what_happened(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.scheduler as scheduler

    monkeypatch.setattr(scheduler, "Scheduler", lambda store, split: FakeScheduler([{"ok": True, "summary": "done", "steps": 1, "reason": ""}]))
    code = cli._cmd_do(do_args())
    out = capsys.readouterr().out
    assert code == 0
    assert "[1/1] open the downloads folder" in out
    assert "  ok: open the downloads folder - done" in out


def test_do_with_nothing_to_do_says_so_and_fails(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.scheduler as scheduler

    monkeypatch.setattr(scheduler, "Scheduler", lambda store, split: FakeScheduler([]))
    assert cli._cmd_do(do_args()) == 1
    assert "nothing to do" in capsys.readouterr().out


def test_do_reports_a_failed_instruction_as_a_failure(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.scheduler as scheduler

    failed = [{"ok": False, "summary": "the window never opened", "steps": 0, "reason": "no window"}]
    monkeypatch.setattr(scheduler, "Scheduler", lambda store, split: FakeScheduler(failed))
    assert cli._cmd_do(do_args()) == 1
    assert "failed: open the downloads folder" in capsys.readouterr().out


# ------------------------------------------------------------------ the browser


class FakePage:
    def __init__(self) -> None:
        self.navigated: list[str] = []
        self.closed = False

    def navigate(self, url: str) -> None:
        self.navigated.append(url)

    def elements(self) -> list[Any]:
        return []

    def close(self) -> None:
        self.closed = True


class FakeChrome:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def browser_args(**overrides: Any) -> argparse.Namespace:
    fields = {"url": "", "headed": False, "max_lines": 40, "action": "", "keep_open": False}
    fields.update(overrides)
    return argparse.Namespace(**fields)


def test_the_browser_command_needs_a_url(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli._cmd_browser(browser_args()) == 2
    assert "give --url" in capsys.readouterr().out


def test_a_machine_with_no_browser_says_so(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import drishti.browser.cdp as cdp

    def refuse(*a: Any, **k: Any) -> Any:
        raise cdp.BrowserUnavailable("no Chromium found")

    monkeypatch.setattr(cdp, "open_page", refuse)
    assert cli._cmd_browser(browser_args(url="https://example.com")) == 1
    assert "no browser to drive: no Chromium found" in capsys.readouterr().out


def test_a_page_is_rendered_and_an_action_says_what_it_did(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.browser.act as act
    import drishti.browser.cdp as cdp
    import drishti.structure.elements as elements

    page, chrome = FakePage(), FakeChrome()
    monkeypatch.setattr(cdp, "open_page", lambda url, headless=True: (chrome, page))

    class Snapshot:
        def __init__(self, els: Any, source: str = "") -> None:
            self.token = "tok"

        def render(self, max_lines: int = 0) -> str:
            return "the page as elements"

    monkeypatch.setattr(elements, "Snapshot", Snapshot)
    monkeypatch.setattr(elements, "parse_action", lambda text: {"verb": "click"})
    monkeypatch.setattr(
        act, "execute", lambda page, snapshot, action, token=None: {"did": "click", "selector": "#go", "name": "Go", "mode": "cdp"}
    )
    assert cli._cmd_browser(browser_args(url="https://example.com", action="click Go")) == 0
    out = capsys.readouterr().out
    assert "the page as elements" in out
    assert "did click on #go (Go) via cdp" in out
    assert page.navigated == ["https://example.com"]
    assert page.closed and chrome.closed, "the page and the browser are always closed"


def test_a_page_that_cannot_be_read_is_a_line_and_still_closes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import drishti.browser.cdp as cdp
    import drishti.structure.elements as elements

    page, chrome = FakePage(), FakeChrome()
    monkeypatch.setattr(cdp, "open_page", lambda url, headless=True: (chrome, page))

    class Snapshot:
        def __init__(self, els: Any, source: str = "") -> None:
            raise cdp.CdpError("the page went away")

    monkeypatch.setattr(elements, "Snapshot", Snapshot)
    assert cli._cmd_browser(browser_args(url="https://example.com")) == 1
    assert "could not carry that out: the page went away" in capsys.readouterr().out
    assert page.closed and chrome.closed


# ------------------------------------------------------------- script and draft


def script_args(**overrides: Any) -> argparse.Namespace:
    fields = {"skill": ""}
    fields.update(overrides)
    return argparse.Namespace(**fields)


def test_script_needs_a_skill_folder(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli._cmd_script(script_args()) == 2
    assert "give --skill" in capsys.readouterr().out


def test_script_says_why_it_could_not_load_or_script(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    import drishti.scripts as scripts
    import drishti.skills as skills

    def refuse(path: Any) -> Any:
        raise skills.SkillError("no SKILL.md")

    monkeypatch.setattr(skills, "load_skill", refuse)
    assert cli._cmd_script(script_args(skill=str(tmp_path))) == 1
    assert "could not load that skill: no SKILL.md" in capsys.readouterr().out

    skill = FakeSkill("draft", tmp_path / "draft", ["click 1 2"], ["draft"])
    monkeypatch.setattr(skills, "load_skill", lambda path: skill)
    monkeypatch.setattr(scripts, "load_replay", lambda skill: None)
    assert cli._cmd_script(script_args(skill=str(tmp_path))) == 1
    assert "has no replay.json" in capsys.readouterr().out

    monkeypatch.setattr(scripts, "load_replay", lambda skill: {"steps": []})
    monkeypatch.setattr(scripts, "write_script", lambda skill, replay: (_ for _ in ()).throw(ValueError("a gap has no value")))
    assert cli._cmd_script(script_args(skill=str(tmp_path))) == 1
    assert "not scripted: a gap has no value" in capsys.readouterr().out


def test_script_writes_the_file_and_says_how_to_run_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    import drishti.scripts as scripts
    import drishti.skills as skills

    skill = FakeSkill("draft", tmp_path / "draft", ["click 1 2"], ["draft"])
    monkeypatch.setattr(skills, "load_skill", lambda path: skill)
    monkeypatch.setattr(scripts, "load_replay", lambda skill: {"steps": []})
    monkeypatch.setattr(scripts, "write_script", lambda skill, replay: tmp_path / "draft" / "run.py")
    assert cli._cmd_script(script_args(skill=str(tmp_path))) == 0
    out = capsys.readouterr().out
    assert f"wrote {tmp_path / 'draft' / 'run.py'}" in out
    assert "run it with: python" in out


def draft_args(**overrides: Any) -> argparse.Namespace:
    fields = {"url": "", "name": "", "app": "", "root": "", "when": "", "headed": False}
    fields.update(overrides)
    return argparse.Namespace(**fields)


def test_draft_needs_a_url_and_a_name(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli._cmd_draft(draft_args()) == 2
    assert "give --url and --name" in capsys.readouterr().out


def test_draft_with_no_browser_says_so(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import drishti.browser.cdp as cdp

    monkeypatch.setattr(cdp, "open_page", lambda url, headless=True: (_ for _ in ()).throw(cdp.BrowserUnavailable("none")))
    assert cli._cmd_draft(draft_args(url="https://x.test", name="draft")) == 1
    assert "no browser to read: none" in capsys.readouterr().out


def test_a_drafted_skill_is_written_as_a_draft(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    import drishti.browser.cdp as cdp
    import drishti.drafting as drafting

    page, chrome = FakePage(), FakeChrome()
    monkeypatch.setattr(cdp, "open_page", lambda url, headless=True: (chrome, page))

    class Found:
        def render(self) -> str:
            return "what the page offers"

    monkeypatch.setattr(drafting, "inspect", lambda els, app="", source="": Found())
    written: list[Any] = []
    monkeypatch.setattr(
        drafting,
        "draft_skill",
        lambda found, path, name="", when=(): written.append((path, name, when)) or FakeSkill(name, path, ["click 1 2"], when),
    )
    code = cli._cmd_draft(draft_args(url="https://x.test", name="draft", root=str(tmp_path), when="draft, write"))
    out = capsys.readouterr().out
    assert code == 0
    assert "what the page offers" in out
    assert "drafted draft at" in out and "a draft: it runs in review" in out
    assert written[0][1] == "draft" and written[0][2] == ["draft", "write"]
    assert page.closed and chrome.closed


# ------------------------------------------------------------------- the media


class FakeState:
    def line(self) -> str:
        return "nothing playing"

    def playing(self) -> bool:
        return False


def media_args(**overrides: Any) -> argparse.Namespace:
    fields = {"text": "", "keys": False}
    fields.update(overrides)
    return argparse.Namespace(**fields)


def media_module(monkeypatch: pytest.MonkeyPatch, *, command: Any = None, count: int = 1) -> Any:
    import drishti.media as media

    monkeypatch.setattr(media, "WindowsSession", lambda: type("S", (), {"now_playing": lambda self: FakeState()})())
    monkeypatch.setattr(media, "parse", lambda text, language="": command)
    monkeypatch.setattr(media, "press_count", lambda action, state: count)
    return media


def test_media_with_no_instruction_says_what_is_playing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    media_module(monkeypatch)
    assert cli._cmd_media(media_args()) == 0
    assert "nothing playing" in capsys.readouterr().out


def test_an_instruction_that_is_not_about_media_is_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    media_module(monkeypatch, command=None)
    assert cli._cmd_media(media_args(text="open Spotify")) == 2
    assert "not a media instruction" in capsys.readouterr().out


def test_a_media_command_without_keys_says_what_it_would_press(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    command = type("C", (), {"action": "pause", "app": "", "query": ""})()
    media_module(monkeypatch, command=command, count=1)
    assert cli._cmd_media(media_args(text="pause")) == 0
    out = capsys.readouterr().out
    assert "would press pause 1 time(s)" in out
    assert "nothing pressed: pass --keys to send it" in out


def test_asking_what_is_playing_is_the_same_as_no_instruction(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    command = type("C", (), {"action": "now", "app": "", "query": ""})()
    media_module(monkeypatch, command=command)
    assert cli._cmd_media(media_args(text="what is playing")) == 0
    assert "nothing playing" in capsys.readouterr().out


def test_asking_for_a_track_says_what_it_would_search_for(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    command = type("C", (), {"action": "play_track", "app": "Spotify", "query": "Kesariya"})()
    media_module(monkeypatch, command=command)
    assert cli._cmd_media(media_args(text="play Kesariya on Spotify")) == 0
    out = capsys.readouterr().out
    assert "would search in Spotify for 'Kesariya'" in out


def test_with_keys_the_router_runs_and_its_answer_is_printed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    media = media_module(monkeypatch, command=type("C", (), {"action": "pause", "app": "", "query": ""})())
    # The CLI builds the same router the session does (`router_for`), so the fast
    # path is what --keys exercises; the stub stands in for that whole router.
    monkeypatch.setattr(
        media, "router_for", lambda: type("R", (), {"run": lambda self, c: type("X", (), {"said": "paused it", "ok": True})()})()
    )
    assert cli._cmd_media(media_args(text="pause", keys=True)) == 0
    assert "paused it" in capsys.readouterr().out


def test_a_media_command_that_failed_returns_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    media = media_module(monkeypatch, command=type("C", (), {"action": "pause", "app": "", "query": ""})())
    monkeypatch.setattr(
        media, "router_for", lambda: type("R", (), {"run": lambda self, c: type("X", (), {"said": "nothing is playing", "ok": False})()})()
    )
    assert cli._cmd_media(media_args(text="pause", keys=True)) == 1
    assert "nothing is playing" in capsys.readouterr().out


# ------------------------------------------------------------------ the client


class FakeReport(ClientReport):
    """A real report with made-up contents.

    It used to be a duck-typed stand-in, which meant the exit-code rule could be
    re-implemented here and drift from the one the client ships. It inherits the
    real class now, so `ended_cleanly` and `exit_code` are the shipped ones, and
    the default ending is a real ending rather than the word "cleanly".
    """

    def __init__(self, **kw: Any) -> None:
        super().__init__(
            url=kw.get("url", "ws://127.0.0.1:8765/v1/session"),
            session=kw.get("session", {"id": "s1"}),
            commands=kw.get("commands", []),
            said=kw.get("said", []),
            tasks=kw.get("tasks", []),
            errors=kw.get("errors", []),
            closed=kw.get("closed", "done"),
        )


def client_args(**overrides: Any) -> argparse.Namespace:
    fields = {
        "url": "ws://127.0.0.1:8765/v1/session",
        "mode": "dry-run",
        "utterance": "",
        "seconds": 1.0,
        "exit_when_done": False,
        "desktop": False,
        "ask": False,
        "frames": None,
        "json": False,
        "target_app": "",
    }
    fields.update(overrides)
    return argparse.Namespace(**fields)


def client_module(monkeypatch: pytest.MonkeyPatch, report: Any = None, *, run_error: Exception | None = None) -> list[Any]:
    import drishti.client.app as app
    import drishti.client.dispatch as dispatch

    made: list[Any] = []
    monkeypatch.setattr(dispatch, "Dispatcher", lambda actor=None, mode="dry-run": object())

    class Client:
        def __init__(self, url: str, **kw: Any) -> None:
            made.append((url, kw))
            self.url = url

        def modes(self) -> list[str]:
            return ["dry-run", "drive"]

        def capabilities(self) -> dict[str, Any]:
            return {"frames": True}

        async def run(self) -> Any:
            if run_error is not None:
                raise run_error
            return report

    monkeypatch.setattr(app, "Client", Client)
    return made


def test_the_client_prints_what_the_session_did(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    report = FakeReport(
        commands=[{"ok": True, "line": "click 1 2", "did": "clicked", "error": ""}],
        tasks=[{"state": "done", "title": "open notes"}],
        errors=["one model call timed out"],
    )
    made = client_module(monkeypatch, report)
    # The brain reported an error, so the run is not a success even though it
    # ended on its own terms: the exit code says so on this path as well as --json.
    assert cli._cmd_client(client_args()) == 1
    out = capsys.readouterr().out
    assert "connected to ws://127.0.0.1:8765/v1/session" in out
    assert "offering modes: dry-run, drive" in out
    assert "lines carried out: 1" in out
    assert "  ok: click 1 2 -> clicked" in out
    assert "  done: open notes" in out
    assert "the brain reported: one model call timed out" in out
    assert "session closed: done" in out
    assert "approve" not in made[0][1], "no client is constructed able to approve by itself"


def test_a_refused_command_makes_the_client_exit_nonzero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    report = FakeReport(commands=[{"ok": False, "line": "open x", "did": "", "error": "not allowed"}])
    client_module(monkeypatch, report)
    assert cli._cmd_client(client_args(ask=True)) == 1
    assert "  refused: open x -> not allowed" in capsys.readouterr().out


def test_the_client_json_is_one_object(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client_module(monkeypatch, FakeReport())
    assert cli._cmd_client(client_args(json=True)) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["url"] == "ws://127.0.0.1:8765/v1/session"
    assert payload["modes"] == ["dry-run", "drive"]
    assert payload["closed"] == "done"


def test_a_client_session_that_ends_early_is_a_line_not_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client_module(monkeypatch, None, run_error=RuntimeError("the brain went away"))
    assert cli._cmd_client(client_args()) == 1
    assert "the session ended early: RuntimeError: the brain went away" in capsys.readouterr().out


def test_a_desktop_that_cannot_be_driven_still_runs_a_dry_run_session(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Asking for the desktop where there is none is not a refusal to start.

    It used to print "cannot drive this desktop" and exit 1, which made a laptop
    with no desktop session unusable. The client now starts, offers dry-run only,
    and open() names the mode it cannot offer.
    """
    import drishti.client.dispatch as dispatch

    client_module(monkeypatch, FakeReport())
    monkeypatch.setattr(dispatch, "desktop_actor", lambda platform=None: None)
    assert cli._cmd_client(client_args(desktop=True)) == 0
    assert "connected to ws://127.0.0.1:8765/v1/session" in capsys.readouterr().out


def test_drive_asks_for_the_desktop_without_the_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    """`--mode drive` used to need --desktop as well, and refused to open without it."""
    import drishti.client.dispatch as dispatch

    asked: list[Any] = []
    client_module(monkeypatch, FakeReport())
    monkeypatch.setattr(dispatch, "desktop_actor", lambda platform=None: asked.append(platform) or object())
    assert cli._cmd_client(client_args(mode="drive")) == 0
    assert asked, "drive mode has to ask for an actor"


def test_a_report_with_nothing_in_it_still_says_the_session_closed(capsys: pytest.CaptureFixture[str]) -> None:
    cli._print_client_report(FakeReport(closed=""), type("C", (), {"modes": lambda self: []})())
    out = capsys.readouterr().out
    assert "offering modes: none" in out
    assert "session closed: still open" in out
    assert "lines carried out" not in out


# ------------------------------------------------------------------ the record


def record_args(**overrides: Any) -> argparse.Namespace:
    fields = {"events": "", "folder": "", "tree": "", "name": "", "when": "", "app": ""}
    fields.update(overrides)
    return argparse.Namespace(**fields)


def test_record_needs_both_an_event_log_and_a_folder(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli._cmd_record(record_args()) == 2
    assert "give --events" in capsys.readouterr().out
    assert cli._cmd_record(record_args(events="e.json")) == 2
    assert "give --folder" in capsys.readouterr().out


def test_a_tree_that_cannot_be_read_is_a_line(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    tree = tmp_path / "tree.json"
    tree.write_text("{not json", encoding="utf-8")
    assert cli._cmd_record(record_args(events="e.json", folder=str(tmp_path), tree=str(tree))) == 1
    assert f"could not read {tree}" in capsys.readouterr().out


def test_a_recorded_log_becomes_a_replay_with_its_notes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    import drishti.recorder as recorder

    events = tmp_path / "events.json"
    events.write_text(json.dumps({"events": [{"kind": "click"}]}), encoding="utf-8")

    class Recorder:
        def __init__(self) -> None:
            self.notes = ["a step was dropped: its target moved"]
            self.recording = type("R", (), {"steps": [1, 2]})()

        def save(self, folder: str) -> Path:
            return Path(folder) / "replay.json"

    captured: dict[str, Any] = {}

    def record_events(evts: Any, **kw: Any) -> Recorder:
        captured["events"] = evts
        captured["kw"] = kw
        return Recorder()

    monkeypatch.setattr(recorder, "record_events", record_events)
    code = cli._cmd_record(record_args(events=str(events), folder=str(tmp_path), when="draft, write", app="Mail"))
    out = capsys.readouterr().out
    assert code == 0
    assert f"wrote {tmp_path / 'replay.json'} with 2 step(s)" in out
    assert "  note: a step was dropped: its target moved" in out
    assert captured["events"] == [{"kind": "click"}]
    assert captured["kw"]["when"] == ("draft", "write")
    assert captured["kw"]["app"] == "Mail"


def test_a_log_that_cannot_be_recorded_is_a_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    import drishti.recorder as recorder

    events = tmp_path / "events.json"
    events.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(
        recorder, "record_events", lambda *a, **k: (_ for _ in ()).throw(recorder.RecordError("nothing to record"))
    )
    assert cli._cmd_record(record_args(events=str(events), folder=str(tmp_path))) == 1
    assert "could not record: nothing to record" in capsys.readouterr().out
