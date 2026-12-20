"""brain.log must be written on every CLI start, including early failures."""

from __future__ import annotations

from pathlib import Path

import pytest

from drishti import cli


def test_brain_log_written_on_early_parse_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log_path = tmp_path / "brain.log"
    monkeypatch.setenv("DRISHTI_BRAIN_LOG", str(log_path))

    with pytest.raises(SystemExit) as exc_info:
        cli.main(["not-a-real-subcommand"])

    assert exc_info.value.code == 2
    assert log_path.exists(), f"brain.log was not created at {log_path}"
    text = log_path.read_text(encoding="utf-8")
    assert "not-a-real-subcommand" in text
    assert "early exit" in text.lower() or "systemexit" in text.lower()


def test_brain_log_written_on_config_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log_path = tmp_path / "brain.log"
    monkeypatch.setenv("DRISHTI_BRAIN_LOG", str(log_path))

    class _FakeArgs:
        @staticmethod
        def func(_args: object) -> int:
            raise cli.ConfigError("deliberate config failure")

    class _FakeParser:
        def parse_args(self, _given: list[str]) -> _FakeArgs:
            return _FakeArgs()

    monkeypatch.setattr(cli, "build_parser", lambda: _FakeParser())

    rc = cli.main(["doctor"])
    assert rc == 2
    assert log_path.exists(), f"brain.log was not created at {log_path}"
    text = log_path.read_text(encoding="utf-8")
    assert "deliberate config failure" in text
