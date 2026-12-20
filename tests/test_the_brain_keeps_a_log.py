"""A brain with no console still writes its record somewhere a person can find.

On a real laptop `%LOCALAPPDATA%\\drishti\\` held `client.lock`, a `drishti.log` with two
lines and `installed-at`, and `%APPDATA%\\drishti\\` was empty: there was NO brain log at
all. So every sentence the brain writes with `log(...)` - including the seven reasons an
element table can be missing - went nowhere, and `elements: 0` on every turn was all a
person could see.

A windowed frozen build has `sys.stderr` None. That is the case this pins: the brain opens
its own log in the data folder and writes there.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from drishti import cli


def test_a_brain_with_no_console_opens_its_own_log(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(cli.sys, "stderr", None)
    cfg = SimpleNamespace(data_dir=str(tmp_path))

    cli._brain_log(cfg)

    assert cli.sys.stderr is not None, "a console-less brain left sys.stderr at None"
    assert (tmp_path / "brain.log").exists(), "the brain opened no log in its data folder"
    print("elements: the reader ran and found nothing", file=cli.sys.stderr)
    cli.sys.stderr.flush()
    assert "the reader ran and found nothing" in (tmp_path / "brain.log").read_text(encoding="utf-8")


def test_a_brain_with_a_console_leaves_stderr_alone(tmp_path: Path, monkeypatch) -> None:
    """A terminal run already has somewhere to write, and it must not be redirected."""
    sentinel = object()
    monkeypatch.setattr(cli.sys, "stderr", sentinel)
    cfg = SimpleNamespace(data_dir=str(tmp_path))

    cli._brain_log(cfg)

    assert cli.sys.stderr is sentinel
    assert not (tmp_path / "brain.log").exists()


def test_a_data_folder_that_cannot_be_written_does_not_stop_the_brain(monkeypatch) -> None:
    """The one thing lost is the record, and a brain that refuses to start loses more."""
    monkeypatch.setattr(cli.sys, "stderr", None)
    cfg = SimpleNamespace(data_dir="/proc/definitely-not-writable")

    cli._brain_log(cfg)

    assert cli.sys.stderr is None
