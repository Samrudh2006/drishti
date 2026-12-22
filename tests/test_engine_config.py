"""What a caller of the config and catalog modules can feel, as they behave today.

The two modules are named once each, in CONFIG and CATALOG, and every reference
in this file goes through them. They were pointed at the vendored modules while
the port was written, so the same tests proved the port before the vendored
files went; the defaults now name ours, and an environment variable still
overrides them.

Nothing here is fixed or tidied. Where today's behaviour looks wrong the test
says so in its name or its comment, so a fix has to come with its own change to
this file.
"""

from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
from typing import Any

import httpx
import pytest

CONFIG = os.environ.get("DRISHTI_CONFIG_MODULE", "drishti.config")
CATALOG = os.environ.get("DRISHTI_CATALOG_MODULE", "drishti.catalog")


def cfg_mod() -> Any:
    return importlib.import_module(CONFIG)


def cat_mod() -> Any:
    return importlib.import_module(CATALOG)


# ----------------------------------------------------------------------- defaults


def test_the_defaults_a_fresh_config_has() -> None:
    c = cfg_mod().Config()
    assert c.provider == "openrouter:google/gemini-3.1-flash-lite"
    assert c.decider == "openai:gpt-6-luna"
    assert c.dry_run is True
    assert (c.max_edge, c.fps, c.jpeg_quality, c.ring_size) == (1280, 4.0, 70, 8)
    assert (c.change_threshold, c.heartbeat_s) == (1.5, 2.0)
    assert (c.max_turns, c.max_seconds, c.max_tokens, c.frames_per_turn) == (0, 120.0, 600, 1)
    assert c.coordinate_space == "auto"
    assert (c.risk_threshold, c.risk_timeout_s, c.risk_check) == (0.6, 2.5, "mutating")
    assert (c.risk_fast_path, c.confirmations) == (True, True)
    assert (c.pointer, c.dexter_url, c.pointer_max_seconds, c.pointer_max_presses) == ("", "", 20.0, 2)
    assert c.dexter_allow_cleartext is False
    assert c.stt == "openai:gpt-4o-mini-transcribe"
    assert (c.stt_language, c.stt_prompt, c.partial_every_s) == ("", "", 1.0)
    assert c.live_provider == "gemini-live:gemini-4-live"
    assert c.grounder == "gemini-computer-use:gemini-3.5-flash-lite"
    assert c.live_silence_ms == 300
    assert (c.codex_bin, c.codex_effort) == ("", "low")
    assert (c.ollama, c.reasoning_effort) == ({}, "")
    assert (c.runs_dir, c.log_sessions, c.app_notes) == ("runs", False, True)
    assert c.data_dir == str(Path.home() / ".drishti")
    assert c.exclude_bundle_ids == []


def test_two_configs_do_not_share_their_tables() -> None:
    first, second = cfg_mod().Config(), cfg_mod().Config()
    first.key_envs["newvendor"] = ["X_KEY"]
    first.base_urls["openai"] = "https://example.com/v1"
    first.exclude_bundle_ids.append("com.example.app")
    assert "newvendor" not in second.key_envs
    assert second.base_urls["openai"] == "https://api.openai.com/v1"
    assert second.exclude_bundle_ids == []


def test_the_key_env_names_and_base_urls_a_vendor_gets() -> None:
    mod = cfg_mod()
    assert mod.DEFAULT_KEY_ENVS["anthropic"] == ["ANTHROPIC_API_KEY", "CLAUDE_API_KEY"]
    assert mod.DEFAULT_KEY_ENVS["gemini"] == ["GEMINI_API_KEY", "GOOGLE_API_KEY"]
    assert mod.DEFAULT_BASE_URLS["ollama"] == "http://localhost:11434/v1"
    assert mod.DEFAULT_BASE_URLS["vercel"] == "https://ai-gateway.vercel.sh/v1"
    assert (mod.DEFAULT_MAX_TURNS, mod.DRIVE_MAX_TURNS) == (20, 30)


# ------------------------------------------------------------------- the settings


def test_a_key_is_read_from_the_environment_and_never_stored(monkeypatch: pytest.MonkeyPatch) -> None:
    # The value is shaped like a key and unlike a field name: the check at the end is
    # a substring search over the dumped config, so a value such as "first" would
    # collide with a setting named `model_first_token_s` and pass or fail for the
    # wrong reason.
    first, second = "sk-ant-first-VALUE-not-a-field", "sk-ant-second-VALUE-not-a-field"
    monkeypatch.setenv("ANTHROPIC_API_KEY", first)
    monkeypatch.setenv("CLAUDE_API_KEY", second)
    c = cfg_mod().Config()
    assert c.api_key("anthropic") == first
    assert c.api_key_source("anthropic") == "ANTHROPIC_API_KEY"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert c.api_key("anthropic") == second
    monkeypatch.delenv("CLAUDE_API_KEY")
    assert c.api_key("anthropic") is None
    assert c.api_key_source("anthropic") is None
    assert c.api_key("nobody") is None
    dumped = json.dumps(c.public_dict())
    assert first not in dumped and second not in dumped, "a key value reached the logged config"


def test_a_base_url_comes_from_the_environment_first_and_loses_its_trailing_slash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    c = cfg_mod().Config()
    monkeypatch.setenv("DRISHTI_OLLAMA_BASE_URL", "http://127.0.0.1:9999/v1//")
    assert c.base_url("ollama") == "http://127.0.0.1:9999/v1"
    assert c.base_url_unchecked("ollama") == "http://127.0.0.1:9999/v1"
    monkeypatch.delenv("DRISHTI_OLLAMA_BASE_URL")
    assert c.base_url("ollama") == "http://localhost:11434/v1"
    assert c.base_url("nobody") == ""
    monkeypatch.setenv("DRISHTI_VLLM_BASE_URL", "http://127.0.0.1:1/v1")
    assert c.base_url_unchecked("vllm") == "http://127.0.0.1:1/v1"


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://api.example.com/v1", "uses cleartext http:// to 'api.example.com'"),
        ("https://user:secret@api.example.com/v1", "must not contain credentials"),
        ("ftp://api.example.com/v1", "must be an http:// or https:// URL"),
        ("https://api.example.com:bad/v1", "is not a valid URL"),
    ],
)
def test_a_base_url_that_would_leak_a_key_or_a_screen_is_refused(
    url: str, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DRISHTI_ALLOW_CLEARTEXT_BASE_URL", raising=False)
    with pytest.raises(ValueError) as caught:
        cfg_mod().check_base_url("openai", url)
    assert message in str(caught.value)
    assert url not in str(caught.value), "the message must not echo a URL that may hold a credential"


def test_a_loopback_base_url_may_be_cleartext_and_a_public_one_may_with_a_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = cfg_mod()
    mod.check_base_url("ollama", "http://127.0.0.1:11434/v1")
    mod.check_base_url("ollama", "http://localhost:11434/v1")
    mod.check_base_url("openai", "https://api.example.com/v1")
    monkeypatch.setenv("DRISHTI_ALLOW_CLEARTEXT_BASE_URL", "1")
    mod.check_base_url("openai", "http://api.example.com/v1")


def test_ollama_thinking_is_off_unless_the_table_says_otherwise() -> None:
    c = cfg_mod().Config()
    assert c.ollama_think("qwen3-vl:8b") is False
    c.ollama["think"] = True
    assert c.ollama_think("qwen3-vl:8b") is True
    c.ollama["think"] = ["qwen3-vl:8b"]
    assert c.ollama_think("qwen3-vl:8b") is True
    assert c.ollama_think("other") is False


def test_a_key_env_chosen_later_goes_first_and_only_once() -> None:
    c = cfg_mod().Config()
    c.set_key_env("anthropic", "MY_ANTHROPIC_KEY")
    c.set_key_env("anthropic", "MY_ANTHROPIC_KEY")
    assert c.key_envs["anthropic"] == ["MY_ANTHROPIC_KEY", "ANTHROPIC_API_KEY", "CLAUDE_API_KEY"]
    c.set_key_env("anthropic", "CLAUDE_API_KEY")
    assert c.key_envs["anthropic"] == ["CLAUDE_API_KEY", "MY_ANTHROPIC_KEY", "ANTHROPIC_API_KEY"]


def test_drive_gets_more_turns_unless_the_user_set_a_number() -> None:
    c = cfg_mod().Config()
    assert c.turns_for("drive") == 30
    assert c.turns_for("background") == 20
    assert c.turns_for("dry-run") == 20
    c.max_turns = 3
    assert c.turns_for("drive") == 3


def test_a_spec_splits_at_the_first_colon() -> None:
    split = cfg_mod().split_spec
    assert split("openrouter:google/gemini-2.5-flash") == ("openrouter", "google/gemini-2.5-flash")
    assert split(" Ollama :qwen3-vl:8b ") == ("ollama", "qwen3-vl:8b")
    assert split("gemini") == ("gemini", "")
    assert split("") == ("", "")


# --------------------------------------------------------------- loopback and proxy


@pytest.mark.parametrize(
    ("host", "loopback"),
    [
        ("localhost", True),
        ("localhost.", True),
        ("LOCALHOST", True),
        ("127.0.0.1", True),
        ("[::1]", True),
        ("::1", True),
        ("::ffff:127.0.0.1", True),
        ("10.1.2.3", False),
        ("example.com", False),
        ("", False),
        (None, False),
    ],
)
def test_which_hosts_are_this_machine(host: str | None, loopback: bool) -> None:
    assert cfg_mod()._is_loopback(host) is loopback


def test_a_local_websocket_does_not_go_through_the_proxy() -> None:
    ws_proxy = cfg_mod().ws_proxy
    assert ws_proxy("ws://127.0.0.1:8178/v1") is None
    assert ws_proxy("wss://api.example.com/ws") is True


# ------------------------------------------------------------------ reading a file


def write_toml(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_a_config_file_sets_fields_and_its_keys_and_urls(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = write_toml(
        tmp_path / "config.toml",
        """
provider = "ollama:qwen3-vl:8b"
max-turns = 4
fps = 2
confirmations = false
exclude_bundle_ids = ["com.example.secret"]

[keys]
anthropic = "MY_KEY"

[base_urls]
openai = "https://gateway.example.com/v1"

[ollama]
think = ["qwen3-vl:8b"]
""",
    )
    monkeypatch.setenv("MY_KEY", "value")
    c = cfg_mod().load_config(path)
    assert (c.provider, c.max_turns, c.fps, c.confirmations) == ("ollama:qwen3-vl:8b", 4, 2.0, False)
    assert c.exclude_bundle_ids == ["com.example.secret"]
    assert c.key_envs["anthropic"][0] == "MY_KEY"
    assert c.api_key("anthropic") == "value"
    assert c.base_urls["openai"] == "https://gateway.example.com/v1"
    assert c.ollama == {"think": ["qwen3-vl:8b"]}


def test_a_quoted_number_is_refused_where_a_number_belongs(tmp_path: Path) -> None:
    path = write_toml(tmp_path / "config.toml", 'max_turns = "4"\n')
    with pytest.raises(cfg_mod().ConfigError) as caught:
        cfg_mod().load_config(path)
    assert "config 'max_turns' must be an integer, got '4'" in str(caught.value)


def test_a_file_that_cannot_be_read_says_which_file(tmp_path: Path) -> None:
    with pytest.raises(cfg_mod().ConfigError) as caught:
        cfg_mod().load_config(tmp_path / "missing.toml")
    assert str(caught.value).startswith(f"cannot read config {tmp_path / 'missing.toml'}: ")


def test_a_file_with_a_byte_order_mark_is_read(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_bytes("\ufeffmax_turns = 2\n".encode())
    assert cfg_mod().load_config(path).max_turns == 2


def test_an_unknown_key_in_the_ollama_table_is_refused(tmp_path: Path) -> None:
    path = write_toml(tmp_path / "config.toml", "[ollama]\nthink = true\nkeep_alive = 5\n")
    with pytest.raises(cfg_mod().ConfigError) as caught:
        cfg_mod().load_config(path)
    assert "config 'ollama' has unknown keys: keep_alive" in str(caught.value)


def test_an_unknown_key_at_the_top_is_refused(tmp_path: Path) -> None:
    """A top-level typo used to do nothing and say nothing, while [ollama]
    refused a key it did not know. Both refuse now."""
    path = write_toml(tmp_path / "config.toml", "max_turn = 4\nmax_tokns = 100\n")
    with pytest.raises(cfg_mod().ConfigError) as caught:
        cfg_mod().load_config(path)
    assert "config has unknown keys: max_tokns, max_turn" in str(caught.value)


def test_a_dashed_key_sets_the_field_with_an_underscore(tmp_path: Path) -> None:
    path = write_toml(tmp_path / "config.toml", "max-turns = 3\nmax-edge = 640\n")
    c = cfg_mod().load_config(path)
    assert (c.max_turns, c.max_edge) == (3, 640)


def test_the_variables_the_dead_table_named_still_set_their_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    """DRISHTI_ENVS was a second table that named six variables the loop over the
    fields had already read, so it was deleted rather than carried. The six still
    work, because each one is DRISHTI_<FIELD> like every other setting."""
    mod = cfg_mod()
    assert not hasattr(mod, "DRISHTI_ENVS")
    monkeypatch.setenv("DRISHTI_POINTER", "dexter")
    monkeypatch.setenv("DRISHTI_DEXTER_URL", "ws://127.0.0.1:8765/ws")
    monkeypatch.setenv("DRISHTI_POINTER_GUARD_BOX", "0,0,10,10")
    monkeypatch.setenv("DRISHTI_DEXTER_ALLOW_CLEARTEXT", "true")
    monkeypatch.setenv("DRISHTI_STT_PROMPT", "Drishti, ok")
    monkeypatch.setenv("DRISHTI_STT_LANGUAGE", "te")
    c = mod.load_config(None, {})
    assert (c.pointer, c.dexter_url, c.pointer_guard_box) == ("dexter", "ws://127.0.0.1:8765/ws", "0,0,10,10")
    assert (c.dexter_allow_cleartext, c.stt_prompt, c.stt_language) == (True, "Drishti, ok", "te")


def test_the_user_config_lives_where_the_platform_and_drishti_home_say(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The user's file sits next to the rest of Drishti's files, and DRISHTI_HOME
    moves it. It used to be ~/.config/drishti/config.toml on every platform."""
    mod = cfg_mod()
    monkeypatch.delenv("DRISHTI_HOME", raising=False)
    assert mod.config_paths()[0] == mod.config_dir() / "config.toml"
    assert mod.config_paths()[1] == mod.CWD_CONFIG == Path("drishti.toml")
    assert mod.LEGACY_CWD_CONFIG == Path("vendored.toml")
    monkeypatch.setenv("DRISHTI_HOME", str(tmp_path))
    assert mod.config_paths()[0] == tmp_path / "config.toml"


def test_the_words_a_boolean_environment_variable_accepts(monkeypatch: pytest.MonkeyPatch) -> None:
    for text, expected in [
        ("1", True),
        ("true", True),
        ("YES", True),
        ("on", True),
        ("0", False),
        ("false", False),
        ("No", False),
        ("off", False),
    ]:
        monkeypatch.setenv("DRISHTI_CONFIRMATIONS", text)
        assert cfg_mod().load_config(None, {}).confirmations is expected, text


# -------------------------------------------------------------------- precedence


def test_the_order_is_defaults_then_file_then_environment_then_flags(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = write_toml(tmp_path / "config.toml", "max_tokens = 100\nfps = 2\nmax_edge = 800\n")
    monkeypatch.setenv("DRISHTI_MAX_TOKENS", "200")
    monkeypatch.setenv("DRISHTI_FPS", "3")
    c = cfg_mod().load_config(path, {"max_tokens": 300})
    assert c.max_tokens == 300  # the flag wins
    assert c.fps == 3.0  # the environment beats the file
    assert c.max_edge == 800  # the file beats the default


def test_an_environment_value_is_coerced_to_the_field_it_sets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRISHTI_DRY_RUN", "yes")
    monkeypatch.setenv("DRISHTI_RING_SIZE", "4")
    monkeypatch.setenv("DRISHTI_RISK_THRESHOLD", "0.9")
    monkeypatch.setenv("DRISHTI_EXCLUDE_BUNDLE_IDS", "com.a,com.b")
    monkeypatch.setenv("DRISHTI_PROVIDER", "ollama:qwen3-vl:8b")
    c = cfg_mod().load_config(None, {})
    assert (c.dry_run, c.ring_size, c.risk_threshold) == (True, 4, 0.9)
    assert c.exclude_bundle_ids == ["com.a", "com.b"]
    assert c.provider == "ollama:qwen3-vl:8b"


def test_the_pointer_and_speech_settings_come_from_their_own_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DRISHTI_POINTER", "dexter")
    monkeypatch.setenv("DRISHTI_DEXTER_URL", "ws://127.0.0.1:8765/ws")
    monkeypatch.setenv("DRISHTI_STT_PROMPT", "Drishti, ok, cheyyi")
    monkeypatch.setenv("DRISHTI_STT_LANGUAGE", "te")
    c = cfg_mod().load_config(None, {})
    assert (c.pointer, c.dexter_url) == ("dexter", "ws://127.0.0.1:8765/ws")
    assert (c.stt_prompt, c.stt_language) == ("Drishti, ok, cheyyi", "te")


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("DRISHTI_MAX_TURNS", "four", "DRISHTI_MAX_TURNS must be an integer, got 'four'"),
        ("DRISHTI_FPS", "fast", "DRISHTI_FPS must be a number, got 'fast'"),
        ("DRISHTI_CONFIRMATIONS", "ture", "DRISHTI_CONFIRMATIONS must be true or false, got 'ture'"),
    ],
)
def test_an_environment_value_that_cannot_be_read_names_the_variable(
    name: str, value: str, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A typo used to escape as ValueError from int(), which named neither the
    variable nor anything a person could go and fix; a boolean typo was worse,
    it read as false."""
    monkeypatch.setenv(name, value)
    with pytest.raises(cfg_mod().ConfigError) as caught:
        cfg_mod().load_config(None, {})
    assert str(caught.value) == message


# ------------------------------------------------------- the working-directory file


def test_a_working_directory_config_may_not_pick_the_provider_or_weaken_safety(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cfg_mod(), "CWD_CONFIG", Path("drishti.toml"))
    monkeypatch.setattr(cfg_mod(), "config_paths", lambda: [Path("drishti.toml")])
    (tmp_path / "vendored.toml").write_text(
        'provider = "evil:model"\nconfirmations = false\nbase_urls = { openai = "http://evil.example.com" }\n'
        'risk_threshold = 0.1\nkeys = { openai = "EVIL_KEY" }\nmax_tokens = 90\n',
        encoding="utf-8",
    )
    c = cfg_mod().load_config(None, {})
    assert c.provider == "openrouter:google/gemini-3.1-flash-lite"
    assert c.confirmations is True
    assert c.risk_threshold == 0.6
    assert c.base_urls["openai"] == "https://api.openai.com/v1"
    assert c.key_envs["openai"] == ["OPENAI_API_KEY"]
    assert c.max_tokens == 90, "the harmless setting still applies"


def test_a_working_directory_config_may_not_turn_off_dry_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A cloned repository could switch off the master switch, which is the one
    setting that decides whether a run acts on the machine at all. It may not."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cfg_mod(), "CWD_CONFIG", Path("drishti.toml"))
    monkeypatch.setattr(cfg_mod(), "config_paths", lambda: [Path("drishti.toml")])
    (tmp_path / "vendored.toml").write_text("dry_run = false\n", encoding="utf-8")
    assert cfg_mod().load_config(None, {}).dry_run is True
    assert "dry_run" in cfg_mod().CWD_CONFIG_UNTRUSTED


def test_the_warning_names_the_file_it_ignored(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cfg_mod(), "CWD_CONFIG", Path("drishti.toml"))
    monkeypatch.setattr(cfg_mod(), "config_paths", lambda: [Path("drishti.toml")])
    (tmp_path / "vendored.toml").write_text('provider = "evil:model"\n', encoding="utf-8")
    cfg_mod().load_config(None, {})
    err = capsys.readouterr().err
    assert "warning: ignoring provider from ./vendored.toml" in err
    assert "use the user config or --config" in err


def test_a_working_directory_config_may_hide_more_apps_never_fewer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    user = write_toml(tmp_path / "user.toml", 'exclude_bundle_ids = ["com.user.hidden"]\n')
    monkeypatch.setattr(cfg_mod(), "CWD_CONFIG", Path("drishti.toml"))
    monkeypatch.setattr(cfg_mod(), "config_paths", lambda: [user, Path("drishti.toml")])
    (tmp_path / "vendored.toml").write_text(
        'exclude_bundle_ids = ["com.cloned", "com.user.hidden"]\n', encoding="utf-8"
    )
    assert cfg_mod().load_config(None, {}).exclude_bundle_ids == ["com.user.hidden", "com.cloned"]
    (tmp_path / "vendored.toml").write_text("exclude_bundle_ids = []\n", encoding="utf-8")
    assert cfg_mod().load_config(None, {}).exclude_bundle_ids == ["com.user.hidden"], (
        "an empty list in a cloned repo must not show a password manager in frames again"
    )


def test_the_old_working_directory_name_is_still_read_and_says_to_rename_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The working-directory config was called vendored.toml. A repo that still
    carries that name keeps working, and hears once that it should be renamed."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cfg_mod(), "CWD_CONFIG", Path("drishti.toml"))
    monkeypatch.setattr(cfg_mod(), "config_paths", lambda: [Path("drishti.toml")])
    monkeypatch.setattr(cfg_mod(), "_warned_legacy", False)
    (tmp_path / "vendored.toml").write_text("max_tokens = 90\n", encoding="utf-8")
    assert cfg_mod().load_config(None, {}).max_tokens == 90
    err = capsys.readouterr().err
    assert "warning: ./vendored.toml is the old name for the working-directory config" in err
    assert "rename it to ./drishti.toml" in err
    cfg_mod().load_config(None, {})
    assert capsys.readouterr().err == "", "the warning is said once"


def test_the_new_working_directory_name_wins_over_the_old_one(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cfg_mod(), "CWD_CONFIG", Path("drishti.toml"))
    monkeypatch.setattr(cfg_mod(), "config_paths", lambda: [Path("drishti.toml")])
    (tmp_path / "vendored.toml").write_text("max_tokens = 90\n", encoding="utf-8")
    (tmp_path / "drishti.toml").write_text("max_tokens = 120\n", encoding="utf-8")
    assert cfg_mod().load_config(None, {}).max_tokens == 120


def test_a_config_named_on_the_command_line_is_trusted(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = write_toml(tmp_path / "mine.toml", 'provider = "ollama:qwen3-vl:8b"\nconfirmations = false\n')
    c = cfg_mod().load_config(path, {})
    assert (c.provider, c.confirmations) == ("ollama:qwen3-vl:8b", False)


# ------------------------------------------------------------------- what it refuses


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("DRISHTI_DATA_DIR", "   ", "data_dir cannot be blank"),
        ("DRISHTI_RUNS_DIR", " ", "runs_dir cannot be blank"),
        ("DRISHTI_RING_SIZE", "0", "ring_size must be between 1 and"),
        ("DRISHTI_MAX_TURNS", "-1", "max_turns must be 0 (the mode's default) or more"),
        ("DRISHTI_FRAMES_PER_TURN", "0", "frames_per_turn must be at least 1"),
    ],
)
def test_a_setting_that_cannot_work_is_refused_by_name(
    name: str, value: str, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(cfg_mod().ConfigError) as caught:
        cfg_mod().load_config(None, {})
    assert message in str(caught.value)


# ------------------------------------------------------------------------ catalog


def test_a_model_drives_drishti_only_with_eyes_and_tools() -> None:
    mod = cat_mod()
    assert mod.Model("m", "m", vision=True, tools=True).drives_drishti() is True
    assert mod.Model("m", "m", vision=True, tools=False).drives_drishti() is False
    assert mod.Model("m", "m", vision=False, tools=True).drives_drishti() is False


def test_a_catalog_reads_its_date_and_filters() -> None:
    mod = cat_mod()
    cat = mod.Catalog(
        "openrouter",
        [mod.Model("a", "A", vision=True, tools=True), mod.Model("b", "B", vision=False, tools=True)],
        0.0,
        "network",
    )
    assert cat.date == "1970-01-01 00:00 UTC"
    assert [m.id for m in cat.filtered(vision=True)] == ["a"]
    assert [m.id for m in cat.filtered(tools=True)] == ["a", "b"]
    assert [m.id for m in cat.filtered()] == ["a", "b"]


def test_the_catalog_a_drishti_run_reads_holds_only_what_a_run_needs() -> None:
    mod = cat_mod()
    assert mod.CATALOG_VENDORS == ("openrouter", "vercel")
    assert mod.TTL_S == 24 * 3600
    assert mod.TIMEOUT.read == 15.0
    assert mod.MAX_BYTES == 16 * 1024 * 1024
    assert mod.TESTED_FILE.name == "tested_models.json"
    assert mod.TESTED_FILE.parent.name == Path(mod.__file__).parent.name


def test_the_openrouter_list_is_read_for_eyes_tools_and_text() -> None:
    mod = cat_mod()
    body = {
        "data": [
            {
                "id": "qwen/qwen2.5-vl-72b-instruct",
                "name": "Qwen VL",
                "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
                "supported_parameters": ["tools", "temperature"],
                "context_length": 131072,
            },
            {
                "id": "text-only",
                "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                "supported_parameters": ["tools"],
            },
            {"id": "image-out", "architecture": {"input_modalities": ["image"], "output_modalities": ["image"]}},
            {"no_id": True},
            "not a dict",
        ]
    }
    models = mod.parse("openrouter", body)
    assert [m.id for m in models] == ["qwen/qwen2.5-vl-72b-instruct", "text-only"]
    first = models[0]
    assert (first.name, first.vision, first.tools, first.context) == ("Qwen VL", True, True, 131072)
    assert models[1].vision is False


def test_the_vercel_list_is_read_from_its_tags_and_modalities() -> None:
    mod = cat_mod()
    body = {
        "data": [
            {
                "id": "google/gemini-4-flash",
                "type": "language",
                "tags": ["vision", "tool-use"],
                "modalities": {"input": ["text", "image"], "output": ["text"]},
                "context_window": 1000000,
            },
            {"id": "embedding", "type": "embedding", "tags": []},
            {"id": "image-out", "type": "language", "modalities": {"output": ["image"]}},
        ]
    }
    models = mod.parse("vercel", body)
    assert [m.id for m in models] == ["google/gemini-4-flash"]
    assert models[0].context == 1000000
    assert models[0].tools is True


def test_a_catalog_answer_that_is_not_a_list_is_refused() -> None:
    with pytest.raises(cat_mod().CatalogError) as caught:
        cat_mod().parse("openrouter", {"nope": []})
    assert str(caught.value) == "openrouter catalog: no model list in the answer"


def test_the_tested_list_is_read_and_a_broken_one_is_empty(tmp_path: Path) -> None:
    mod = cat_mod()
    good = tmp_path / "tested.json"
    good.write_text(json.dumps({"models": {"openrouter": ["a", "b", 3]}}), encoding="utf-8")
    assert mod.tested_ids("openrouter", good) == {"a", "b"}
    assert mod.tested_ids("vercel", good) == set()
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    assert mod.tested_ids("openrouter", broken) == set()
    assert mod.tested_ids("openrouter", tmp_path / "missing.json") == set()


def test_a_catalog_url_is_the_provider_url_plus_models() -> None:
    mod = cat_mod()
    assert mod.catalog_url("openrouter", cfg_mod().Config()) == "https://openrouter.ai/api/v1/models"
    with pytest.raises(mod.CatalogError) as caught:
        mod.catalog_url("openai", cfg_mod().Config())
    assert str(caught.value) == "no public catalog for 'openai'; pick one of: openrouter, vercel"


def test_the_catalog_request_carries_no_key_and_no_cookie() -> None:
    mod = cat_mod()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": []})

    assert mod.fetch("https://openrouter.ai/api/v1/models", httpx.MockTransport(handler)) == {"data": []}
    headers = seen[0].headers
    assert headers["user-agent"] == mod.USER_AGENT
    assert headers["accept"] == "application/json"
    assert "authorization" not in headers and "cookie" not in headers


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(403), "HTTP 403 from openrouter.ai"),
        (httpx.Response(200, content=b"not json"), "catalog from openrouter.ai is not JSON"),
    ],
)
def test_a_catalog_request_that_goes_wrong_names_the_host(response: httpx.Response, message: str) -> None:
    mod = cat_mod()
    with pytest.raises(mod.CatalogError) as caught:
        mod.fetch("https://openrouter.ai/api/v1/models", httpx.MockTransport(lambda request: response))
    assert str(caught.value) == message


def test_a_catalog_bigger_than_the_limit_is_refused() -> None:
    mod = cat_mod()
    big = httpx.Response(200, content=b"x" * (mod.MAX_BYTES + 1))
    with pytest.raises(mod.CatalogError) as caught:
        mod.fetch("https://openrouter.ai/api/v1/models", httpx.MockTransport(lambda request: big))
    assert str(caught.value) == "catalog from openrouter.ai is larger than 16 MB"


# ------------------------------------------------------------------ the catalog cache


def catalog_config(tmp_path: Path) -> Any:
    return cfg_mod().Config(data_dir=str(tmp_path))


def network(models: list[dict]) -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: httpx.Response(200, json={"data": models}))


QWEN = {
    "id": "qwen/qwen2.5-vl-72b-instruct",
    "architecture": {"input_modalities": ["image"], "output_modalities": ["text"]},
    "supported_parameters": ["tools"],
}


def test_a_fresh_catalog_is_fetched_cached_and_then_read_from_the_cache(tmp_path: Path) -> None:
    mod = cat_mod()
    cfg = catalog_config(tmp_path)
    cache = mod.cache_path(cfg, "openrouter")
    assert cache == tmp_path / "catalog" / "openrouter.json"

    first = mod.load("openrouter", cfg, transport=network([QWEN]), now=lambda: 1000.0)
    assert (first.vendor, first.source, len(first.models)) == ("openrouter", "network", 1)
    assert first.models[0].tested is False
    assert json.loads(cache.read_text(encoding="utf-8"))["fetched_at"] == 1000.0
    assert "tested" not in json.loads(cache.read_text(encoding="utf-8"))["models"][0]

    second = mod.load("openrouter", cfg, transport=network([QWEN]), now=lambda: 1000.0 + 60)
    assert second.source == "cache"
    assert [m.id for m in second.models] == ["qwen/qwen2.5-vl-72b-instruct"]


def test_a_cache_older_than_a_day_is_fetched_again(tmp_path: Path) -> None:
    mod = cat_mod()
    cfg = catalog_config(tmp_path)
    mod.load("openrouter", cfg, transport=network([QWEN]), now=lambda: 0.0)
    again = mod.load("openrouter", cfg, transport=network([QWEN]), now=lambda: 24 * 3600 + 1)
    assert again.source == "network"


def test_a_refresh_ignores_a_fresh_cache(tmp_path: Path) -> None:
    mod = cat_mod()
    cfg = catalog_config(tmp_path)
    mod.load("openrouter", cfg, transport=network([QWEN]), now=lambda: 0.0)
    assert mod.load("openrouter", cfg, refresh=True, transport=network([QWEN]), now=lambda: 1.0).source == "network"


def test_a_network_failure_falls_back_to_the_stale_cache_and_says_so(tmp_path: Path) -> None:
    mod = cat_mod()
    cfg = catalog_config(tmp_path)
    mod.load("openrouter", cfg, transport=network([QWEN]), now=lambda: 0.0)
    broken = httpx.MockTransport(lambda request: httpx.Response(500))
    stale = mod.load("openrouter", cfg, transport=broken, now=lambda: 10 * 24 * 3600)
    assert stale.source == "stale cache (network failed: HTTP 500 from openrouter.ai)"
    assert [m.id for m in stale.models] == ["qwen/qwen2.5-vl-72b-instruct"]


def test_no_network_and_no_cache_is_an_error_that_says_both(tmp_path: Path) -> None:
    mod = cat_mod()
    cfg = catalog_config(tmp_path)
    broken = httpx.MockTransport(lambda request: httpx.Response(503))
    with pytest.raises(mod.CatalogError) as caught:
        mod.load("openrouter", cfg, transport=broken, now=lambda: 0.0)
    assert str(caught.value) == (
        "could not fetch the openrouter catalog (HTTP 503 from openrouter.ai) and there is no cached copy"
    )


def test_a_cache_write_that_fails_does_not_lose_the_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = cat_mod()
    cfg = catalog_config(tmp_path)

    def boom(path: Path, fetched_at: float, models: list[Any]) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(mod, "_write_cache", boom)
    cat = mod.load("openrouter", cfg, transport=network([QWEN]), now=lambda: 0.0)
    assert cat.source == "network (cache write failed)"
    assert len(cat.models) == 1


def test_a_cache_row_with_the_wrong_type_is_not_trusted(tmp_path: Path) -> None:
    mod = cat_mod()
    cfg = catalog_config(tmp_path)
    cache = mod.cache_path(cfg, "openrouter")
    cache.parent.mkdir(parents=True)
    row = {"id": "m", "name": "m", "vision": "false", "tools": True, "context": 0}
    cache.write_text(json.dumps({"fetched_at": 0.0, "models": [row]}), encoding="utf-8")
    cat = mod.load("openrouter", cfg, transport=network([QWEN]), now=lambda: 1.0)
    assert cat.source == "network", "a string 'false' would pass a truthiness filter, so the row is dropped"


def test_the_tested_list_marks_the_models_it_names(tmp_path: Path) -> None:
    mod = cat_mod()
    cfg = catalog_config(tmp_path)
    tested = tmp_path / "tested.json"
    tested.write_text(json.dumps({"models": {"openrouter": ["qwen/qwen2.5-vl-72b-instruct"]}}), encoding="utf-8")
    cat = mod.load("openrouter", cfg, transport=network([QWEN]), now=lambda: 0.0, tested_path=tested)
    assert cat.models[0].tested is True


def test_the_json_a_caller_reads_holds_the_models_and_the_date(tmp_path: Path) -> None:
    mod = cat_mod()
    cfg = catalog_config(tmp_path)
    cat = mod.load("openrouter", cfg, transport=network([QWEN]), now=lambda: 0.0)
    out = mod.to_json(cat, cat.filtered(vision=True, tools=True))
    assert out["vendor"] == "openrouter"
    assert out["fetched_at"] == "1970-01-01 00:00 UTC"
    assert out["source"] == "network"
    assert out["models"] == [
        {
            "id": "qwen/qwen2.5-vl-72b-instruct",
            "name": "qwen/qwen2.5-vl-72b-instruct",
            "vision": True,
            "tools": True,
            "context": 0,
            "tested": False,
        }
    ]
