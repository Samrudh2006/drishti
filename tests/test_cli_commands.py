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
    assert "id 1 main: origin (0,0) 1920x1080 pt @2x" in out, "the unit follows the brain's own OS"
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
    import io
    import threading

    killed: list[tuple[int, int]] = []
    monkeypatch.setattr(cli.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    started: list[Any] = []
    real_thread = threading.Thread

    class Watcher(real_thread):
        def start(self) -> None:
            started.append(self)

    monkeypatch.setattr(threading, "Thread", Watcher)
    cli.exit_with_app(stdin=io.BytesIO(b""))
    assert started, "the watcher is started"
    assert started[0].daemon is True
    assert started[0].name == "exit-with-app"
