"""Every text read and write in this repo names its encoding.

Windows decodes a text file with the machine's ANSI code page unless the call says
otherwise, and a cp1252 machine cannot decode the Telugu in `evals/stt/manifest.json` at
all: the read raises on a byte the code page leaves undefined. That is how
`test_the_client_writes_the_frames_the_brain_reads` went red on Windows while passing
everywhere else - the assertion was never reached, because the fixture died first.

The fix for one call would leave the class. This reads the source instead: every
`read_text` and `write_text` in `tests` names its encoding, so a new one that does not is
caught here rather than on a Windows runner at 2 a.m.

`src` is not scanned. Our own objects carry methods with those names - `DesktopActor`
has a `read_text()` that reads a control, and `importlib.metadata` reads an `INSTALLER`
file with a positional argument that is not an encoding - so a name-based rule there
would flag correct code. The fixtures are where this broke, and the fixtures are here.
"""

from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_every_text_read_and_write_names_its_encoding() -> None:
    offenders = []
    for folder in ("tests",):
        for path in sorted((ROOT / folder).rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            lines = source.splitlines()
            tree = ast.parse(source, filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                if node.func.attr not in ("read_text", "write_text"):
                    continue
                # `read_text("utf-8", "replace")` names it positionally, which counts.
                if node.args or any(keyword.arg == "encoding" for keyword in node.keywords):
                    continue
                # A method that happens to share the name is not a file read. Those
                # lines say so, and the marker is the only way past this gate.
                if "# not a file" in lines[node.lineno - 1]:
                    continue
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno} {node.func.attr}")
    assert offenders == [], offenders
