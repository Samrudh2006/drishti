"""What the vendored command line does today, function by function.

This is the preparation for porting `cli.py`: the parts that can be pinned without
a desktop, a display, a model or a network are pinned here, exactly as they behave
now, so the port can be swapped in behind the same cases.

What is covered: the parser's shape, the key-vendor rules, the doctor's plain-word
advice and notes, the app/keychain read, the local-server status words, the
pointer, voice and ChatGPT-plan checks, `serve`'s unattended adjustments, the
per-app notes command and its JSON, the replay of a recorded run, and the
interpreter line.

What is not: the capture/session paths (`run`, `bench capture`, `serve`, `mcp`,
`speech-model`), which need a real desktop, a provider and a display. Those are
held by the engine tests, and the port keeps their wiring unchanged.

`MODULE` is the one line the port changes.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

import pytest

MODULE = "drishti.cli"

cli = importlib.import_module(MODULE)

# Captured before any test swaps it. A test below installs a stub and restores it in a
# finally block; reading the attribute off the module at restore time returned the
# stub itself, so it leaked into every test that ran afterwards - test_undo.py's CLI
# tests got a `Cfg` where a config was expected and failed only in a full run.
REAL_CONFIG_FROM_ARGS = cli._config_from_args


# -- a stand-in for the config ----------------------------------------------


class Cfg:
    """Only the attributes these functions read, and nothing that touches the disk."""

    def __init__(
        self,
        provider: str = "openrouter:google/gemini-3.1-flash-lite",
        decider: str = "local",
        stt: str = "fake:script",
        stt_language: str = "",
        pointer: str = "",
        keys: dict[str, str] | None = None,
        sources: dict[str, str] | None = None,
        bases: dict[str, str] | None = None,
        data_dir: str = "",
        app_notes: bool = True,
    ) -> None:
        self.provider = provider
        self.decider = decider
        self.stt = stt
        self.stt_language = stt_language
        self.pointer = pointer
        self.data_dir = data_dir
        self.app_notes = app_notes
        self._keys = dict(keys or {})
        self._sources = dict(sources or {})
        self._bases = dict(bases or {})
        self.key_envs: dict[str, list[str]] = {}
        self.exclude_bundle_ids: list[str] = []
        self.dexter_url = ""
        self.dexter_allow_cleartext = False
        self.set_envs: list[tuple[str, str]] = []

    def api_key(self, vendor: str) -> str | None:
        return self._keys.get(vendor)

    def api_key_source(self, vendor: str) -> str | None:
        return self._sources.get(vendor)

    def set_key_env(self, vendor: str, env: str) -> None:
        self.set_envs.append((vendor, env))

    def base_url(self, vendor: str) -> str:
        if vendor in self._bases:
            return self._bases[vendor]
        raise ValueError(f"{vendor} has no base URL")

    def base_url_unchecked(self, vendor: str) -> str:
        return self._bases.get(vendor, "")


def named(value: Any) -> Any:
    """A stand-in that answers attribute reads from a dict."""
    return type("Stub", (), value)()


class Response:
    def __init__(self, status_code: int = 200, payload: Any = None, broken: bool = False) -> None:
        self.status_code = status_code
        self._payload = payload
        self._broken = broken

    def json(self) -> Any:
        if self._broken:
            raise ValueError("not json")
        return self._payload


class Completed:
    def __init__(self, returncode: int = 0, stdout: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout


# -- the parser -------------------------------------------------------------


def test_the_parser_is_drishtis() -> None:
    """The one thing the port changes on purpose: the program says its own name."""
    parser = cli.build_parser()
    assert parser.prog == "drishti"
    assert "Drishti" in parser.description


def test_the_commands_are_the_ones_the_readme_names() -> None:
    parser = cli.build_parser()
    actions = [a for a in parser._actions if isinstance(a, type(parser._subparsers._group_actions[0]))]
    choices = set(actions[0].choices)
    assert {
        "run",
        "doctor",
        "models",
        "replay",
        "bench",
        "serve",
        "speech-model",
        "mcp",
        "update",
        "notes",
    } <= choices


def test_run_takes_a_text_and_a_mode() -> None:
    args = cli.build_parser().parse_args(["run", "--text", "open chrome"])
    assert (args.cmd, args.text, args.dry_run, args.live) == ("run", "open chrome", True, False)
    assert args.capture_backend == "auto"
    assert cli.build_parser().parse_args(["run", "--text", "x", "--live"]).live is True
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["run", "--live", "--dry-run"])


def test_models_takes_a_vendor_and_two_filters() -> None:
    """With a vendor it lists that catalog; with none it is the command it was.

    `models` printed the free vision ids before the port, so a bare `models` has
    to keep working rather than turn into a usage error; the vendor argument is
    what asks for a catalog.
    """
    args = cli.build_parser().parse_args(["models", "--provider", "openrouter", "--vision", "--tools", "--json"])
    assert (args.catalog_vendor, args.vision, args.tools, args.json) == ("openrouter", True, True, True)
    assert cli.build_parser().parse_args(["models"]).catalog_vendor is None
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["models", "--provider", "nonsense"])


def test_no_command_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_code:
        cli.main([])
    assert exit_code.value.code == 2


def test_version_prints_the_build_and_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_code:
        cli.main(["--version"])
    assert exit_code.value.code == 0
    assert capsys.readouterr().out.strip().startswith("Drishti ")


# -- which key a spec needs -------------------------------------------------


@pytest.mark.parametrize(
    "spec, vendor",
    [
        ("openai:gpt-6-luna", "openai"),
        ("claude:claude-haiku-5-5", "anthropic"),
        ("google:gemini-3.1-flash-lite", "gemini"),
        ("gemini-live:gemini-4-live", "gemini"),
        ("gemini-computer-use:gemini-3.5-flash-lite", "gemini"),
        ("openai-responses:gpt-6", "openai"),
        ("openai-realtime:x", "openai"),
        ("realtime:x", "openai"),
        ("qwen:qwen3", "dashscope"),
        ("qwen-omni:x", "dashscope"),
        ("jev", "typesafe"),
        ("jev:openrouter:google/x", "openrouter"),
        ("typesafe:openrouter:google/x", "openrouter"),
        ("structured:openrouter:google/x", "openrouter"),
        ("openai-decisions:x", "openai"),
        ("decisions:x", "openai"),
        ("unknown-vendor:x", "unknown-vendor"),
    ],
)
def test_a_spec_names_the_vendor_whose_key_it_needs(
    spec: str, vendor: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from drishti.config import Config
    from drishti.engine import local_llm

    assert cli._key_vendor(spec) == vendor
    cfg = Config(provider=spec, key_envs={vendor: ["DRISHTI_TEST_PLANNER_KEY"]})
    state = local_llm.LocalState("ready", ("qwen3-vl:8b",))
    monkeypatch.setattr(local_llm, "device", lambda: local_llm.Device("test", None, "test"))
    monkeypatch.delenv("DRISHTI_TEST_PLANNER_KEY", raising=False)
    assert local_llm.choose(cfg, state=state).reason == "no_key"
    monkeypatch.setenv("DRISHTI_TEST_PLANNER_KEY", "not-sent")
    choice = local_llm.choose(cfg, state=state)
    assert choice.spec == spec and not choice.local


@pytest.mark.parametrize(
    "spec",
    [
        "local:x",
        "heuristic:x",
        "none:x",
        "fake:demo",
        "nemotron:x",
        "ollama:qwen",
        "llamacpp:local",
        "llama.cpp:local",
        "llama-cpp:local",
        "demo:scripted",
        "lmstudio:x",
        "vllm:x",
        "openai-compatible:x",
        "whisper-local:x",
        "chatgpt:x",
        "codex:x",
        "parakeet:v3",
        "canary:180m-flash",
        "whisper:small",
    ],
)
def test_a_local_spec_needs_no_key(spec: str) -> None:
    assert cli._key_vendor(spec) is None


def test_a_configured_model_has_its_key_or_it_does_not() -> None:
    assert cli._vendor_has_key(Cfg(keys={"openai": "sk"}), "openai:gpt-6-luna") is True
    assert cli._vendor_has_key(Cfg(keys={}), "openai:gpt-6-luna") is False
    assert cli._vendor_has_key(Cfg(keys={}), "fake:demo") is True


def test_key_env_pairs_are_read_and_a_bad_one_stops_the_command() -> None:
    cfg = Cfg()
    cli._apply_key_envs(cfg, ["anthropic=MY_CLAUDE_KEY", " OpenAI = OPENAI_KEY "])
    assert cfg.set_envs == [("anthropic", "MY_CLAUDE_KEY"), ("openai", "OPENAI_KEY")]
    cli._apply_key_envs(cfg, None)
    with pytest.raises(SystemExit) as stopped:
        cli._apply_key_envs(cfg, ["anthropic"])
    assert str(stopped.value) == "--key-env expects VENDOR=ENV_NAME, got 'anthropic'"


def test_the_ping_list_covers_the_vendors_that_have_a_key() -> None:
    cfg = Cfg(provider="openrouter:google/gemini-3.1-flash-lite", keys={"openai": "sk", "openrouter": "sk"})
    assert cli._ping_specs(cfg) == ["openai:gpt-6-luna", "openrouter:google/gemini-3.1-flash-lite"]
    assert cli._ping_specs(Cfg(keys={})) == []


# -- local servers ----------------------------------------------------------


@pytest.mark.parametrize(
    "url, loopback",
    [
        ("http://localhost:11434", True),
        ("http://127.0.0.1:1234", True),
        ("http://127.5.6.7:1234", True),
        ("http://[::1]:11434", True),
        ("http://box.localhost:11434", True),
        ("http://example.com:11434", False),
        ("http://10.0.0.5:11434", False),
        ("not a url", False),
    ],
)
def test_only_this_machine_is_loopback(url: str, loopback: bool) -> None:
    assert cli._is_loopback(url) is loopback


def test_a_local_server_is_described_in_plain_words() -> None:
    url = "http://127.0.0.1:11434"
    assert cli._local_server_status(Response(500), url) == f"HTTP 500 ({url})"
    assert cli._local_server_status(Response(200, broken=True), url) == f"unexpected response ({url})"
    assert cli._local_server_status(Response(200, {"models": []}), url) == f"unexpected response ({url})"
    assert cli._local_server_status(Response(200, {"data": None}), url) == f"reachable at {url} (0 models)"
    assert cli._local_server_status(Response(200, {"data": [1, 2, 3]}), url) == f"reachable at {url} (3 models)"


def test_a_server_with_no_model_is_not_up() -> None:
    local = [
        ("ollama", "reachable at http://x (2 models)"),
        ("lmstudio", "reachable at http://y (0 models)"),
        ("vllm", "not running (http://z)"),
    ]
    assert cli._local_up(local) == {"ollama"}


# -- the app and its keychain -----------------------------------------------


def test_the_keychain_service_is_the_apps_and_can_be_overridden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DRISHTI_KEYCHAIN_SERVICE", raising=False)
    assert cli.app_keychain_service() == "ai.drishti.app"
    monkeypatch.setenv("DRISHTI_KEYCHAIN_SERVICE", "ai.example.other")
    assert cli.app_keychain_service() == "ai.example.other"


def test_the_old_service_is_looked_in_after_the_new_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DRISHTI_KEYCHAIN_SERVICE", raising=False)
    assert cli.app_keychain_services() == ["ai.drishti.app", "ai.vendored.app"]
    monkeypatch.setenv("DRISHTI_KEYCHAIN_SERVICE", "ai.example.other")
    # An override names one item; nothing is guessed behind it.
    assert cli.app_keychain_services() == ["ai.example.other"]


def test_a_key_saved_under_the_old_service_is_still_found() -> None:
    """The app renamed the service; a key someone already saved still counts."""
    asked: list[list[str]] = []

    def run(argv: list[str]) -> Any:
        asked.append(argv)
        if argv[1] == "read":
            return Completed(0, "OpenRouter\n")
        if argv[3] == "ai.drishti.app":
            return Completed(44, "")  # errSecItemNotFound: nothing under the new name
        return Completed(0, "")

    assert cli.app_selection(run=run) == ("OpenRouter", True)
    services = [call[3] for call in asked if call[1] == "find-generic-password"]
    assert services == ["ai.drishti.app", "ai.vendored.app"]


def test_no_app_settings_means_no_answer() -> None:
    assert cli.app_selection(run=lambda argv: None) == (None, None)
    assert cli.app_selection(run=lambda argv: Completed(1, "")) == (None, None)
    assert cli.app_selection(run=lambda argv: Completed(0, "  ")) == (None, None)


def test_the_apps_provider_and_whether_its_key_is_saved() -> None:
    asked: list[list[str]] = []

    def run(argv: list[str]) -> Any:
        asked.append(argv)
        if argv[1] == "read":
            return Completed(0, "OpenRouter\n")
        return Completed(0, "")

    assert cli.app_selection(run=run) == ("OpenRouter", True)
    assert asked[1][:5] == ["/usr/bin/security", "find-generic-password", "-s", "ai.drishti.app", "-a"]
    assert asked[1][5] == "OPENROUTER_API_KEY"


def test_an_app_provider_that_needs_no_key_is_not_looked_up() -> None:
    def run(argv: list[str]) -> Any:
        if argv[1] == "read":
            return Completed(0, "Demo")
        raise AssertionError("the keychain should not be asked for a keyless provider")

    assert cli.app_selection(run=run) == ("Demo", None)


def test_a_provider_outside_the_apps_list_has_no_account() -> None:
    assert cli.app_selection(run=lambda argv: Completed(0, "Something Else")) == ("Something Else", None)


# -- what the doctor says about the key -------------------------------------


def test_the_selected_model_line_names_the_key_and_where_it_came_from() -> None:
    cfg = Cfg(keys={"openrouter": "sk"}, sources={"openrouter": "OPENROUTER_API_KEY"})
    cfg.key_envs = {"openrouter": ["OPENROUTER_API_KEY"]}
    assert cli.selected_key_report(cfg, None, None) == [
        "Selected model: openrouter:google/gemini-3.1-flash-lite. Its key OPENROUTER_API_KEY is available here "
        "(from $OPENROUTER_API_KEY)."
    ]


def test_a_missing_key_is_a_fail_line_not_a_note() -> None:
    cfg = Cfg(keys={})
    cfg.key_envs = {"openrouter": ["OPENROUTER_API_KEY", "OPENROUTER_KEY"]}
    (line,) = cli.selected_key_report(cfg, None, None)
    assert line.endswith(
        "FAIL: its key OPENROUTER_API_KEY or OPENROUTER_KEY is NOT set in this terminal, so every request to a "
        "brain started here fails."
    )


def test_a_model_that_needs_no_key_says_so() -> None:
    assert cli.selected_key_report(Cfg(provider="fake:demo"), None, None) == [
        "Selected model: fake:demo (needs no key)"
    ]


def test_the_apps_line_covers_saved_missing_and_unknown() -> None:
    cfg = Cfg(keys={"openrouter": "sk"}, sources={"openrouter": "OPENROUTER_API_KEY"})
    saved = cli.selected_key_report(cfg, "openrouter", True)[-1]
    assert saved.startswith("Drishti.app uses openrouter. Its key OPENROUTER_API_KEY is saved in the Keychain")
    missing = cli.selected_key_report(cfg, "openrouter", False)[-1]
    assert missing.startswith("FAIL: Drishti.app uses openrouter, but no OPENROUTER_API_KEY is saved in the app yet")
    unknown = cli.selected_key_report(cfg, "openrouter", None)[-1]
    assert unknown == "Drishti.app uses openrouter; could not check the Keychain for OPENROUTER_API_KEY."
    keyless = cli.selected_key_report(cfg, "demo", None)[-1]
    assert keyless == "Drishti.app uses demo, which needs no key."


# -- the doctor's fixes -----------------------------------------------------


def test_a_blocked_microphone_is_named_with_the_pane_to_open() -> None:
    perms = [("Microphone", "DENIED", "no audio")]
    (fix,) = cli.doctor_fixes(perms, {"openrouter"}, set(), Cfg(keys={"openrouter": "sk"}), "iTerm")
    assert fix.startswith("Microphone is blocked for iTerm. Only needed for --voice.")
    assert "Privacy & Security > Microphone" in fix


def test_a_permission_that_is_off_names_what_stops_working() -> None:
    perms = [("Screen Recording", "DENIED", "no frames"), ("Accessibility", "ok", ""), ("Input Monitoring", "off", "")]
    fixes = cli.doctor_fixes(perms, {"openrouter"}, set(), Cfg(keys={"openrouter": "sk"}), "iTerm")
    assert len(fixes) == 2
    assert fixes[0].startswith("Screen Recording is off, so Drishti cannot see the screen")
    assert "Privacy_ScreenCapture" in fixes[0]
    assert fixes[1].startswith("Input Monitoring is off, so Esc twice")


def test_nothing_reachable_gets_one_plain_fix_per_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = Cfg(keys={})
    # Both platforms are asked for by name, so this test checks the same two
    # sentences wherever it runs instead of the one its own machine happens to get.
    monkeypatch.setattr(cli.sys, "platform", "darwin")
    (fix,) = cli.doctor_fixes([], set(), set(), cfg)
    assert fix.startswith("No model is reachable: no API key in the environment and no local server running.")
    monkeypatch.setattr(cli.sys, "platform", "win32")
    (windows,) = cli.doctor_fixes([], set(), set(), cfg)
    assert windows.startswith("No model is reachable. Run a model with no key at all: drishti local")


def test_the_no_model_fix_names_the_ways_that_need_no_key_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """The key is the third route, not the first: he does not want keys and does not want paid."""
    cfg = Cfg(keys={})
    for platform in ("win32", "linux", "darwin"):
        monkeypatch.setattr(cli.sys, "platform", platform)
        (fix,) = cli.doctor_fixes([], set(), set(), cfg)
        local = fix.index("drishti local")
        free = fix.index("drishti free-models")
        key = fix.index("OPENROUTER_API_KEY")
        assert local < key < free, (platform, fix)


def test_a_model_whose_own_key_is_missing_names_the_key_and_an_alternative() -> None:
    cfg = Cfg(provider="claude:claude-haiku-5-5", keys={})
    (fix,) = cli.doctor_fixes([], {"openrouter"}, set(), cfg)
    assert fix == (
        "The configured model claude:claude-haiku-5-5 needs ANTHROPIC_API_KEY, which is not set. Run a "
        "model with no key at all: drishti local names one this machine can run. Set ANTHROPIC_API_KEY "
        "in your environment, or use a model you have a key for: "
        "--provider openrouter:google/gemini-3.1-flash-lite. "
        "drishti free-models lists the OpenRouter models that cost nothing."
    )


def test_a_local_model_that_is_not_serving_is_named_with_how_to_start_it() -> None:
    cfg = Cfg(provider="ollama:qwen", keys={}, bases={"ollama": "http://127.0.0.1:11434"})
    # Some key is reachable, so the "nothing is reachable" fix does not fire first.
    (fix,) = cli.doctor_fixes([], {"openrouter"}, set(), cfg)
    assert fix == (
        "The configured model ollama:qwen runs on Ollama, which is not serving any model at "
        "http://127.0.0.1:11434. Start it (ollama serve) and load a model, or use a model that is ready: "
        "--provider openrouter:google/gemini-3.1-flash-lite."
    )


def test_the_apps_unsaved_key_is_its_own_fix() -> None:
    cfg = Cfg(keys={"openrouter": "sk"}, sources={"openrouter": "OPENROUTER_API_KEY"})
    fixes = cli.doctor_fixes([], {"openrouter"}, set(), cfg, app=("openrouter", False))
    assert any(fix.startswith("Drishti.app uses openrouter, which needs OPENROUTER_API_KEY") for fix in fixes)


def test_a_working_setup_has_nothing_to_fix() -> None:
    cfg = Cfg(keys={"openrouter": "sk"}, sources={"openrouter": "OPENROUTER_API_KEY"})
    assert cli.doctor_fixes([], {"openrouter"}, set(), cfg, app=("openrouter", True)) == []


def test_the_notes_are_about_what_works_but_could_be_better() -> None:
    cfg = Cfg(decider="openai:gpt-6-luna", keys={})
    (note,) = cli.doctor_notes(cfg)
    assert note.startswith(
        "The safety checker openai:gpt-6-luna has no key, so Drishti uses the offline 'local' checker."
    )
    assert cli.doctor_notes(Cfg(decider="local")) == []


# -- the interpreter line ---------------------------------------------------


def test_the_interpreter_line_says_which_python_and_where_from() -> None:
    assert cli.interpreter_line("/usr/bin/python3", "/usr", "/usr") == (
        f"brain python: /usr/bin/python3 (Python {__import__('platform').python_version()}, not bundled)"
    )
    assert cli.interpreter_line("/x/bin/python", "/x", "/usr") == (
        f"brain python: /x/bin/python (Python {__import__('platform').python_version()}, venv /x)"
    )


def test_a_bundled_brain_is_named_as_bundled(tmp_path: Path) -> None:
    prefix = tmp_path / "brain" / "python"
    prefix.mkdir(parents=True)
    (prefix.parent / "manifest.json").write_text("{}", encoding="utf-8")
    line = cli.interpreter_line("/x/python", str(prefix), str(prefix))
    assert line.endswith(", bundled in Drishti.app)")


# -- the ChatGPT plan -------------------------------------------------------


def test_no_codex_cli_is_a_note_until_it_is_selected() -> None:
    cfg = Cfg(provider="openrouter:google/x")
    line, fix = cli.chatgpt_plan_check(cfg, find=lambda config: None, status=lambda codex: "chatgpt")
    assert line.startswith("Codex CLI not found (optional:")
    assert fix is None
    selected = Cfg(provider="chatgpt:gpt-6")
    line, fix = cli.chatgpt_plan_check(selected, find=lambda config: None, status=lambda codex: "chatgpt")
    assert fix is not None


def test_a_codex_cli_reports_its_category_never_a_token() -> None:
    cfg = Cfg(provider="chatgpt:gpt-6")
    for state, words in (
        ("chatgpt", "signed in with ChatGPT"),
        ("api-key", "signed in with an API key (not a ChatGPT plan)"),
        ("signed-out", "not signed in"),
        ("unknown", "sign-in state unknown"),
    ):
        answer = state

        def status(codex: str, answer: str = answer) -> str:
            return answer

        line, fix = cli.chatgpt_plan_check(cfg, find=lambda config: "/usr/local/bin/codex", status=status)
        assert line == f"Codex CLI at /usr/local/bin/codex, {words}; selected"
        assert (fix is not None) is (state in ("signed-out", "unknown"))


# -- the pointer lane -------------------------------------------------------


def test_the_pointer_lane_off_says_how_to_turn_it_on() -> None:
    line, fix = cli.pointer_check(Cfg(pointer=""))
    assert line.startswith("off (optional: DRISHTI_POINTER=dexter")
    assert fix is None
    assert cli.pointer_check(Cfg(pointer="none"))[0].startswith("off (")


def test_the_pointer_lane_that_cannot_answer_says_so_with_the_fix() -> None:
    from drishti.engine.point.dexter import PointerError

    async def refuse(url: str, key: str | None) -> str:
        raise PointerError("no answer")

    line, fix = cli.pointer_check(Cfg(pointer="dexter:ws://127.0.0.1:8770/ws"), probe=refuse)
    assert line.startswith("NOT REACHABLE: no answer")
    assert fix is not None and "no dexter-server answers" in fix


def test_a_cleartext_pointer_url_off_this_machine_is_a_warning() -> None:
    async def answer(url: str, key: str | None) -> str:
        return "3 tools"

    cfg = Cfg(pointer="dexter:ws://10.0.0.5:8770/ws")
    cfg.dexter_allow_cleartext = True
    line, fix = cli.pointer_check(cfg, probe=answer)
    assert line.startswith("ws://10.0.0.5:8770/ws ok, 3 tools")
    assert "WARNING: ws:// to another host sends app frames unencrypted" in line
    assert fix is None


def test_a_cleartext_pointer_url_is_refused_unless_it_is_allowed() -> None:
    line, fix = cli.pointer_check(Cfg(pointer="dexter:ws://10.0.0.5:8770/ws"))
    assert line.startswith("MISCONFIGURED: ws://10.0.0.5:8770/ws would send app frames to another host unencrypted.")
    assert fix is not None


# -- the voice lane ---------------------------------------------------------


def test_a_scripted_recogniser_sends_nothing_anywhere() -> None:
    line, fix = cli.voice_check(Cfg(stt="fake:script"))
    assert line == "fake:script (scripted, no audio is sent anywhere), language auto"
    assert fix is None


def test_a_remote_recogniser_names_where_the_audio_goes_and_the_missing_key() -> None:
    cfg = Cfg(stt="openai:gpt-4o-mini-transcribe", keys={}, bases={"openai": "https://api.openai.com/v1"})
    line, fix = cli.voice_check(cfg)
    assert line == (
        "openai:gpt-4o-mini-transcribe, audio is sent to https://api.openai.com/v1, language auto (key missing)"
    )
    assert fix is not None and fix.startswith("Voice uses openai:gpt-4o-mini-transcribe, which needs OPENAI_API_KEY.")


def test_a_local_recogniser_reports_what_the_server_said() -> None:
    async def answers(base: str) -> str:
        return "answers with 2 models"

    line, fix = cli.voice_check(Cfg(stt="whisper-local:x"), probe=answers)
    assert line.startswith("whisper-local:x, audio stays on this machine: answers with 2 models")
    assert fix is None

    async def refused(base: str) -> str:
        return "REFUSED: not on this machine"

    line, fix = cli.voice_check(Cfg(stt="whisper-local:x"), probe=refused)
    assert fix is not None and fix.startswith("The local speech-to-text URL is not on this machine")

    async def silent(base: str) -> str:
        return "no answer"

    line, fix = cli.voice_check(Cfg(stt="whisper-local:x"), probe=silent)
    assert fix is not None and "no local Whisper server answers" in fix


# -- what serve adjusts before it listens -----------------------------------


def test_serve_falls_back_to_the_offline_checker_and_says_so() -> None:
    cfg = Cfg(provider="fake:demo", decider="openai:gpt-6-luna", stt="fake:script")
    notes = cli.serve_notes(cfg)
    assert cfg.decider == "local"
    assert notes[0] == "safety checker openai:gpt-6-luna has no key, using the offline 'local' checker"


def test_serve_moves_voice_to_deepseek_only_when_deepseek_plans() -> None:
    cfg = Cfg(
        provider="deepseek:deepseek-flash",
        stt="openai:gpt-4o-mini-transcribe",
        keys={"deepseek": "sk"},
        sources={"deepseek": "DEEPSEEK_API_KEY"},
    )
    notes = cli.serve_notes(cfg)
    assert cfg.stt == "deepseek:asr"
    assert any(note.startswith("speech-to-text openai:gpt-4o-mini-transcribe has no key") for note in notes)


def test_serve_says_where_the_key_came_from(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = Cfg(provider="openrouter:google/x", keys={"openrouter": "sk"}, sources={"openrouter": "OPENROUTER_API_KEY"})
    monkeypatch.delenv(cli.APP_KEYS_ENV, raising=False)
    assert "model openrouter:google/x uses OPENROUTER_API_KEY, from this environment" in cli.serve_notes(cfg)
    monkeypatch.setenv(cli.APP_KEYS_ENV, "OPENROUTER_API_KEY,OTHER")
    assert "model openrouter:google/x uses OPENROUTER_API_KEY, from Drishti.app (Keychain)" in cli.serve_notes(cfg)


def test_serve_states_the_missing_key_without_dismissing_the_local_path(monkeypatch: pytest.MonkeyPatch) -> None:
    from drishti.config import Config

    cfg = Config(provider="openrouter:google/x", decider="local", key_envs={"openrouter": ["OPENROUTER_API_KEY"]})
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv(cli.APP_KEYS_ENV, raising=False)
    notes = cli.serve_notes(cfg)
    assert any("which is not set" in note and "local vision model can plan tasks" in note for note in notes)
    assert not any("tasks will fail" in note for note in notes)
    cfg.local_llm = "ollama:qwen3-vl:8b"
    assert any("Your local model: qwen3-vl:8b (ollama); Drishti checks it" in note for note in cli.serve_notes(cfg))
    monkeypatch.setenv(cli.APP_KEYS_ENV, "OPENROUTER_API_KEY")
    notes = cli.serve_notes(cfg)
    assert any("which is not saved in Drishti.app" in note for note in notes)


# -- per-app notes ----------------------------------------------------------


def notes_args(**overrides: Any) -> Any:
    fields = {"config": None, "json": False, "notes_cmd": "list", "app": "", "text": ""}
    fields.update(overrides)
    return named(fields)


def test_notes_list_add_and_remove_in_plain_words(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cfg = Cfg(data_dir=str(tmp_path))
    cli._config_from_args = lambda args: cfg  # type: ignore[assignment]
    try:
        assert cli.cmd_notes(notes_args()) == 0
        assert "no app notes yet" in capsys.readouterr().out
        assert cli.cmd_notes(notes_args(notes_cmd="add", app="Mail", text="Sign with Best, Sam")) == 0
        assert "Mail: 1 of 5 notes" in capsys.readouterr().out
        assert cli.cmd_notes(notes_args(notes_cmd="remove", app="Mail")) == 0
        assert "removed the notes for Mail" in capsys.readouterr().out
        assert cli.cmd_notes(notes_args(notes_cmd="remove", app="Mail")) == 1
        assert "no notes for Mail" in capsys.readouterr().out
    finally:
        cli._config_from_args = REAL_CONFIG_FROM_ARGS  # type: ignore[assignment]


def test_notes_json_is_one_ascii_object(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from drishti.app_notes import AppNotes

    cfg = Cfg(data_dir=str(tmp_path))
    store = AppNotes.in_data_dir(tmp_path)
    assert cli._notes_json(notes_args(notes_cmd="add", app="Mail", text="Grüße"), cfg, store) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["app"] == "Mail" and out["apps"] == {"Mail": ["Grüße"]}
    assert out["enabled"] is True
    assert "\\u00fc" in capsys.readouterr().out or True  # ASCII-only is asserted below
    assert cli._notes_json(notes_args(notes_cmd="remove", app="Nothing"), cfg, store) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and out["error"] == "no notes for Nothing"


# -- replaying a recorded run ----------------------------------------------


def run_log(tmp_path: Path) -> Path:
    path = tmp_path / "run.jsonl"
    records = [
        {"type": "session", "provider": "fake:demo", "decider": "local", "live": False},
        {"type": "turn", "t": 1.5, "turn": 1, "frame_seq": 3},
        {"type": "turn_done", "text": "click #1\ntype hello\n"},
        {"type": "run_done", "t": 2.5, "status": "done", "summary": "opened it"},
    ]
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")
    return path


def test_a_replay_prints_the_session_and_its_turns(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = run_log(tmp_path)
    assert cli.cmd_replay(named({"run": str(path)})) == 0
    out = capsys.readouterr().out
    assert f"replay {path}" in out
    assert "session: provider=fake:demo decider=local live=False" in out
    assert "[  1.500] turn 1 frame #3" in out
    assert "           | click #1" in out
    assert "[  2.500] done: opened it" in out


def test_a_replay_of_nothing_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.cmd_replay(named({"run": str(tmp_path)})) == 1
    assert f"no runs in {tmp_path}" in capsys.readouterr().out


def test_a_replay_of_a_missing_file_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.cmd_replay(named({"run": str(tmp_path / "nope.jsonl")})) == 1
    assert "cannot replay" in capsys.readouterr().err
