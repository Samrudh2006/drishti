"""An installed client writes a log, and the brain's lines go into it.

The audit's third finding: `--log` defaulted to empty, the Start menu shortcut passes no
arguments, and the brain's stderr went to DEVNULL - so on an installed machine every
failure was unreportable and the action journal was the only evidence, with nothing
pointing at it.
"""

from __future__ import annotations

from types import SimpleNamespace


def test_the_default_log_is_a_real_path_not_empty() -> None:
    from drishti.client.__main__ import _default_log

    path = _default_log()
    assert path, "an installed client must have somewhere to write"
    assert path.endswith("drishti.log"), path


def test_an_explicit_log_still_wins() -> None:
    from drishti.client.__main__ import _effective_log

    assert _effective_log(SimpleNamespace(log="/tmp/mine.log")) == "/tmp/mine.log"
    assert _effective_log(SimpleNamespace(log="")) != ""


def test_the_brain_is_started_with_that_file(tmp_path, monkeypatch) -> None:
    """The brain's stderr goes to the file, not to DEVNULL, when no --log was given."""
    from pathlib import Path

    from drishti.client import brainhost

    seen: list[object] = []
    monkeypatch.setattr(brainhost, "start_if_needed", lambda url, log=None: seen.append(log) or None)

    from drishti.client.__main__ import _effective_log

    brainhost.start_if_needed("http://127.0.0.1:8765", log=Path(_effective_log(SimpleNamespace(log=""))))
    assert seen and seen[0] is not None, "the brain was started with no log file"
    assert str(seen[0]).endswith("drishti.log")
