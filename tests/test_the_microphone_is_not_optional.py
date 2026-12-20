"""The microphone library is a base dependency, and this holds that property.

The client imports `sounddevice` on its own path - `client/voiceout.py` for the speaker,
and `voice/mic.py` through `client/__main__.py` for the microphone - and `voice/mic.py`
raises `MicUnavailable` when the import fails. A package imported that way is not an
optional feature. While it lived in the `voice` extra, `windows-zip.yml`'s
`.[local-stt]` build produced a client that installed, opened, took clicks and could not
hear, and every job stayed green: PyInstaller cannot bundle a package that is not
installed, and nothing in the build said so.

So the rule here is a property of the tree, not a list of the files that import it today:
if any module under `src/drishti` imports the library, the base install has to provide
it. A fourth import needs no new line in this file; taking the dependency back out while
an import remains fails here.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "drishti"
PACKAGE = "sounddevice"


def _imports(path: Path, package: str) -> bool:
    """Whether this module imports `package`, at module level or inside a function.

    Both count. `voice/mic.py` imports it inside `SoundDeviceSource.__init__`, which is
    exactly the shape that made the extra look optional: the module imports cleanly and
    the product fails the moment a person presses the chord.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(alias.name.split(".")[0] == package for alias in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == package:
            return True
    return False


def _names(requirements: list[str]) -> set[str]:
    """The distribution name of each requirement line, without its version or marker."""
    return {re.split(r"[<>=!~;\[ ]", line.strip(), maxsplit=1)[0].lower() for line in requirements if line.strip()}


def _project() -> dict[str, object]:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def test_every_module_that_imports_the_microphone_library_is_covered_by_a_base_dependency() -> None:
    importers = sorted(path.relative_to(ROOT).as_posix() for path in SOURCE.rglob("*.py") if _imports(path, PACKAGE))
    assert importers, (
        f"nothing under {SOURCE.relative_to(ROOT).as_posix()} imports {PACKAGE} any more. If the "
        "microphone moved to another library, this test is stale rather than satisfied."
    )
    base = _names(_project()["dependencies"])  # type: ignore[arg-type]
    assert PACKAGE in base, (
        f"{', '.join(importers)} import {PACKAGE} and the base install does not provide it. "
        "That is a client that installs, opens and cannot hear, which is how the zip shipped deaf."
    )


def test_the_voice_extra_is_not_the_place_the_microphone_is_named() -> None:
    """`[voice]` stays defined so older install lines resolve; it must not be the provider.

    It is named by windows-installer.yml, packaging/linux/install.sh and the firstrun
    offers, so it cannot simply disappear. What it must not do is carry a package the
    base install does not have, because then a build can be assembled that has the extra
    and not the dependency, or the reverse.
    """
    project = _project()
    extras = project["optional-dependencies"]  # type: ignore[index]
    if "voice" not in extras:
        return
    base = _names(project["dependencies"])  # type: ignore[arg-type]
    only_in_the_extra = _names(extras["voice"]) - base
    assert not only_in_the_extra, (
        f"the voice extra names {sorted(only_in_the_extra)} that a base install does not have; "
        "a build that installs without the extra is a build without them"
    )


def test_the_client_entry_point_starts_with_no_microphone_library(tmp_path: Path) -> None:
    """A missing library must cost the microphone, never the launch.

    Both uses are inside functions - `client/voiceout.py` in `SoundDeviceSink.__init__`
    and `voice/mic.py` in `SoundDeviceSource.__init__`, which turns the failure into
    `MicUnavailable` with a sentence a person can act on - so the client starts, draws its
    pill and takes clicks without the library. That is why the shipped v0.1.3 zip runs and
    types with no sounddevice anywhere in it: the import is not on the launch path.

    Making either one eager would turn a deaf client into a client that does not start at
    all, which is the worse failure of the two and one careless import away. The check runs
    in a fresh interpreter because an in-process one may already hold the real module.
    """
    # The entry point, the window it opens, and the module that reads the microphone: the
    # three imports a launch touches before a person presses anything.
    code = (
        "import sys\n"
        "sys.modules['sounddevice'] = None\n"
        "import drishti.client.__main__\n"
        "import drishti.client.app\n"
        "import drishti.voice.mic\n"
        "print('started')\n"
    )
    env = dict(os.environ)
    env["DRISHTI_STATE_DIR"] = str(tmp_path / "state")
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), env.get("PYTHONPATH", "")])
    run = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=180, env=env, check=False
    )
    assert run.returncode == 0, f"the client entry point could not import without sounddevice:\n{run.stderr}"
    assert "started" in run.stdout
