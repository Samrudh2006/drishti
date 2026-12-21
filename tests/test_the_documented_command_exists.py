"""The command the README names is a command the install writes.

The README's Linux paragraph says `drishti-client --click-name Save` is the first task.
For a source install that was false: only `drishti` was on PATH, because `drishti-client`
was written by the tarball's `install.sh` and never by the package. The command answered
"unrecognized arguments" to everyone who followed the document.

This is the metadata half of the proof - the entry point exists and its target is a real
function. The other half is in `ci.yml`, which runs the command itself after an editable
install, because a suite that imports the package can pass with the entry point broken.
"""

from __future__ import annotations

import importlib
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def scripts() -> dict[str, str]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return dict(project["project"]["scripts"])


def test_the_readme_s_command_is_a_console_script() -> None:
    table = scripts()
    assert "drishti-client" in table, f"the README names a command the install does not write: {sorted(table)}"
    assert table["drishti-client"] == "drishti.client.__main__:main", table["drishti-client"]


def test_every_console_script_names_a_function_that_is_there() -> None:
    """A row pointing at nothing installs a command that fails when a person runs it."""
    for name, target in scripts().items():
        module_name, _, attribute = target.partition(":")
        assert module_name and attribute, f"{name} does not name module:attribute: {target}"
        module = importlib.import_module(module_name)
        function = getattr(module, attribute, None)
        assert callable(function), f"{name} points at {target}, which is not callable"
